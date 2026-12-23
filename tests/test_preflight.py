import contextlib
import io
import json
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock


class PreflightTests(unittest.TestCase):
    def setUp(self):
        self.main = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'rtorrent-update'))['main']
        self.host = self.main.__globals__
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        binary = self.root / 'rtorrent'
        binary.touch(mode=0o755)
        unit = self.root / 'rtorrent.service'
        unit.touch()
        self.host.update(DEBIAN_BIN=binary, SERVICE=unit, DROP=self.root / 'override.conf',
                         BASE=self.root / 'releases', STATE=self.root / 'state',
                         active=Mock(return_value=True), out=self.output,
                         rpc=self.rpc, shutil=Mock(), sp=Mock(),
                         pwd=Mock(getpwnam=self.lookup))
        self.user = 'rtorrent'
        self.start = (f'{{ path={binary} ; argv[]={binary} -n -o import=/home/rtorrent/.rtorrent.rc '
                      '-o system.daemon.set=true ; ignore_errors=no }')
        self.addresses = ['192.0.2.1', '2001:db8::1']
        self.listeners = ('LISTEN 0 10 192.0.2.1:16153 *:* cgroup:/system.slice/rtorrent.service\n'
                          'LISTEN 0 10 [2001:db8::1]:16153 *:* cgroup:/system.slice/rtorrent.service')
        self.version = '0.16.17'

    def lookup(self, user):
        if user == 'rtorrent':
            return SimpleNamespace(pw_uid=1001, pw_dir='/home/rtorrent')
        if user == 'seedbox':
            return SimpleNamespace(pw_uid=1002, pw_dir='/srv/downloads')
        if user == 'root':
            return SimpleNamespace(pw_uid=0, pw_dir='/root')
        raise KeyError(user)

    def output(self, command, *args):
        if command == 'systemctl':
            self.assertEqual(args[:3], ('show', 'rtorrent.service', '-p'))
            if args[-2] == 'UID':
                return str(self.lookup(self.user).pw_uid)
            return {'User': self.user, 'ExecStart': self.start}[args[-2]]
        if command == 'dpkg-query':
            return '1:0.16.17-1+b1'
        if command == 'ip':
            self.assertEqual(args[-1], 'wg0')
            return json.dumps([{'addr_info': [{'local': address} for address in self.addresses]}])
        if command == 'ss':
            self.assertEqual(args[-1], 'sport = :16153')
            return self.listeners
        self.fail(f'Unexpected command {command}')

    def rpc(self, address, method):
        self.assertEqual(address, ('127.0.0.1', 5000))
        return {'system.client_version': self.version, 'system.library_version': self.version,
                'network.bind_address.ipv4': '192.0.2.1',
                'network.bind_address.ipv6': '2001:db8::1'}[method]

    def check(self):
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.main('preflight')
        self.assertIn('Host checks passed', output.getvalue())
        self.assertFalse(self.host['BASE'].exists())
        self.assertFalse(self.host['STATE'].exists())
        self.assertEqual(self.host['sp'].mock_calls, [])

    def test_debian_service(self):
        self.check()

    def test_updater_service(self):
        self.version = '0.16.31'
        self.host['DROP'].write_text(self.host['Selection'](self.version, self.user).dropin())
        self.start = self.start.replace(str(self.host['DEBIAN_BIN']),
                                        str(self.host['BASE'] / self.version / 'rtorrent'))
        self.check()

    def test_missing_service(self):
        self.host['SERVICE'].unlink()
        with self.assertRaisesRegex(RuntimeError, 'Missing custom systemd unit'):
            self.main('preflight')

    def test_wrong_user(self):
        self.user = 'root'
        with self.assertRaisesRegex(RuntimeError, 'non-root'):
            self.main('preflight')

    def test_existing_custom_account_with_nonstandard_home(self):
        self.user = 'seedbox'
        self.start = self.start.replace('/home/rtorrent/', '/srv/downloads/')
        self.check()

    def test_unknown_account(self):
        self.user = 'missing'
        with self.assertRaisesRegex(RuntimeError, 'No such account'):
            self.main('preflight')

    def test_wrong_config(self):
        self.start = self.start.replace('/home/rtorrent/', '/srv/')
        with self.assertRaisesRegex(RuntimeError, 'daemon mode'):
            self.main('preflight')

    def test_ipv4_only(self):
        self.addresses.pop()
        with self.assertRaisesRegex(RuntimeError, 'IPv4 and IPv6'):
            self.main('preflight')

    def test_wrong_vpn_address(self):
        self.addresses[0] = '192.0.2.99'
        with self.assertRaisesRegex(RuntimeError, 'VPN bindings'):
            self.main('preflight')

    def test_wrong_service_owns_port(self):
        self.listeners = self.listeners.replace('rtorrent.service', 'other.service')
        with self.assertRaisesRegex(RuntimeError, 'listeners'):
            self.main('preflight')

    def test_unreachable_scgi(self):
        self.host['rpc'] = Mock(side_effect=ConnectionRefusedError)
        with self.assertRaisesRegex(RuntimeError, '127.0.0.1:5000'):
            self.main('preflight')

    def test_wrong_version(self):
        self.version = '0.16.16'
        with self.assertRaisesRegex(RuntimeError, 'expected 0.16.17'):
            self.main('preflight')
