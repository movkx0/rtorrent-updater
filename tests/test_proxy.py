import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


HELPER = Path(__file__).resolve().parents[1] / 'nginx/configure-rutorrent.php'
URL = 'https://web.example.org:8443/torrents'


@unittest.skipIf(os.geteuid() == 0, 'The web configuration must run unprivileged')
class ProxyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.conf = Path(temp.name)
        self.main = self.conf / 'config.php'
        self.main.write_text("""<?php
$enabledOrigins = ['existing.example.org'];
$scgi_port = 0;
$scgi_host = 'localhost';
$enableCSRFCheck = false;
$publicURL = '';
require __DIR__ . '/config.local.php';
""")
        self.original = self.main.read_bytes()
        self.local = self.conf / 'config.local.php'

    def configure(self, url=URL, mode='apply', error=None):
        result = subprocess.run(['/usr/bin/php', '--', mode, url, self.conf],
                                input=HELPER.read_text(), text=True, capture_output=True)
        self.assertEqual(self.main.read_bytes(), self.original)
        if error is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
        return result.stdout

    def settings(self):
        # Load only the disposable fixture, never PHP from the deployed site.
        code = '''require $argv[1];
echo json_encode([$publicURL, $enabledOrigins, $enableCSRFCheck,
                  $scgi_host, $scgi_port, $untouched ?? null]);'''
        return json.loads(subprocess.check_output(['/usr/bin/php', '-n', '-r', code, self.main]))

    def test_preview_is_read_only(self):
        preview = self.configure(mode='plan')
        self.assertIn(URL + '/', preview)
        self.assertIn("'web.example.org'", preview)
        self.assertFalse(self.local.exists())

    def test_create_reinstall_and_change_host(self):
        self.configure()
        self.assertEqual(self.settings(), [URL + '/', ['existing.example.org', 'web.example.org'],
                                           True, '127.0.0.1', 5000, None])
        self.assertEqual(stat.S_IMODE(self.local.stat().st_mode), 0o600)
        inode = self.local.stat().st_ino
        self.configure(URL + '/')
        self.assertEqual(self.local.stat().st_ino, inode)
        self.configure('http://[::1]:8080/')
        self.assertEqual(self.settings()[:2], ['http://[::1]:8080/', ['existing.example.org', '[::1]']])
        self.assertEqual(self.local.read_text().count('BEGIN rtorrent-updater'), 1)

    def test_preserves_unrelated_php_and_permissions(self):
        for ending in ('', '?>\n'):
            with self.subTest(ending=ending):
                before = "<?php\n$untouched = 'custom'; // local value\n"
                self.local.write_text(before + ending)
                self.local.chmod(0o640)
                self.configure()
                self.assertTrue(self.local.read_text().startswith(before))
                self.assertEqual(stat.S_IMODE(self.local.stat().st_mode), 0o640)
                self.assertEqual(self.settings()[-1], 'custom')

    def test_existing_php_is_never_executed_by_installer(self):
        self.local.write_text("<?php file_put_contents(__DIR__.'/executed', 'yes');\n")
        self.configure(mode='plan')
        self.configure()
        self.assertFalse((self.conf / 'executed').exists())

    def test_closing_tag_can_terminate_last_statement(self):
        self.local.write_text("<?php $untouched = 'custom' ?>\n")
        self.configure()
        self.assertEqual(self.settings()[-1], 'custom')

    def test_invalid_urls_leave_settings_untouched(self):
        self.local.write_text('<?php\n')
        for url in ('example.org', 'ftp://example.org', 'https://user:secret@example.org/',
                    'https://example.org/?q=test', 'http://example.org/#fragment',
                    'https://example.org:65536/', 'https://example.org/path\nbad', 'http://x/a\\b'):
            with self.subTest(url=url):
                self.configure(url, error='full HTTP(S) URL')
                self.assertEqual(self.local.read_text(), '<?php\n')

    def test_unsafe_php_or_markers_leave_settings_untouched(self):
        for original, error in (
                ('<?php syntax error;', 'Invalid PHP'),
                ('<?php return;', 'Cannot safely append'),
                ('<?php\n// BEGIN rtorrent-updater nginx\n', 'proxy markers'),
                ('<?php\n// END rtorrent-updater nginx\n', 'proxy markers')):
            with self.subTest(original=original):
                self.local.write_text(original)
                self.configure(error=error)
                self.assertEqual(self.local.read_text(), original)

    def test_refuse_symlink(self):
        self.local.symlink_to(self.main)
        self.configure(error='symlinks')
        self.assertTrue(self.local.is_symlink())

    def test_require_override_support(self):
        self.original = b'<?php\n'
        self.main.write_bytes(self.original)
        self.configure(error='must support config.local.php')
        self.assertFalse(self.local.exists())
