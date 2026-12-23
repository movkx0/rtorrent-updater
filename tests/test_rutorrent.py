import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


UPDATER = Path(__file__).resolve().parents[1] / 'rutorrent-update'


@unittest.skipIf(os.geteuid() == 0, 'The ruTorrent updater requires an unprivileged account')
class RuTorrentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.source = self.base / 'upstream'
        self.root = self.base / 'web'
        self.state = self.base / 'state'
        self.state.mkdir()
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1',
                        GIT_ALLOW_PROTOCOL='file', GIT_AUTHOR_NAME='Test', GIT_COMMITTER_NAME='Test',
                        GIT_AUTHOR_EMAIL='test@example.org', GIT_COMMITTER_EMAIL='test@example.org')
        self.git(self.base, 'init', '-q', '-b', 'master', str(self.source))
        self.commit('index.php', '<?php echo 1;')
        self.git(self.base, 'clone', '-q', str(self.source), str(self.root))
        self.old = self.git(self.root, 'rev-parse', 'HEAD')

    def git(self, folder, *args):
        return subprocess.check_output(['git', '-C', folder, *args], env=self.env, text=True).strip()

    def commit(self, name, text):
        path = self.source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        self.git(self.source, 'add', '--', name)
        self.git(self.source, 'commit', '-qm', 'Update ' + name)

    def update(self, *args, error=None):
        # Exercise the real updater with a local Git remote and disposable state.
        driver = """
import runpy, sys
from pathlib import Path
script, root, state, source, *args = sys.argv[1:]
main = runpy.run_path(script)['main']
main.__globals__.update(ROOT=Path(root), STATE=Path(state), URL=source)
sys.argv = [script, *args]
main()
"""
        result = subprocess.run([sys.executable, '-I', '-c', driver, UPDATER, self.root,
                                 self.state, self.source, *args], env=self.env,
                                text=True, capture_output=True)
        if error is None:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
            self.assertEqual(self.git(self.root, 'rev-parse', 'HEAD'), self.old)
            self.assertFalse((self.state / 'last-success').exists())

    def test_preflight_does_not_fetch_or_modify_state(self):
        self.update('--preflight')
        self.assertFalse((self.root / '.git/FETCH_HEAD').exists())
        self.assertEqual(list(self.state.iterdir()), [])

    def test_check_then_fast_forward_and_schedule(self):
        self.commit('index.php', '<?php echo 2;')
        self.update('--check')
        self.assertEqual(self.git(self.root, 'rev-parse', 'HEAD'), self.old)
        self.assertFalse((self.state / 'last-success').exists())
        self.update()
        self.assertEqual(self.git(self.root, 'rev-parse', 'refs/rutorrent-update/previous'), self.old)
        self.assertTrue((self.state / 'last-success').is_file())
        self.commit('index.php', '<?php echo 3;')
        self.update()
        self.assertEqual((self.root / 'index.php').read_text(), '<?php echo 2;')

    def test_local_and_staged_edits_are_preserved(self):
        self.commit('index.php', '<?php echo 2;')
        (self.root / 'index.php').write_text('local changes')
        self.update(error='Review local edits')
        self.git(self.root, 'add', 'index.php')
        self.update(error='Staged edits')
        self.assertEqual((self.root / 'index.php').read_text(), 'local changes')

    def test_rejects_invalid_php(self):
        self.commit('new.php', '<?php syntax error here')
        self.update(error='PHP syntax check failed')

    def test_rejects_profile_changes(self):
        self.commit('share/settings', 'settings')
        self.update(error='Upstream touches profile data')

    def test_unexpected_remote(self):
        self.git(self.root, 'remote', 'set-url', 'origin', str(self.base / 'elsewhere'))
        self.update('--preflight', error='Unexpected origin')
