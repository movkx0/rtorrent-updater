import contextlib
import io
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import Mock, call


PROJECT = Path(__file__).resolve().parents[1]
ACTIVE = 'Status: active\n'
RULES = ('16153/tcp on wg0         ALLOW IN    Anywhere # existing\n'
         '16153/udp on wg0         ALLOW IN    Anywhere\n'
         '16153/tcp (v6) on wg0    ALLOW IN    Anywhere (v6)\n'
         '16153/udp (v6) on wg0    ALLOW IN    Anywhere (v6)\n')


class WireGuardTests(unittest.TestCase):
    def setUp(self):
        self.verify = runpy.run_path(str(PROJECT / 'rtorrent-wg'))['verify']
        self.host = self.verify.__globals__
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.config = Path(temp.name) / 'wg0.conf'
        self.config.write_text('[Interface]\nPrivateKey = sensitive\nListenPort = 16153\n'
                               '# PostUp = natpmpc -a 16153 16153 tcp 60\n'
                               '[Peer]\nEndpoint = vpn.example.org:16153\n')
        self.defaults = Path(temp.name) / 'ufw'
        self.defaults.write_text('IPV6=yes\n')
        self.ufw = Mock(return_value=ACTIVE + RULES)
        self.host.update(CONFIG=self.config, DEFAULTS=self.defaults, ufw=self.ufw, subprocess=Mock())
        self.output = io.StringIO()
        self.enterContext(contextlib.redirect_stdout(self.output))

    def test_peer_port_matches_updater(self):
        self.assertEqual(self.host['PORT'], str(runpy.run_path(str(PROJECT / 'rtorrent-update'))['PORT']))

    def test_check_keeps_config_private_and_does_not_infer_forwarding(self):
        original = self.config.read_bytes()
        self.verify('check')
        self.assertEqual(original, self.config.read_bytes())
        self.ufw.assert_called_once_with('status', 'verbose')
        output = self.output.getvalue()
        self.assertNotIn('sensitive', output)
        self.assertNotIn('vpn.example.org', output)
        self.assertIn('port mapping hooks mentioning 16153: none detected', output)
        self.assertIn('cannot be verified', output)

    def test_repeated_interface_hooks_distinguish_allow_and_mapping(self):
        self.config.write_text('[Interface]\nPostUp = ufw allow in on %i proto tcp to any port 16153\n'
                               'PostUp = natpmpc -a 16153 16153 udp 60\n'
                               'PostDown = iptables -t nat -D PREROUTING -p tcp --dport 16153 -j DNAT\n'
                               '[Peer]\nPostUp = natpmpc -a 16153 16153 tcp 60\n')
        self.verify('check')
        output = self.output.getvalue()
        self.assertIn('UFW allow hooks mentioning 16153: tcp\n', output)
        self.assertIn('port mapping hooks mentioning 16153: udp\n', output)

    def test_invalid_config_stops_before_ufw(self):
        self.config.write_text('[Interface]\n')
        with self.assertRaisesRegex(RuntimeError, 'Peer'):
            self.verify('apply')
        self.ufw.assert_not_called()

    def test_inactive_ufw_and_disabled_ipv6_are_not_enabled(self):
        self.ufw.return_value = 'Status: inactive'
        with self.assertRaisesRegex(RuntimeError, 'inactive'):
            self.verify('apply')
        self.defaults.write_text('IPV6=no\n')
        with self.assertRaisesRegex(RuntimeError, 'IPV6=yes'):
            self.verify('apply')
        self.ufw.assert_called_once_with('status', 'verbose')

    def test_plan_never_writes(self):
        self.ufw.return_value = ACTIVE
        self.verify('plan')
        self.assertIn('would add', self.output.getvalue())
        self.ufw.assert_called_once_with('status', 'verbose')
        self.host['subprocess'].run.assert_not_called()

    def test_apply_adds_both_protocols_on_wg0_and_verifies_then_skips(self):
        self.ufw.side_effect = [ACTIVE, '', '', '', '', ACTIVE + RULES, ACTIVE + RULES]
        self.verify('apply')
        self.verify('apply')
        status = call('status', 'verbose')
        additions = [
            call('allow', 'in', 'on', 'wg0', 'proto', proto, 'from', source,
                 'to', 'any', 'port', '16153', 'comment', 'rtorrent-updater')
            for source in ('0.0.0.0/0', '::/0') for proto in ('tcp', 'udp')]
        self.assertEqual(self.ufw.call_args_list, [status, *additions, status, status])

    def test_apply_preserves_existing_rules_and_checks_result(self):
        partial = ACTIVE + RULES.rsplit('16153/udp (v6)', 1)[0]
        self.ufw.side_effect = [partial, '', partial]
        with self.assertRaisesRegex(RuntimeError, 'IPv6 16153/udp'):
            self.verify('apply')
        self.assertEqual(len(self.ufw.call_args_list), 3)
        self.assertIn('::/0', self.ufw.call_args_list[1].args)
        self.assertIn('udp', self.ufw.call_args_list[1].args)

    def test_conflict_stops_before_changes(self):
        self.ufw.return_value = ACTIVE + '16153/udp on wg0 DENY IN Anywhere\n'
        with self.assertRaisesRegex(RuntimeError, 'Conflicting'):
            self.verify('apply')
        self.ufw.assert_called_once_with('status', 'verbose')

    def test_unrelated_rules_do_not_satisfy_check(self):
        self.ufw.return_value = (ACTIVE + '16153/tcp on wg1 ALLOW IN Anywhere\n'
                                 '16153/udp ALLOW FWD Anywhere on wg0\n'
                                 '16153/tcp ALLOW IN Anywhere\n'
                                 '16153/udp on wg0 ALLOW IN 192.0.2.1\n')
        with self.assertRaisesRegex(RuntimeError, 'IPv4 16153/tcp, IPv4 16153/udp'):
            self.verify('check')
