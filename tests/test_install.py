import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


PROJECT = Path(__file__).resolve().parents[1]


@unittest.skipIf(os.geteuid() == 0, 'Run as a normal login user')
class InstallerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.log = self.root / 'calls'
        shutil.copy(PROJECT / 'install.sh', self.root)
        shutil.copy(PROJECT / 'rutorrent-update', self.root)
        shutil.copytree(PROJECT / 'nginx', self.root / 'nginx')
        # Only the shell control flow runs. Every privilege boundary is a stub.
        for command, body in {
            'rtorrent-update': 'echo "rtorrent-update $*" >> "$LOG"',
            'systemctl': '''echo "systemctl $*" >> "$LOG"
if [ "$1" = show ]; then echo seedbox; fi''',
            'getent': 'echo "rtorrent-build:x:550:550::/nonexistent:/usr/sbin/nologin"',
            'id': 'echo 550',
            'sudo': '''echo "sudo $*" >> "$LOG"
if [ -n "$FAIL" ] && [ "$1" = "$FAIL" ]; then exit 1; fi
if [ "$1" = mktemp ]; then echo /var/backups/rutorrent-preupdate.test; fi''',
        }.items():
            path = self.root / command
            path.write_text('#!/bin/bash\n' + body + '\n')
            path.chmod(0o755)

    def install(self, *args, fail='', success=True, answer='\n'):
        env = dict(os.environ, PATH=str(self.root) + ':/usr/bin:/bin', LOG=str(self.log), FAIL=fail)
        result = subprocess.run(['bash', self.root / 'install.sh', *args], env=env,
                                input=answer, text=True, capture_output=True)
        self.stderr = result.stderr
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return self.log.read_text() if self.log.exists() else ''

    def test_check_only(self):
        calls = self.install('--check')
        self.assertIn('rtorrent-update preflight', calls)
        self.assertIn('rtorrent-update check-user seedbox', calls)
        self.assertIn('sudo -u www-data', calls)
        self.assertIn('--preflight', calls)
        self.assertIn('rtorrent-wg plan', calls)
        self.assertNotRegex(calls, 'apt-get|sudo install|sudo systemctl|sudo tar|set-user')

    def test_prompt_defaults_to_service_account(self):
        calls = self.install()
        self.assertIn('Which account should run the rTorrent daemon? [seedbox]', self.stderr)
        self.assertIn('Public ruTorrent URL', self.stderr)
        self.assertNotIn('/usr/bin/php --', calls)
        self.assertIn('rtorrent-update check-user seedbox', calls)
        self.assertIn('rtorrent-update set-user seedbox', calls)

    def test_proxy_step_runs_as_web_user_after_backup(self):
        url = 'https://web.example.org:8443/torrents/'
        calls = self.install(answer=f'alice\n{url}\n')
        plan = f'sudo -u www-data /usr/bin/php -- plan {url} /var/www/rutorrent/conf'
        apply = plan.replace(' -- plan ', ' -- apply ')
        self.assertLess(calls.index(plan), calls.index('apt-get update'))
        self.assertLess(calls.index('sudo tar'), calls.index(apply))
        self.assertLess(calls.index(apply), calls.index('start rutorrent-update.service'))

    def test_proxy_check_only_previews_changes(self):
        calls = self.install('--public-url', 'https://web.example.org/', '--check')
        self.assertIn('/usr/bin/php -- plan https://web.example.org/', calls)
        self.assertNotRegex(calls, ' -- apply |apt-get|sudo install|sudo tar|sudo systemctl')

    def test_private_url_parts_never_reach_sudo(self):
        for url in ('https://u:secret@web.example.org/', 'https://web.example.org/?key=secret'):
            calls = self.install(answer=f'alice\n{url}\n', success=False)
            self.assertNotIn('sudo', calls)
            self.assertNotIn('secret', self.stderr)

    def test_failed_backup_prevents_proxy_changes(self):
        calls = self.install('--user', 'alice', '--public-url', 'https://web.example.org/',
                             fail='tar', success=False)
        self.assertIn('/usr/bin/php -- plan', calls)
        self.assertNotIn('/usr/bin/php -- apply', calls)

    def test_end_of_input_cancels_installation(self):
        calls = self.install(answer='', success=False)
        self.assertIn('No answer received', self.stderr)
        self.assertNotIn('sudo', calls)

    def test_selected_account_is_checked_before_install_and_applied_before_update(self):
        calls = self.install(answer='alice\n')
        self.assertLess(calls.index('check-user alice'), calls.index('apt-get update'))
        self.assertLess(calls.index('set-user alice'), calls.index('start rtorrent-update.service'))
        self.assertIn('sudo -u www-data', calls)

    def test_explicit_user_can_be_checked_without_prompt(self):
        calls = self.install('--check', '--user', 'alice')
        self.assertNotIn('Which account', self.stderr)
        self.assertIn('rtorrent-update check-user alice', calls)
        self.assertNotIn('set-user', calls)

    def test_failed_account_check_stops_before_install(self):
        calls = self.install('--user', 'unknown', fail='/usr/bin/python3', success=False)
        self.assertIn('check-user unknown', calls)
        self.assertNotRegex(calls, 'apt-get|sudo install|sudo systemctl|set-user')

    def test_invalid_args_cannot_trigger_install(self):
        self.assertEqual(self.install('--check', 'extra', success=False), '')
        self.assertEqual(self.install('--unknown', success=False), '')
        self.assertEqual(self.install('--user', success=False), '')
        self.assertEqual(self.install('--public-url', success=False), '')
        self.assertEqual(self.install('--public-url', '--check', success=False), '')

    def test_snapshot_and_firewall_precede_updates(self):
        calls = self.install()
        order = [calls.index(step) for step in (
            'rtorrent-wg plan', 'apt-get update', '/usr/local/libexec/rutorrent-update --check',
            'sudo tar --acls --xattrs', 'sudo systemd-analyze verify',
            'enable --now rtorrent-wg.service', 'start rtorrent-update.service',
            'start rutorrent-update.service', 'enable --now rtorrent-update.timer rutorrent-update.timer')]
        self.assertEqual(order, sorted(order))
        self.assertNotRegex(calls, 'sites-enabled|restart wg-quick|reload nginx|ufw enable')

    def test_failed_checkout_check_stops_installation(self):
        calls = self.install(fail='-u', success=False)
        self.assertNotRegex(calls, 'apt-get|sudo install|sudo tar|sudo systemctl')

    def test_failed_backup_stops_before_service_changes(self):
        calls = self.install(fail='tar', success=False)
        self.assertIn('sudo tar', calls)
        self.assertNotIn('sudo systemctl', calls)
