"""커밋 인덱스·Git 대상·리뷰 입력의 실제 Git 경계 회귀."""
import json
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


REPO = Path(__file__).resolve().parents[1]
INDEX = REPO / 'scripts/gx-commit-index.py'
DIFF = REPO / 'scripts/gx-review-diff.py'
GUARD = REPO / '.claude/hooks/pre-tool-guard.sh'
BASH = shutil.which('bash')
if os.name == 'nt' and Path('C:/Program Files/Git/bin/bash.exe').is_file():
    BASH = 'C:/Program Files/Git/bin/bash.exe'


@unittest.skipUnless(shutil.which('git'), 'Git 필요')
class DeliveryFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='gx 배송 경계 ')
        self.addCleanup(self.temporary.cleanup)
        self.parent = Path(self.temporary.name).resolve()  # Windows 8.3 짧은 임시 경로 정규화
        self.env = os.environ.copy()
        self.env['GIT_CONFIG_GLOBAL'] = str(self.parent / 'global.config')
        (self.parent / 'global.config').write_text('', encoding='utf-8')
        self.root = self.repository('작업 저장소', 'feat/a')

    def git(self, root, *args, check=True):
        return subprocess.run(['git', '-c', f'safe.directory={root.as_posix()}',
                               '-c', 'commit.gpgsign=false', *args], cwd=root,
                              capture_output=True, check=check, encoding='utf-8', env=self.env)

    def repository(self, name, branch):
        root = self.parent / name
        root.mkdir()
        self.git(root, 'init', '-q', '-b', branch)
        hooks = root / '.git/empty-hooks'
        hooks.mkdir()
        self.git(root, 'config', 'core.hooksPath', str(hooks))
        self.git(root, 'config', 'user.name', 'GX fixture')
        self.git(root, 'config', 'user.email', 'gx@example.invalid')
        self.write(root, 'app.txt', 'first\nsecond\n')
        self.git(root, 'add', '-A')
        self.git(root, 'commit', '-qm', 'fixture')
        return root

    def write(self, root, name, content):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')
        return path

    def helper(self, script, payload, success=True):
        proc = subprocess.run([sys.executable, str(script)], input=json.dumps(payload),
                              cwd=self.root, capture_output=True, encoding='utf-8', env=self.env)
        if success:
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)
        self.assertNotEqual(proc.returncode, 0)
        return proc

    def index(self, action, **kw):
        return self.helper(INDEX, {'action': action, 'cwd': str(self.root), **kw})

    def snapshot(self):
        return self.index('snapshot')['snapshot']


