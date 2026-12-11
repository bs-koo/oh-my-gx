import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


HELPER = Path(__file__).resolve().parents[1] / 'scripts' / 'gx-verify-target.py'


class StandaloneCommitTest(unittest.TestCase):
    def test_unborn_repo_without_state_allows_standalone_commit(self):
        with tempfile.TemporaryDirectory(prefix='gx-verify-unborn-') as tmp:
            root = Path(tmp).resolve()
            subprocess.run(['git', '-C', str(root), 'init', '-q', '-b', 'test'], check=True)
            result = subprocess.run([sys.executable, str(HELPER), '--cwd', str(root), 'check', '--target', 'index'],
                                    capture_output=True, text=True, encoding='utf-8', check=True)
            status = json.loads(result.stdout)
            self.assertEqual(status['gate'], 'untracked')
            self.assertEqual(status['commit'], '')
            self.assertEqual(status['branch'], 'test')


@unittest.skipUnless(shutil.which('svn') and shutil.which('svnadmin'), 'SVN 필요')
class SvnFreshnessTest(unittest.TestCase):
    def test_working_copy_content_properties_and_commit_advice(self):
        with tempfile.TemporaryDirectory(prefix='gx-svn-check-') as tmp:
            root = Path(tmp).resolve()
            repo, wc = root / 'repo', root / 'wc'
            subprocess.run(['svnadmin', 'create', str(repo)], check=True)
            subprocess.run(['svn', 'checkout', '-q', repo.as_uri(), str(wc)], check=True)
            def svn(*args):
                subprocess.run(['svn', *args], cwd=wc, check=True, capture_output=True)
            def proof():
                return subprocess.check_output([sys.executable, str(HELPER.with_name('gx-svn-fingerprint.py')),
                                                '--cwd', str(wc)], encoding='utf-8').strip()
            source = wc / 'rule.txt'
            source.write_text('first', encoding='utf-8')
            svn('add', 'rule.txt')
            svn('commit', '-m', 'fixture')
            original = proof()
            state = wc / '.dev/trunk/state.md'
            state.parent.mkdir(parents=True)
            state.write_text(f'pipeline: gx-tdd\nstatus: in_progress\nverify-status: passed\n'
                             f'verify-fingerprint: {original}\n', encoding='utf-8')
            self.assertEqual(proof(), original)
            bash = 'C:/Program Files/Git/bin/bash.exe'
            if not Path(bash).is_file():
                bash = shutil.which('bash')
            def hook():
                guard = HELPER.parents[1] / '.claude/hooks/pre-tool-guard.sh'
                args = json.dumps({'tool_name': 'Bash', 'tool_input': {'command': 'svn commit'}})
                response = subprocess.check_output([bash, str(guard)], cwd=wc, input=args, encoding='utf-8')
                decision = json.loads(response)['hookSpecificOutput']
                self.assertEqual(decision['permissionDecision'], 'deny')
                return decision['permissionDecisionReason']
            if bash:
                self.assertNotIn('지문 불일치', hook())
            source.write_text('new source', encoding='utf-8')
            self.assertNotEqual(proof(), original)
            if bash:
                self.assertIn('지문 불일치', hook())
            svn('revert', 'rule.txt')
            svn('propset', 'gx:example', 'one', 'rule.txt')
            first = proof()
            svn('propset', 'gx:example', 'two', 'rule.txt')
            self.assertNotEqual(first, proof())
            folder = wc / 'untracked'
            folder.mkdir()
            extra = folder / 'model.txt'
            extra.write_text('one', encoding='utf-8')
            first = proof()
            extra.write_text('two', encoding='utf-8')
            self.assertNotEqual(first, proof())


