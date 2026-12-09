"""커밋 준비(prepare) 한 번 호출, 민감 파일 기본 제외, 삭제 경로 지정의 실제 Git 동작."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

from test_gx_aux_delivery import INDEX, DeliveryFixture


class CommitPrepareTests(DeliveryFixture):
    def configure(self):
        self.write(self.root, '.claude/config.json', json.dumps({'sensitiveFilePatterns': ['.env*']}))
        self.git(self.root, 'add', '-A')
        self.git(self.root, 'commit', '-qm', 'config')

    def staged(self):
        return sorted(p for p in self.git(self.root, 'diff', '--cached', '--name-only').stdout.split('\n') if p)

    def snapshots(self):
        base = self.root / '.git/gx-index-snapshots'
        return sorted(p.name for p in base.iterdir()) if base.is_dir() else []

    def test_prepare_stages_changes_and_excludes_sensitive_and_runtime_files(self):
        self.configure()
        self.write(self.root, 'app.txt', 'changed\n')
        self.write(self.root, '.env', 'SECRET=1\n')
        self.write(self.root, '.dev/feat-a/evidence/run.log', 'log\n')
        result = self.index('prepare')
        self.assertEqual(self.staged(), ['app.txt'])
        self.assertEqual(result['sensitiveExcluded'], ['.env'])
        self.assertEqual(result['files'], [{'status': 'M', 'path': 'app.txt'}])
        self.git(self.root, 'commit', '-qm', 'feat: 변경')
        self.assertEqual(self.index('finish', snapshot=result['snapshot']), {'finished': True})
        self.assertEqual(self.snapshots(), [])

    def test_prepare_stages_a_sensitive_file_only_when_named(self):
        self.configure()
        self.write(self.root, '.env.example', 'KEY=\n')
        result = self.index('prepare', allowSensitive=['.env.example'])
        self.assertEqual(self.staged(), ['.env.example'])
        self.assertEqual(result['sensitiveExcluded'], [])

    def test_unconfigured_repo_uses_shipped_sensitive_patterns(self):
        self.write(self.root, 'deploy/.env.production', 'DUMMY=1\n')
        self.write(self.root, 'app.txt', 'change\n')
        result = self.index('prepare')
        self.assertEqual(result['sensitiveExcluded'], ['deploy/.env.production'])
        self.assertEqual(self.staged(), ['app.txt'])

    def test_finishes_a_legacy_snapshot_using_its_prepared_index_signature(self):
        self.write(self.root, 'kept.txt', 'unchanged\n')
        self.git(self.root, 'add', 'kept.txt')
        self.git(self.root, 'commit', '-qm', 'kept')
        self.git(self.root, 'update-index', '--assume-unchanged', 'kept.txt')
        self.write(self.root, 'app.txt', 'change\n')
        snapshot = self.index('prepare')['snapshot']
        metadata = Path(snapshot) / 'metadata.json'
        saved = json.loads(metadata.read_text(encoding='utf-8'))
        del saved['expectedTree']
        metadata.write_text(json.dumps(saved), encoding='utf-8')
        self.git(self.root, 'commit', '-qm', 'prepared on older version')
        self.assertEqual(self.index('finish', snapshot=snapshot), {'finished': True})

    def test_commit_modified_by_formatter_is_reported_and_snapshot_kept(self):
        self.write(self.root, 'app.txt', 'change\n')
        result = self.index('prepare', paths=['app.txt'])
        hooks = self.root / '.git' / 'empty-hooks'
        formatter = hooks / 'pre-commit'
        formatter.write_bytes(b'#!/bin/sh\necho formatted > formatter.txt\ngit add formatter.txt\n')
        formatter.chmod(0o755)
        self.git(self.root, 'commit', '-qm', 'fixture')
        self.assertEqual(self.git(self.root, 'show', 'HEAD:formatter.txt').stdout.strip(), 'formatted')
        error = self.helper(INDEX, {'action': 'finish', 'cwd': str(self.root), 'snapshot': result['snapshot']},
                            success=False)
        self.assertIn('실제 커밋', error.stderr)
        self.assertTrue((Path(result['snapshot']) / 'metadata.json').exists())
        self.git(self.root, 'commit', '--allow-empty', '-qm', 'another local commit')
        checked = subprocess.check_output([sys.executable, str(INDEX.with_name('gx-verify-target.py')),
                                           '--cwd', str(self.root), 'check', '--target', 'head'], encoding='utf-8')
        self.assertEqual(json.loads(checked)['gate'], 'commit-mismatch')

    def test_failed_prepare_leaves_index_untouched_and_no_snapshot(self):
        self.write(self.root, 'app.txt', 'changed\n')
        before = (self.root / '.git/index').read_bytes()
        self.helper(INDEX, {'action': 'prepare', 'cwd': str(self.root), 'paths': ['../outside.txt']}, success=False)
        self.assertEqual((self.root / '.git/index').read_bytes(), before)
        self.assertEqual(self.snapshots(), [])

    def test_explicit_paths_may_name_an_already_staged_deletion(self):
        self.write(self.root, 'old.txt', 'old\n')
        self.git(self.root, 'add', '-A')
        self.git(self.root, 'commit', '-qm', 'old')
        self.git(self.root, 'rm', '-q', 'old.txt')
        self.write(self.root, 'app.txt', 'changed\n')
        self.index('prepare', paths=['old.txt', 'app.txt'])
        self.assertEqual(self.staged(), ['app.txt', 'old.txt'])

    def test_explicit_path_that_never_existed_is_rejected(self):
        self.write(self.root, 'app.txt', 'changed\n')
        self.helper(INDEX, {'action': 'prepare', 'cwd': str(self.root), 'paths': ['no-such-file.txt']}, success=False)
        self.assertEqual(self.staged(), [])

    def test_prepare_keeps_the_snapshot_when_restore_fails(self):
        """되돌리기까지 실패하면 원래 스테이징의 유일한 사본을 지우지 않고 위치를 알린다."""
        spec = importlib.util.spec_from_file_location('gx_commit_index', INDEX)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original = module.run

        def failing(payload):
            if payload['action'] in ('stage', 'restore'):
                raise ValueError(payload['action'] + ' 실패')
            return original(payload)

        module.run = failing
        self.write(self.root, 'app.txt', 'changed\n')
        with self.assertRaises(ValueError) as caught:
            module.prepare(self.root, {'cwd': str(self.root)})
        kept = self.snapshots()
        self.assertEqual(len(kept), 1)
        self.assertIn(kept[0], str(caught.exception))