class CommitIndexTests(DeliveryFixture):
    def test_preview_accepts_bom_json_without_rewriting_config_or_index(self):
        config = self.root / '.claude/config.json'
        config.parent.mkdir()
        config.write_bytes(json.dumps({'sensitiveFilePatterns': ['.env']}).encode('utf-8-sig'))
        self.write(self.root, '.env', 'BOM_SECRET_NOT_FOR_OUTPUT\n')
        self.git(self.root, 'add', '.env')
        before = {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}
        result = self.index('preview')
        rows = {row['path']: row for row in result['files']}
        self.assertFalse(rows['.env']['included'])
        self.assertTrue(rows['.env']['alreadyStaged'])
        self.assertEqual({str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob('*') if p.is_file()}, before)

    def test_external_index_change_during_stage_is_preserved_and_not_adopted(self):
        spec = importlib.util.spec_from_file_location('gx_commit_index_concurrency', INDEX)
        module = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, 'dont_write_bytecode', True):
            spec.loader.exec_module(module)
        snap = self.snapshot()
        actual = self.root / '.git/index'
        initial = actual.read_bytes()
        self.write(self.root, 'app.txt', 'implementation\n')
        self.write(self.root, 'external.txt', 'other writer\n')
        # 실패한 staging은 실제 index를 전혀 바꾸지 않고 임시 index를 정리한다.
        self.helper(INDEX, {'action': 'stage', 'cwd': str(self.root), 'snapshot': snap,
                            'paths': ['app.txt', 'does-not-exist.txt'], 'excludes': []}, False)
        self.assertEqual(actual.read_bytes(), initial)
        original_git = module.git
        injected = []

        def interleave(root, *args, **kwargs):
            result = original_git(root, *args, **kwargs)
            if not injected and 'add' in args:
                # helper의 add 직후 다른 작성자가 실제 index에 추가한다.
                self.git(self.root, 'add', 'external.txt')
                injected.append(actual.read_bytes())
            return result

        error = None
        # Windows에서 프로세스 환경을 비웠다 복원하면 빈 Git 설정값이 삭제된다.
        with mock.patch.object(os, 'environ', self.env), mock.patch.object(module, 'git', side_effect=interleave):
            try:
                module.run({'action': 'stage', 'cwd': str(self.root), 'snapshot': snap,
                            'paths': ['app.txt'], 'excludes': []})
            except ValueError as exc:
                error = exc
        self.assertTrue(injected, '실제 Git 동시 추가가 주입돼야 합니다')
        self.assertIsNotNone(error, '외부 index 변경을 helper의 성공 상태로 채택하면 안 됩니다')
        self.assertEqual(actual.read_bytes(), injected[0])
        self.assertEqual(self.git(self.root, 'diff', '--cached', '--name-only').stdout.strip(), 'external.txt')
        self.helper(INDEX, {'action': 'restore', 'cwd': str(self.root), 'snapshot': snap}, False)
        self.assertEqual(actual.read_bytes(), injected[0])
        self.assertEqual(list(Path(snap).glob('stage-*')), [])

    def test_preview_uses_requested_repository_without_any_file_or_index_writes(self):
        target = self.repository('미리보기 대상', 'main')
        self.write(target, '.claude/config.json', json.dumps({'sensitiveFilePatterns': ['.env']}))
        self.write(target, '.env', 'NEVER_PRINT_THIS_SECRET\n')
        self.write(target, 'app.txt', 'preview change\n')
        self.git(target, 'add', '.env')
        before = {str(p.relative_to(target)): p.read_bytes() for p in target.rglob('*') if p.is_file()}
        global_before = self.git(self.root, 'config', '--global', '--list', check=False)
        result = self.helper(INDEX, {'action': 'preview', 'cwd': str(target)})
        self.assertEqual(result['root'], str(target.resolve()))
        self.assertEqual(result['branch'], 'main')
        self.assertFalse(result['commitAllowed'])
        rows = {r['path']: r for r in result['files']}
        self.assertFalse(rows['.env']['included'])
        self.assertTrue(rows['.env']['alreadyStaged'])
        self.assertTrue(rows['.env']['reasons'])
        self.assertTrue(rows['app.txt']['included'])
        self.assertNotIn('NEVER_PRINT_THIS_SECRET', json.dumps(result))
        self.assertEqual({str(p.relative_to(target)): p.read_bytes() for p in target.rglob('*') if p.is_file()}, before)
        global_after = self.git(self.root, 'config', '--global', '--list', check=False)
        self.assertEqual((global_after.returncode, global_after.stdout, global_after.stderr),
                         (global_before.returncode, global_before.stdout, global_before.stderr))

    def test_explicit_exclusion_removes_already_staged_secret_and_asserts_before_commit(self):
        self.write(self.root, '.env', 'TOKEN=secret\n')
        self.git(self.root, 'add', '.env')
        snap = self.snapshot()
        self.write(self.root, 'app.txt', 'implementation\n')
        self.index('stage', snapshot=snap, paths=['app.txt'], excludes=['.env'])
        self.assertEqual(self.git(self.root, 'diff', '--cached', '--name-only').stdout.strip(), 'app.txt')
        self.assertTrue((self.root / '.env').is_file())
        self.index('assert-excluded', snapshot=snap)
        self.git(self.root, 'add', '.env')
        result = self.helper(INDEX, {'action': 'assert-excluded', 'cwd': str(self.root), 'snapshot': snap}, False)
        self.assertIn('index', result.stderr.lower())

    def test_stage_keeps_run_inputs_and_drops_protected_captures_and_auto_stash(self):
        # I10: 현재 run 디렉토리는 재개에 필요해 커밋하고, 보호 브랜치 결정 기록과 머신 로컬 stash 기록은 뺀다.
        for name in ('.dev/main/decisions.md', '.dev/develop/decisions.md', '.dev/trunk/decisions.md',
                     '.dev/f3a9-run/auto-stash.txt', '.dev/f3a9-run/handoff.json',
                     '.dev/f3a9-run/decisions.md', '.dev/feat-a/state.md'):
            self.write(self.root, name, 'x\n')
        snap = self.snapshot()
        self.index('stage', snapshot=snap, paths=None, excludes=[], untrack=[])
        staged = sorted(self.git(self.root, 'diff', '--cached', '--name-only').stdout.split())
        self.assertEqual(staged, ['.dev/f3a9-run/decisions.md', '.dev/f3a9-run/handoff.json',
                                  '.dev/feat-a/state.md'])
        self.index('assert-excluded', snapshot=snap)

    def test_stage_drops_question_evidence_token_and_review_copies_without_gitignore_block(self):
        # H5: .dev를 무시하지 않는 저장소에서도 런타임·증거·토큰·재수집되는 diff 사본은 커밋에 섞이지 않는다.
        # 재개에 쓰는 RED 기준선 porcelain·report·state는 그대로 커밋한다.
        dropped = ('pending-question.json', 'answered-question.json', '.question-lock', 'model-dispatches.jsonl',
                   'discarded-question-q1.json', 'logs/test.log', 'evidence/abc.log', 'verify-risk-accepted',
                   'rgr-t1-porcelain.now.txt', 'reports/t1-diff.txt', 'reports/t1-diff-r2.txt')
        kept = ('rgr-t1-porcelain.txt', 'reports/t1-red.md', 'state.md')
        for name in dropped + kept:
            self.write(self.root, f'.dev/feat-a/{name}', 'x\n')
        snap = self.snapshot()
        self.index('stage', snapshot=snap, paths=None, excludes=[], untrack=[])
        staged = sorted(self.git(self.root, 'diff', '--cached', '--name-only').stdout.split())
        self.assertEqual(staged, sorted(f'.dev/feat-a/{name}' for name in kept))
        self.index('assert-excluded', snapshot=snap)
        rows = {row['path']: row for row in self.index('preview')['files']}
        self.assertFalse(rows['.dev/feat-a/evidence/abc.log']['included'])
        self.assertTrue(rows['.dev/feat-a/rgr-t1-porcelain.txt']['included'])

    def load_index_module(self):
        spec = importlib.util.spec_from_file_location('gx_commit_index_dev', INDEX)
        module = importlib.util.module_from_spec(spec)
        with mock.patch.object(sys, 'dont_write_bytecode', True):
            spec.loader.exec_module(module)
        return module

    def test_large_dev_files_are_dropped_and_dev_artifacts_local_keeps_only_plan(self):
        # F11: 큰 .dev 파일(로그)은 모드와 무관하게 빼고 알린다. devArtifacts: local이면 .dev/plan.md만 커밋한다.
        module = self.load_index_module()
        for name in ('.dev/plan.md', '.dev/feat-a/state.md', '.dev/f3a9-run/handoff.json'):
            self.write(self.root, name, 'x\n')
        self.write(self.root, '.dev/feat-a/run.log', 'L' * 64)
        self.write(self.root, 'app.txt', 'changed\n')
        cases = (('commit', ['.dev/f3a9-run/handoff.json', '.dev/feat-a/state.md', '.dev/plan.md', 'app.txt'], []),
                 ('local', ['.dev/plan.md', 'app.txt'],
                  ['.dev/f3a9-run/handoff.json', '.dev/feat-a/run.log', '.dev/feat-a/state.md']))
        for mode, expected, local in cases:
            with self.subTest(mode=mode), mock.patch.object(os, 'environ', self.env), \
                    mock.patch.object(module, 'LARGE_DEV_FILE', 16):
                snap = module.run({'action': 'snapshot', 'cwd': str(self.root)})['snapshot']
                result = module.run({'action': 'stage', 'cwd': str(self.root), 'snapshot': snap, 'paths': None,
                                     'excludes': [], 'untrack': [], 'devArtifacts': mode})
                self.assertEqual(result['largeExcluded'], ['.dev/feat-a/run.log'])
                self.assertEqual(result['devExcluded'], local)
                staged = sorted(self.git(self.root, 'diff', '--cached', '--name-only').stdout.split())
                self.assertEqual(staged, expected)
                module.run({'action': 'assert-excluded', 'cwd': str(self.root), 'snapshot': snap})
                rows = {row['path']: row for row in module.run({'action': 'preview', 'cwd': str(self.root),
                                                                'devArtifacts': mode})['files']}
                self.assertFalse(rows['.dev/feat-a/run.log']['included'])
                self.assertEqual(rows['.dev/feat-a/state.md']['included'], mode == 'commit')
                self.assertTrue(rows['.dev/plan.md']['included'])
                module.run({'action': 'restore', 'cwd': str(self.root), 'snapshot': snap})
        proc = self.helper(INDEX, {'action': 'stage', 'cwd': str(self.root), 'snapshot': self.snapshot(),
                                   'paths': None, 'excludes': [], 'devArtifacts': 'none'}, False)
        self.assertIn('devArtifacts', proc.stderr)

    @unittest.skipUnless(BASH, 'Bash 필요')
    def test_accept_risk_token_matches_current_tree_and_hook_stops_asking(self):
        # M8: gx-commit이 실제 응답으로 받은 위험 수용은 토큰으로 남고, 훅은 같은 트리면 한 번 더 묻지 않는다.
        self.write(self.root, '.dev/feat-a/state.md', 'pipeline: gx-tdd\nstatus: in_progress\nverify-status: pending\n')
        self.write(self.root, 'app.txt', 'unverified\n')
        payload = {'cwd': str(self.root), 'tool_name': 'Bash', 'tool_input': {'command': 'git commit -m wip'}}

        def decision():
            proc = subprocess.run([BASH, str(GUARD)], input=json.dumps(payload), cwd=self.root,
                                  capture_output=True, encoding='utf-8', env=self.env)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout)['hookSpecificOutput']['permissionDecision'] if proc.stdout.strip() else 'PASS'

        self.assertEqual(decision(), 'ask')
        result = self.index('accept-risk')
        self.assertEqual(result['token'], '.dev/feat-a/verify-risk-accepted')
        fingerprint = subprocess.run([sys.executable, str(REPO / 'scripts/codex-fingerprint.py'), '--cwd', str(self.root)],
                                     capture_output=True, encoding='utf-8', env=self.env, check=True).stdout.strip()
        self.assertEqual((self.root / result['token']).read_text(encoding='utf-8'),
                         f"tree: {fingerprint.split(':')[1]}\n")
        self.assertEqual(decision(), 'allow')
        self.write(self.root, 'app.txt', 'changed after acceptance\n')
        self.assertEqual(decision(), 'ask')

    def link_directory(self, link, target):
        link.parent.mkdir(parents=True, exist_ok=True)
        if os.name == 'nt' and subprocess.run(['cmd', '/c', 'mklink', '/J', str(link), str(target)],
                                              capture_output=True).returncode == 0:
            return
        try:
            os.symlink(target, link, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest('junction/symlink를 만들 수 없는 환경')

    def test_accept_risk_refuses_linked_dev_paths_without_writing_outside(self):
        # 토큰 경로 안전: .dev나 작업 디렉터리가 링크(저장소 밖)로 해석되면 토큰을 쓰지 않고 실패한다.
        for name, link in (('dev 링크', '.dev'), ('작업 디렉터리 링크', '.dev/feat-a')):
            with self.subTest(link=link):
                root = self.repository(name, 'feat/a')
                outside = self.parent / f'{name} 밖'
                outside.mkdir()
                self.link_directory(root / link, outside)
                proc = self.helper(INDEX, {'action': 'accept-risk', 'cwd': str(root)}, False)
                self.assertIn('링크', proc.stderr)
                self.assertEqual(list(outside.rglob('*')), [])

    def test_stage_refuses_unresolved_merge_paths_until_marked_resolved(self):
        # M3: 미해결 충돌 경로(git ls-files -u)가 있으면 add -A가 충돌 표식을 해결된 것으로 스테이징한다.
        # helper는 index를 바꾸기 전에 거부하고, git add로 해결 표시한 뒤에는 병합 커밋 스테이징을 진행한다.
        self.git(self.root, 'checkout', '-q', '-b', 'base')
        self.write(self.root, 'app.txt', 'base side\n')
        self.git(self.root, 'commit', '-qam', 'base')
        self.git(self.root, 'checkout', '-q', 'feat/a')
        self.write(self.root, 'app.txt', 'feature side\n')
        self.git(self.root, 'commit', '-qam', 'feature')
        self.assertNotEqual(self.git(self.root, 'merge', '--no-edit', 'base', check=False).returncode, 0)
        self.assertTrue(self.git(self.root, 'ls-files', '-u').stdout)
        self.write(self.root, 'app.txt', 'resolved\n')
        actual = self.root / '.git/index'
        before = actual.read_bytes()
        proc = self.helper(INDEX, {'action': 'stage', 'cwd': str(self.root), 'snapshot': self.snapshot(),
                                   'paths': None, 'excludes': []}, False)
        self.assertIn('ls-files -u', proc.stderr)
        self.assertEqual(actual.read_bytes(), before)
        self.git(self.root, 'add', 'app.txt')
        self.index('stage', snapshot=self.snapshot(), paths=None, excludes=[])
        self.assertEqual(self.git(self.root, 'diff', '--cached', '--name-only').stdout.strip(), 'app.txt')

    def test_failed_commit_restores_partial_staging_deleted_entry_and_worktree(self):
        self.write(self.root, 'app.txt', 'staged\nsecond\n')
        self.git(self.root, 'add', 'app.txt')
        self.write(self.root, 'app.txt', 'staged\nUNSTAGED\n')
        self.write(self.root, 'keep.txt', 'tracked\n')
        self.git(self.root, 'add', 'keep.txt')
        self.git(self.root, 'commit', '-qm', 'keep')
        self.write(self.root, 'app.txt', 'STAGED\nUNSTAGED\n')
        self.git(self.root, 'add', 'app.txt')
        self.write(self.root, 'app.txt', 'STAGED\nsecond-unstaged\n')
        self.git(self.root, 'rm', '--cached', 'keep.txt')
        self.write(self.root, 'loose.txt', 'untracked\n')
        original = self.git(self.root, 'diff', '--cached', '--binary').stdout
        before = {p.name: p.read_bytes() for p in self.root.iterdir() if p.is_file()}
        snap = self.snapshot()
        self.index('stage', snapshot=snap, paths=None, excludes=[])
        failed = self.git(self.root, 'commit', '-m', '', check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.index('restore', snapshot=snap)
        self.assertEqual(self.git(self.root, 'diff', '--cached', '--binary').stdout, original)
        self.assertEqual({p.name: p.read_bytes() for p in self.root.iterdir() if p.is_file()}, before)

    def test_unborn_missing_index_is_removed_on_restore(self):
        self.root = self.parent / '새 저장소'
        self.root.mkdir()
        self.git(self.root, 'init', '-q', '-b', 'feat/new')
        snap = self.snapshot()
        self.write(self.root, 'new.txt', 'new\n')
        self.index('stage', snapshot=snap, paths=None, excludes=[])
        self.index('restore', snapshot=snap)
        self.assertFalse((self.root / '.git/index').exists())
        self.assertTrue((self.root / 'new.txt').is_file())

    def test_changed_head_or_external_index_prevents_destructive_restore(self):
        snap = self.snapshot()
        self.write(self.root, 'app.txt', 'changed\n')
        self.index('stage', snapshot=snap, paths=None, excludes=[])
        self.git(self.root, 'commit', '-qm', 'advance')
        before = (self.root / '.git/index').read_bytes()
        self.helper(INDEX, {'action': 'restore', 'cwd': str(self.root), 'snapshot': snap}, False)
        self.assertEqual((self.root / '.git/index').read_bytes(), before)
        self.assertTrue(Path(snap).exists())

    def test_external_staging_lock_and_damaged_backup_do_not_overwrite_index(self):
        snap = self.snapshot()
        self.write(self.root, 'external.txt', 'external\n')
        self.git(self.root, 'add', 'external.txt')
        before = (self.root / '.git/index').read_bytes()
        self.helper(INDEX, {'action': 'restore', 'cwd': str(self.root), 'snapshot': snap}, False)
        self.assertEqual((self.root / '.git/index').read_bytes(), before)
        self.git(self.root, 'reset', '-q')
        # 새 snapshot은 변경된 상태를 보존하며 기존 snapshot을 덮지 않는다.
        snap2 = self.snapshot()
        self.assertNotEqual(snap, snap2)
        backup = Path(snap2) / 'original.index'
        backup.write_bytes(b'broken')
        before = (self.root / '.git/index').read_bytes()
        self.helper(INDEX, {'action': 'restore', 'cwd': str(self.root), 'snapshot': snap2}, False)
        self.assertEqual((self.root / '.git/index').read_bytes(), before)
        (self.root / '.git/index.lock').write_bytes(b'other owner')
        self.helper(INDEX, {'action': 'restore', 'cwd': str(self.root), 'snapshot': snap2}, False)
        self.assertEqual((self.root / '.git/index.lock').read_bytes(), b'other owner')

    def test_external_persistent_index_flags_are_not_treated_as_stat_refresh(self):
        snap = self.snapshot()
        self.git(self.root, 'update-index', '--assume-unchanged', 'app.txt')
        self.helper(INDEX, {'action': 'restore', 'cwd': str(self.root), 'snapshot': snap}, False)
        self.git(self.root, 'update-index', '--no-assume-unchanged', 'app.txt')
        snap = self.snapshot()
        self.git(self.root, 'update-index', '--skip-worktree', 'app.txt')
        self.helper(INDEX, {'action': 'restore', 'cwd': str(self.root), 'snapshot': snap}, False)

    def test_lock_and_split_index_are_rejected_before_snapshot(self):
        (self.root / '.git/index.lock').write_bytes(b'owner')
        self.helper(INDEX, {'action': 'snapshot', 'cwd': str(self.root)}, False)
        (self.root / '.git/index.lock').unlink()
        self.git(self.root, 'update-index', '--split-index')
        before = (self.root / '.git/index').read_bytes()
        self.helper(INDEX, {'action': 'snapshot', 'cwd': str(self.root)}, False)
        self.assertEqual((self.root / '.git/index').read_bytes(), before)

    def test_worktree_snapshot_uses_its_actual_index(self):
        linked = self.parent / '연결 worktree'
        self.git(self.root, 'worktree', 'add', '-qb', 'feat/linked', str(linked))
        original_root = self.root
        self.root = linked
        result = self.index('snapshot')
        self.assertIn('worktrees', Path(result['index']).parts)
        self.assertNotEqual(Path(result['index']), original_root / '.git/index')
        self.index('restore', snapshot=result['snapshot'])


    def test_partial_stage_unstages_staged_entries_outside_scope_and_reports_them(self):
        self.write(self.root, 'other.txt', 'other\n')
        self.git(self.root, 'add', 'other.txt')
        self.write(self.root, 'app.txt', 'changed\n')
        snap = self.snapshot()
        result = self.index('stage', snapshot=snap, paths=['app.txt'], excludes=[])
        self.assertEqual(result['unstaged'], ['other.txt'])
        self.assertEqual(self.git(self.root, 'diff', '--cached', '--name-only').stdout.strip(), 'app.txt')
        self.assertEqual((self.root / 'other.txt').read_text(encoding='utf-8'), 'other\n')
        # 다시 stage해도 범위가 유지되고 보고할 항목은 없다.
        again = self.index('stage', snapshot=snap, paths=['app.txt'], excludes=[])
        self.assertEqual(again['unstaged'], [])
        self.assertEqual(self.git(self.root, 'diff', '--cached', '--name-only').stdout.strip(), 'app.txt')

    def test_partial_stage_on_unborn_repository_unstages_outside_scope(self):
        self.root = self.parent / '새 저장소 부분'
        self.root.mkdir()
        self.git(self.root, 'init', '-q', '-b', 'feat/new')
        self.write(self.root, 'other.txt', 'other\n')
        self.git(self.root, 'add', 'other.txt')
        self.write(self.root, 'mine.txt', 'mine\n')
        snap = self.snapshot()
        result = self.index('stage', snapshot=snap, paths=['mine.txt'], excludes=[])
        self.assertEqual(result['unstaged'], ['other.txt'])
        self.assertEqual(self.git(self.root, 'diff', '--cached', '--name-only').stdout.strip(), 'mine.txt')

    def test_pathspec_environment_variables_do_not_change_runtime_exclusion(self):
        self.write(self.root, '.dev/f3a9-run/ralph.lock', 'x\n')
        self.write(self.root, 'app.txt', 'changed\n')
        for name in ('GIT_LITERAL_PATHSPECS', 'GIT_NOGLOB_PATHSPECS', 'GIT_ICASE_PATHSPECS'):
            with self.subTest(name=name):
                self.env[name] = '1'
                try:
                    snap = self.snapshot()
                    self.index('stage', snapshot=snap, paths=None, excludes=[])
                    staged = self.git(self.root, 'diff', '--cached', '--name-only').stdout.split()
                    self.assertEqual(staged, ['app.txt'])
                    self.index('assert-excluded', snapshot=snap)
                    self.index('restore', snapshot=snap)
                finally:
                    del self.env[name]

    def test_finish_removes_only_its_own_snapshot_directory(self):
        first = self.snapshot()
        second = self.snapshot()
        self.write(self.root, 'app.txt', 'changed\n')
        self.index('stage', snapshot=first, paths=None, excludes=[])
        self.git(self.root, 'commit', '-qm', 'done')
        self.index('finish', snapshot=first)
        self.assertFalse(Path(first).exists())
        self.assertTrue(Path(second).is_dir())


@unittest.skipUnless(BASH, 'Bash 필요')
class CommitTargetTests(DeliveryFixture):
    def guard(self, command):
        payload = {'cwd': str(self.root), 'tool_name': 'Bash', 'tool_input': {'command': command}}
        proc = subprocess.run([BASH, str(GUARD)], input=json.dumps(payload), cwd=self.root,
                              capture_output=True, encoding='utf-8', env=self.env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)['hookSpecificOutput']['permissionDecision'] if proc.stdout.strip() else 'PASS'

    def test_other_repository_protected_branch_is_denied(self):
        target = self.repository('다른 main repo', 'main')
        self.assertEqual(self.guard(f'git -C "{target.as_posix()}" commit -m probe'), 'deny')

    def test_newline_commit_target_is_checked_but_quoted_message_newline_is_preserved(self):
        target = self.repository('다음 줄 main', 'main')
        self.assertEqual(self.guard(f'git commit -m a\ngit -C "{target.as_posix()}" commit -m b'), 'deny')
        self.assertEqual(self.guard('git commit -m "quoted\nmessage"'), 'PASS')

    def test_svn_deny_has_priority_over_deferred_git_verify_warning(self):
        self.write(self.root, '.dev/feat-a/state.md', 'pipeline: gx-tdd\nstatus: in_progress\nverify-status: pending\n')
        self.assertEqual(self.guard('git commit -m a && svn ci'), 'deny')

    def test_current_main_does_not_block_other_feature_repository(self):
        target = self.repository('다른 feature repo', 'feat/b')
        self.git(self.root, 'switch', '-q', '-c', 'main')
        self.assertEqual(self.guard(f'git -C "{target.as_posix()}" commit -m probe'), 'PASS')

    def test_repeated_quoted_c_uses_target_verify_state(self):
        target = self.repository('검증 대상 repo', 'feat/b')
        self.write(target, '.dev/feat-b/state.md', 'pipeline: gx-tdd\nstatus: in_progress\nverify-status: pending\n')
        command = f"git -C '{self.parent.as_posix()}' -C '{target.name}' commit -m probe"
        self.assertEqual(self.guard(command), 'ask')

    def test_ambiguous_target_is_denied_and_all_chained_targets_are_checked(self):
        self.assertEqual(self.guard('git -C "$UNKNOWN_TARGET" commit -m probe'), 'deny')
        target = self.repository('후속 main', 'main')
        self.assertEqual(self.guard(f'git commit -m a && git -C "{target.as_posix()}" commit -m b'), 'deny')

    def test_later_protected_target_has_priority_over_earlier_verify_warning(self):
        target = self.repository('후속 보호 repo', 'main')
        self.write(self.root, '.dev/feat-a/state.md', 'pipeline: gx-tdd\nstatus: in_progress\nverify-status: pending\n')
        self.assertEqual(self.guard(f'git commit -m a && git -C "{target.as_posix()}" commit -m b'), 'deny')

    def test_failing_python3_alias_falls_back_to_python(self):
        # Windows의 python3는 Store 별칭이거나 3.10 미만일 수 있다. 첫 후보만 보고 모든 커밋을 막지 않는다.
        shims = self.parent / 'shims'
        shims.mkdir()
        for name, body in (('python3', '#!/bin/sh\nexit 1\n'),
                           ('python', f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n')):
            (shims / name).write_text(body, encoding='utf-8', newline='\n')
            (shims / name).chmod(0o755)
        self.env['PATH'] = str(shims) + os.pathsep + self.env['PATH']
        self.assertEqual(self.guard('git commit -m probe'), 'PASS')

    def test_unsupported_git_directory_override_is_denied(self):
        target = self.repository('별도 gitdir main', 'main')
        self.assertEqual(self.guard(f'git --git-dir="{(target / ".git").as_posix()}" commit -m probe'), 'deny')
        self.assertEqual(self.guard('git --no-pager log --grep commit'), 'PASS')


class ReviewDiffTests(DeliveryFixture):
    def collect(self, scope='diff', output=None):
        output = output or self.root / '.dev/feat-a/diff.txt'
        result = self.helper(DIFF, {'cwd': str(self.root), 'base': 'HEAD', 'scope': scope,
                                    'output': str(output)})
        result['text'] = Path(output).read_bytes().decode('utf-8', errors='replace')
        return result

    def test_stat_preserves_untracked_names_and_counts_without_touching_index(self):
        self.write(self.root, '새 파일.txt', 'new\ncode\n')
        self.write(self.root, '.dev/feat-a/diff.txt', 'generated\n')
        before = (self.root / '.git/index').read_bytes()
        result = self.collect('stat')
        self.assertIn('새 파일.txt', result['files'])
        self.assertIn('새 파일.txt', result['text'])
        self.assertIn('2', result['text'])
        self.assertFalse(any(p.startswith('.dev/') for p in result['files']))
        self.assertEqual((self.root / '.git/index').read_bytes(), before)

    def test_large_untracked_diff_switches_to_stat_without_losing_file(self):
        self.write(self.root, 'large.txt', 'new\n' * 510)
        result = self.collect()
        self.assertEqual(result['scope'], 'stat')
        self.assertIn('large.txt', result['files'])
        self.assertIn('510', result['text'])

    def test_small_untracked_diff_and_staged_changes_are_both_present(self):
        self.write(self.root, 'app.txt', 'tracked change\n')
        self.git(self.root, 'add', 'app.txt')
        self.write(self.root, 'new.txt', 'untracked change\n')
        result = self.collect()
        self.assertEqual(result['scope'], 'diff')
        self.assertEqual(result['files'], ['app.txt', 'new.txt'])
        self.assertIn('+tracked change', result['text'])
        self.assertIn('+untracked change', result['text'])


    def test_stdout_is_summary_only_and_diff_is_written_to_output_file(self):
        self.write(self.root, 'app.txt', 'tracked change\n')
        output = self.root / '.dev/feat-a/diff.txt'
        proc = subprocess.run([sys.executable, str(DIFF)], capture_output=True, env=self.env, cwd=self.root,
                              input=json.dumps({'cwd': str(self.root), 'base': 'HEAD', 'scope': 'diff',
                                                'output': str(output)}).encode('utf-8'))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        summary = json.loads(proc.stdout)
        self.assertNotIn('text', summary)
        self.assertEqual(summary['output'], str(output))
        self.assertEqual(summary['files'], ['app.txt'])
        self.assertFalse(summary['reduced'])
        self.assertIn(b'+tracked change', output.read_bytes())

    def test_large_diff_reports_reduced_summary(self):
        self.write(self.root, 'large.txt', 'new\n' * 510)
        self.assertTrue(self.collect()['reduced'])

    def test_legacy_encoded_source_bytes_are_preserved(self):
        raw = '한글 주석\n'.encode('cp949')
        (self.root / 'legacy.txt').write_bytes(raw)
        output = self.root / '.dev/feat-a/diff.txt'
        self.collect(output=output)
        data = output.read_bytes()
        self.assertIn(b'+' + raw, data)
        self.assertNotIn('�'.encode('utf-8'), data)

    def test_output_file_outside_dev_is_not_mixed_into_next_diff(self):
        output = self.root / 'out/diff.txt'
        self.write(self.root, 'new.txt', 'change\n')
        first = self.collect(output=output)
        self.assertNotIn('out/diff.txt', first['files'])
        second = self.collect(output=output)
        self.assertEqual(second['files'], ['new.txt'])
        self.assertNotIn('out/diff.txt', second['text'])
        self.assertNotIn('diff --git a/out', second['text'])

    def test_many_untracked_files_are_all_present_without_touching_index(self):
        before = (self.root / '.git/index').read_bytes()
        names = [f'새 {n}.txt' for n in range(12)] + ['dir/중첩.txt']
        for name in names:
            self.write(self.root, name, f'body {name}\n')
        result = self.collect()
        self.assertEqual(sorted(result['untracked']), sorted(names))
        for name in names:
            self.assertIn(f'+body {name}', result['text'])
        self.assertEqual((self.root / '.git/index').read_bytes(), before)


if __name__ == '__main__':
    unittest.main()