class VerificationTargetTest(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory(prefix='gx-verify-fixture-')
        self.addCleanup(fixture.cleanup)
        self.repo = Path(fixture.name).resolve()
        self.git('init', '-q', '-b', 'test')
        self.git('config', 'user.name', 'GX Test')
        self.git('config', 'user.email', 'gx@example.invalid')
        self.path = self.repo / 'answer.txt'
        self.path.write_text('committed', encoding='utf-8')
        self.git('add', 'answer.txt')
        self.git('commit', '-qm', 'initial')

    def git(self, *args):
        return subprocess.check_output(['git', '-C', str(self.repo), *args]).decode().strip()

    def call(self, *args, check=True):
        result = subprocess.run([sys.executable, str(HELPER), '--cwd', str(self.repo), *args],
                                capture_output=True, text=True, encoding='utf-8', check=check)
        return json.loads(result.stdout) if check else result

    def start(self, target):
        started = self.call('start', '--target', target)
        self.addCleanup(self.call, 'close', '--session', started['session'], check=False)
        return started

    def test_template_comments_and_branch_ownership(self):
        self.git('switch', '-qc', 'feat/a-b')
        state = self.repo / '.dev/feat-a-b/state.md'
        state.parent.mkdir(parents=True)
        state.write_text('pipeline: gx-tdd\nstatus: in_progress        # completed, cancelled\n'
                         'branch: "feat/a-b"  # 작업 브랜치\n', encoding='utf-8')
        self.assertEqual(self.call('check', '--target', 'index')['gate'], 'required')
        self.git('switch', '-qc', 'feat-a/b')
        state.write_text('pipeline: gx-tdd\nbranch: feat/a-b\nstatus: cancelled\n', encoding='utf-8')
        self.assertEqual(self.call('check', '--target', 'index')['gate'], 'migration-required')
        failed = self.call('start', '--target', 'worktree', check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('migration-required', failed.stderr)
        state.write_text('pipeline: gx-tdd\nstatus: cancelled\n', encoding='utf-8')
        self.assertEqual(self.call('check', '--target', 'head')['gate'], 'migration-required')

    def test_tag_named_like_branch_still_finds_work_record_and_protected_branch(self):
        # 짧은 이름(rev-parse --abbrev-ref)은 같은 이름의 태그가 있으면 heads/<브랜치>가 되어 작업 기록을 찾지 못하고
        # (untracked로 통과) 보호 브랜치 이름도 heads/main으로 보고했다.
        self.git('switch', '-qc', 'feat/tag')
        state = self.repo / '.dev/feat-tag/state.md'
        state.parent.mkdir(parents=True)
        state.write_text('pipeline: gx-tdd\nstatus: in_progress\nverify-status: pending\n', encoding='utf-8')
        self.git('tag', 'feat/tag')
        status = self.call('check', '--target', 'index')
        self.assertEqual(status['branch'], 'feat/tag')
        self.assertEqual(status['gate'], 'required')
        self.git('switch', '-qc', 'main')
        self.git('tag', 'main')
        self.assertEqual(self.call('check', '--target', 'index')['branch'], 'main')

    def test_pr_verifies_commit_without_dirty_worktree_or_staged_edits(self):
        self.path.write_text('staged', encoding='utf-8')
        self.git('add', 'answer.txt')
        self.path.write_text('working', encoding='utf-8')
        before = self.git('status', '--porcelain')
        started = self.start('head')
        self.assertEqual((Path(started['directory']) / self.path.name).read_text(encoding='utf-8'), 'committed')
        verified = self.call('finish', '--session', started['session'])
        self.assertEqual(verified['commit'], self.git('rev-parse', 'HEAD'))
        self.assertEqual(self.git('status', '--porcelain'), before)
        self.assertEqual(self.git('show', ':answer.txt'), 'staged')
        self.assertEqual(self.path.read_text(encoding='utf-8'), 'working')

    def test_selected_commit_verifies_index_and_catches_new_staging(self):
        self.path.write_text('staged', encoding='utf-8')
        self.git('add', 'answer.txt')
        self.path.write_text('working', encoding='utf-8')
        started = self.start('index')
        checked_file = Path(started['directory']) / self.path.name
        self.assertEqual(checked_file.read_text(encoding='utf-8'), 'staged')
        self.git('add', 'answer.txt')
        failed = self.call('finish', '--session', started['session'], check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('대상', failed.stderr)
        self.assertEqual(self.git('show', ':answer.txt'), 'working')

    def test_source_modified_between_start_and_finish_fails(self):
        started = self.start('worktree')
        self.path.write_text('changed during verification', encoding='utf-8')
        failed = self.call('finish', '--session', started['session'], check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('대상', failed.stderr)

    def test_isolated_checkout_modified_between_start_and_finish_fails(self):
        self.path.write_text('working', encoding='utf-8')
        started = self.start('head')
        (Path(started['directory']) / self.path.name).write_text('generated', encoding='utf-8')
        failed = self.call('finish', '--session', started['session'], check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('실행 위치', failed.stderr)

    def test_previous_work_scope_and_unmigrated_pipeline_block_direct_handoff(self):
        self.assertEqual(self.call('check', '--target', 'head')['gate'], 'untracked')
        state = self.repo / '.dev' / 'test' / 'state.md'
        state.parent.mkdir(parents=True)
        state.write_text('pipeline: gx-tdd\nstatus: in_progress\ncurrent-step: 범위 종료 확인\n', encoding='utf-8')
        self.assertEqual(self.call('check', '--target', 'head')['gate'], 'closed')
        state.write_text('pipeline: gx-dev\nstatus: in_progress\n', encoding='utf-8')
        self.assertEqual(self.call('check', '--target', 'index')['gate'], 'migration-required')
        state.write_text('pipeline: custom-review\nstatus: started\n', encoding='utf-8')
        self.assertEqual(self.call('check', '--target', 'index')['gate'], 'untracked')
        state.write_text('phase: implement\nstatus: in_progress\n', encoding='utf-8')
        self.assertEqual(self.call('check', '--target', 'index')['gate'], 'migration-required')
        state.write_text('pipeline: gx-tdd\nstatus: in_progress\nflags: [--ralph]\n', encoding='utf-8')
        self.assertEqual(self.call('check', '--target', 'index')['gate'], 'retired')
        current = self.call('check', '--target', 'worktree')
        proof = f'verify-status: passed\nverify-fingerprint: {current["fingerprint"]}\n'
        for fields in (
            'pipeline: gx-tdd\nstatus: pending\n',
            'pipeline: gx-dev\npipeline: gx-tdd\nstatus: in_progress\n',
            'pipeline: gx-dev\nstatus: in_progress\nstatus: completed\n',
        ):
            with self.subTest(fields=fields):
                state.write_text(fields + proof, encoding='utf-8')
                self.assertEqual(self.call('check', '--target', 'index')['gate'], 'migration-required')
        state.write_text('pipeline: gx-tdd\nstatus: completed\n' + proof, encoding='utf-8')
        self.assertEqual(self.call('check', '--target', 'head')['gate'], 'passed')

    def record_worktree_pass(self):
        working = self.call('check', '--target', 'worktree')
        state = self.repo / '.dev' / 'test' / 'state.md'
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text('pipeline: gx-tdd\nstatus: in_progress\nverify-status: passed\n'
                         f'verify-fingerprint: {working["fingerprint"]}\nverify-tree: {working["tree"]}\n',
                         encoding='utf-8')

    def test_required_target_names_worktree_files_left_out_of_a_verified_worktree(self):
        self.path.write_text('staged', encoding='utf-8')
        self.git('add', self.path.name)
        (self.repo / 'later.txt').write_text('not staged', encoding='utf-8')
        self.record_worktree_pass()
        # 훅이 부르는 일반 check는 gate만 판정하고 작업 트리 전체를 다시 읽지 않는다.
        self.assertNotIn('worktreeVerified', self.call('check', '--target', 'index'))
        index = self.call('check', '--target', 'index', '--explain')
        self.assertEqual({key: index.get(key) for key in ('gate', 'worktreeVerified', 'notInTarget', 'notInTargetTruncated')},
                         {'gate': 'required', 'worktreeVerified': True, 'notInTarget': ['later.txt'],
                          'notInTargetTruncated': False})
        head = self.call('check', '--target', 'head', '--explain')
        self.assertEqual((head['gate'], head['notInTarget']), ('required', ['answer.txt', 'later.txt']))
        self.assertNotIn('worktreeVerified', self.call('check', '--target', 'worktree', '--explain'))
        # 검증한 작업 트리가 바뀌면 빠진 파일로 설명하지 않는다.
        (self.repo / 'later.txt').write_text('edited after verify', encoding='utf-8')
        index = self.call('check', '--target', 'index', '--explain')
        self.assertEqual((index['gate'], index['worktreeVerified']), ('required', False))
        self.assertNotIn('notInTarget', index)

    def test_not_in_target_list_is_capped(self):
        for number in range(55):
            (self.repo / f'new{number:02}.txt').write_text('new', encoding='utf-8')
        self.record_worktree_pass()
        index = self.call('check', '--target', 'index', '--explain')
        self.assertEqual(index['notInTarget'], [f'new{number:02}.txt' for number in range(50)])
        self.assertTrue(index['notInTargetTruncated'])

    def test_difference_hidden_from_status_is_not_explained_as_left_out_files(self):
        # assume-unchanged 파일의 수정은 작업 트리 지문에는 들어가지만 git status에는 보이지 않는다.
        hidden = self.repo / 'hidden.txt'
        hidden.write_text('base', encoding='utf-8')
        self.git('add', hidden.name)
        self.git('commit', '-qm', 'hidden')
        self.git('update-index', '--assume-unchanged', hidden.name)
        hidden.write_text('changed but hidden', encoding='utf-8')
        self.record_worktree_pass()
        index = self.call('check', '--target', 'index', '--explain')
        self.assertEqual((index['gate'], index['worktreeVerified']), ('required', False))
        self.assertNotIn('notInTarget', index)

    def test_finish_names_files_created_or_changed_during_verification(self):
        (self.repo / 'draft.txt').write_text('before', encoding='utf-8')
        (self.repo / 'stable.txt').write_text('untouched', encoding='utf-8')
        started = self.start('worktree')
        (self.repo / 'coverage').mkdir()
        (self.repo / 'coverage/report.txt').write_text('generated', encoding='utf-8')
        (self.repo / 'draft.txt').write_text('after', encoding='utf-8')
        self.path.write_text('rewritten by a test', encoding='utf-8')
        (self.repo / '.dev/test').mkdir(parents=True)
        (self.repo / '.dev/test/log.txt').write_text('runtime', encoding='utf-8')
        failed = self.call('finish', '--session', started['session'], check=False)
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn('검증이 끝나기 전에 대상이 변경됐습니다(새 파일: coverage/report.txt; 변경: answer.txt, draft.txt)',
                      failed.stderr)
        self.assertIn('.gitignore', failed.stderr)
        self.assertNotIn('stable.txt', failed.stderr)
        self.assertNotIn('.dev', failed.stderr)

    def test_run_location_failure_names_files_created_by_the_run(self):
        # index·head 검증은 실행 위치(임시 체크아웃 또는 같은 내용의 원본)에서 테스트가 만든 파일로 실패한다.
        for isolated in (True, False):
            with self.subTest(isolated=isolated):
                self.path.write_text('working' if isolated else 'committed', encoding='utf-8')
                started = self.start('index')
                directory = Path(started['directory'])
                self.assertEqual(directory != self.repo, isolated)
                (directory / 'coverage').mkdir(exist_ok=True)
                (directory / 'coverage/report.txt').write_text('generated', encoding='utf-8')
                failed = self.call('finish', '--session', started['session'], check=False)
                self.assertNotEqual(failed.returncode, 0)
                self.assertIn('검증 실행 위치의 코드가 선택한 대상과 다릅니다(새 파일: coverage/report.txt). '
                              '테스트가 만든 산출물이면 .gitignore에 넣거나 지운 뒤 다시 검증하세요', failed.stderr)
                shutil.rmtree(directory / 'coverage')

    def test_dirty_worktree_pass_cannot_authorize_a_different_head_or_index(self):
        self.path.write_text('staged', encoding='utf-8')
        self.git('add', self.path.name)
        self.path.write_text('working', encoding='utf-8')
        state = self.repo / '.dev' / 'test' / 'state.md'
        state.parent.mkdir(parents=True)
        working = self.call('check', '--target', 'worktree')
        state.write_text('pipeline: gx-tdd\nstatus: in_progress\nverify-status: passed\n'
                         f'verify-fingerprint: {working["fingerprint"]}\nverify-tree: {working["tree"]}\n',
                         encoding='utf-8')
        self.assertEqual(self.call('check', '--target', 'head')['gate'], 'required')
        self.assertEqual(self.call('check', '--target', 'index')['gate'], 'required')
        self.assertEqual(self.call('check', '--target', 'worktree')['gate'], 'passed')
