import contextlib
import io
import json
from pathlib import Path
import re
import runpy
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call


class AccountTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.drop = root / '90-auto-update.conf'
        self.state = root / 'state'
        self.state.mkdir()
        self.base = root / 'releases'
        release = self.base / '0.16.31'
        release.mkdir(parents=True)
        (release / 'rtorrent').touch()
        (release / 'verified').write_text('0.16.31\n')
        self.users = {
            'rtorrent': SimpleNamespace(pw_uid=1001, pw_dir='/home/rtorrent'),
            'alice': SimpleNamespace(pw_uid=1010, pw_dir='/srv/alice'),
            'root': SimpleNamespace(pw_uid=0, pw_dir='/root'),
            'rtorrent-build': SimpleNamespace(pw_uid=500, pw_dir='/nonexistent'),
        }
        self.user = 'rtorrent'
        self.readable = True
        self.main = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'rtorrent-update'))['main']
        self.host = self.main.__globals__
        self.host.update(BASE=self.base, DROP=self.drop, STATE=self.state,
                         os=Mock(geteuid=Mock(return_value=0)),
                         pwd=Mock(getpwnam=self.users.__getitem__),
                         sp=Mock(run=Mock(side_effect=self.run_command)), out=self.output,
                         active=Mock(return_value=True), vpn=Mock(), restart=Mock(),
                         preflight=Mock(), latest=Mock(return_value=('0.16.31', [])))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def run_command(self, args, **kwargs):
        if args[0] == '/usr/sbin/runuser':
            return SimpleNamespace(returncode=0 if self.readable else 1)
        self.assertEqual(args, ['systemctl', 'daemon-reload'])
        text = self.drop.read_text() if self.drop.exists() else ''
        match = re.search(r'^User=(.+)$', text, re.MULTILINE)
        self.user = match[1] if match else 'rtorrent'

    def output(self, command, *args):
        if command == 'dpkg-query':
            return '0.16.17-1'
        self.assertEqual(command, 'systemctl')
        return {'User': self.user, 'UID': str(self.users[self.user].pw_uid)}[args[-2]]

    def test_read_only_check_uses_target_privileges(self):
        self.main('check-user', 'alice')
        self.host['sp'].run.assert_called_once_with(
            ['/usr/sbin/runuser', '-u', 'alice', '--', '/usr/bin/test',
             '-f', '/srv/alice/.rtorrent.rc', '-a', '-r', '/srv/alice/.rtorrent.rc'])
        self.assertFalse(self.drop.exists())
        self.assertEqual(list(self.state.iterdir()), [])

    def test_unknown_root_builder_and_unsafe_names_are_rejected(self):
        for user in ('unknown', 'root', 'rtorrent-build', '-root', 'alice\nUser=root', '0', ''):
            with self.subTest(user=user), self.assertRaises(RuntimeError):
                self.main('set-user', user)
        self.users['alice'].pw_dir = '/srv/%n'
        with self.assertRaisesRegex(RuntimeError, 'Unsupported home'):
            self.main('set-user', 'alice')
        self.host['sp'].run.assert_not_called()

    def test_unreadable_config_prevents_switch(self):
        self.readable = False
        with self.assertRaisesRegex(RuntimeError, 'readable configuration'):
            self.main('set-user', 'alice')
        self.assertFalse(self.drop.exists())
        self.host['restart'].assert_not_called()

    def test_switch_on_debian_then_upgrade_and_rollback(self):
        self.main('set-user', 'alice')
        before = self.drop.read_text()
        self.assertIn('User=alice\nGroup=\n', before)
        self.assertIn('ExecStart=/usr/bin/rtorrent -n -o import=/srv/alice/.rtorrent.rc ', before)
        self.main('update')
        self.assertIn('User=alice\n', self.drop.read_text())
        self.assertIn('/0.16.31/rtorrent -D -n -o import=/srv/alice/.rtorrent.rc ', self.drop.read_text())
        self.main('rollback')
        self.assertEqual(self.drop.read_text(), before)
        self.assertEqual(self.user, 'alice')
        self.assertEqual(self.host['restart'].call_args_list,
                         [call('debian'), call('0.16.31'), call('debian')])

    def test_existing_binary_switch_retains_previous_version_and_is_idempotent(self):
        self.main('update')
        self.main('set-user', 'alice')
        self.main('set-user', 'alice')
        self.assertEqual(self.host['restart'].call_count, 2)
        self.assertEqual((self.state / 'previous').read_text(), 'debian')
        self.assertEqual(self.host['current'](), '0.16.31')
        self.assertIn('User=alice\n', self.drop.read_text())

    def test_failed_switch_restores_original_dropin(self):
        self.main('update')
        original = self.drop.read_text()
        self.host['restart'].side_effect = [RuntimeError('failed health check'), None]
        with self.assertRaisesRegex(RuntimeError, 'failed health check'):
            self.main('set-user', 'alice')
        self.assertEqual(self.drop.read_text(), original)
        self.assertEqual(self.user, 'rtorrent')
        self.assertFalse((self.state / 'pending').exists())

    def test_wrong_running_uid_restores_original_service(self):
        def wrong_uid(command, *args):
            return '1001' if args[-2] == 'UID' else self.output(command, *args)
        self.host['out'] = wrong_uid
        with self.assertRaisesRegex(RuntimeError, 'must use account alice'):
            self.main('set-user', 'alice')
        self.assertFalse(self.drop.exists())
        self.assertEqual(self.user, 'rtorrent')

    def test_switch_does_not_start_a_stopped_daemon(self):
        self.host['active'].return_value = False
        with self.assertRaisesRegex(RuntimeError, 'stopped'):
            self.main('set-user', 'alice')
        self.assertFalse(self.drop.exists())
        self.host['restart'].assert_not_called()

    def test_accepting_current_account_keeps_original_service(self):
        self.main('set-user', self.user)
        self.assertFalse(self.drop.exists())
        self.host['restart'].assert_not_called()

    def test_interrupted_switch_recovers_previous_user(self):
        self.main('set-user', 'alice')
        previous = self.host['selection']()
        self.main('set-user', 'rtorrent')
        (self.state / 'pending').write_text(json.dumps(previous))
        with self.assertRaisesRegex(RuntimeError, 'Restored previous selection'):
            self.main('scheduled')
        self.assertEqual(self.user, 'alice')
        self.assertEqual(self.host['selection'](), previous)

    def test_legacy_pending_version_and_original_unit(self):
        self.main('update')
        (self.state / 'pending').write_text('debian')
        with self.assertRaisesRegex(RuntimeError, 'Restored previous selection'):
            self.main('scheduled')
        self.assertFalse(self.drop.exists())
        self.assertEqual(self.user, 'rtorrent')

    def test_preserve_unrecognized_override(self):
        text = '[Service]\nUser=admin\n'
        self.drop.write_text(text)
        with self.assertRaisesRegex(RuntimeError, 'refusing to overwrite'):
            self.main('set-user', 'alice')
        self.assertEqual(self.drop.read_text(), text)
