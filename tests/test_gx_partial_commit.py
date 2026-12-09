import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


HELPER = Path(__file__).resolve().parents[1] / 'scripts' / 'gx-commit-index.py'


class PartialCommitTest(unittest.TestCase):
    def test_successful_commit_preserves_an_unrelated_partially_staged_file(self):
        with tempfile.TemporaryDirectory(prefix='gx-partial-index-') as tmp:
            root = Path(tmp).resolve()

            def git(*args):
                return subprocess.check_output(['git', '-C', str(root), *args]).decode().strip()

            def prepare(action, **fields):
                result = subprocess.run([sys.executable, str(HELPER)], capture_output=True,
                                        input=json.dumps({'action': action, 'cwd': str(root), **fields}),
                                        encoding='utf-8', check=True)
                return json.loads(result.stdout)

            git('init', '-q', '-b', 'test')
            git('config', 'user.name', 'GX Test')
            git('config', 'user.email', 'gx@example.invalid')
            for name in ('ours.txt', 'theirs.txt'):
                (root / name).write_text('base', encoding='utf-8')
            git('add', '-A')
            git('commit', '-qm', 'base')
            (root / 'ours.txt').write_text('ours', encoding='utf-8')
            (root / 'theirs.txt').write_text('their staged value', encoding='utf-8')
            git('add', 'theirs.txt')
            (root / 'theirs.txt').write_text('their worktree value', encoding='utf-8')

            prepared = prepare('prepare', paths=['ours.txt'])
            git('commit', '-qm', 'ours')
            prepare('finish', snapshot=prepared['snapshot'])

            self.assertEqual(git('show', 'HEAD:theirs.txt'), 'base')
            self.assertEqual(git('show', ':theirs.txt'), 'their staged value')
            self.assertEqual((root / 'theirs.txt').read_text(encoding='utf-8'), 'their worktree value')
