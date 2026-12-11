"""커밋 준비(prepare)·커밋(commit) 한 번 호출, 민감·런타임 파일 제외, 삭제 경로 지정, 같은 초 수정 보존의 실제 Git 동작."""
import importlib.util
import json
import os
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

    def edit_in_index_second(self, name='app.txt'):
        """index 파일과 같은 초·같은 크기로 고친다. Git은 index 파일 시각으로만 이 수정을 알아챈다(racy-git)."""
        # Linux ctime은 utime으로 되돌릴 수 없어 비교에서 뺀다. 이 호출 뒤 prepare 전까지 git status를 돌리지 않는다.
        self.git(self.root, 'config', 'core.trustctime', 'false')
        path = self.root / name
        moment = int(path.stat().st_mtime) - 100
        os.utime(path, (moment, moment))
        self.git(self.root, 'update-index', '-q', '--refresh')
        path.write_bytes(path.read_bytes().upper())
        os.utime(path, (moment, moment))
        os.utime(self.root / '.git/index', (moment, moment))

    def test_prepare_stages_an_edit_made_in_the_index_second(self):
        self.edit_in_index_second()
        self.assertEqual(self.index('prepare')['files'], [{'status': 'M', 'path': 'app.txt'}])

    def test_restore_keeps_an_edit_made_in_the_index_second_visible(self):
        self.edit_in_index_second()
        self.index('restore', snapshot=self.snapshot())
        self.assertEqual(self.git(self.root, 'status', '--porcelain').stdout, ' M app.txt\n')

    def test_finish_keeps_an_edit_made_in_the_index_second_visible(self):
        self.write(self.root, 'kept.txt', 'kept\n')
        self.write(self.root, 'other.txt', 'other\n')
        self.git(self.root, 'add', '-A')
        self.git(self.root, 'commit', '-qm', 'files')
        self.write(self.root, 'other.txt', 'staged other\n')
        self.git(self.root, 'add', 'other.txt')
        self.write(self.root, 'app.txt', 'mine\n')
        prepared = self.index('prepare', paths=['app.txt'])
        self.git(self.root, 'commit', '-qm', 'feat: mine')
        self.edit_in_index_second('kept.txt')
        self.assertEqual(self.index('finish', snapshot=prepared['snapshot']),
                         {'finished': True, 'restoredStaging': ['other.txt']})
        self.assertEqual(self.git(self.root, 'status', '--porcelain').stdout, ' M kept.txt\nM  other.txt\n')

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

    def message(self, content='feat: 커밋 도우미\n\n- 준비한 스테이징을 한 번에 커밋한다\n'):
        path = self.parent / 'commit-message.txt'
        path.write_bytes(content.encode('utf-8'))
        return path

    def commit(self, snapshot, success=True, claude_code=False, **fields):
        if 'messageFile' not in fields:
            fields['messageFile'] = str(self.message())
        # Claude Code는 Bash 환경에 CLAUDECODE=1을 둔다. 테스트를 돌린 하네스와 무관하게 여기서 정한다.
        env = {key: value for key, value in self.env.items() if key != 'CLAUDECODE'}
        if claude_code:
            env['CLAUDECODE'] = '1'
        proc = subprocess.run([sys.executable, str(INDEX)], cwd=self.root, env=env, capture_output=True,
                              encoding='utf-8', input=json.dumps({'action': 'commit', 'cwd': str(self.root),
                                                                 'snapshot': snapshot, 'acceptRisk': False, **fields}))
        self.assertEqual(proc.returncode == 0, success, proc.stderr)
        return json.loads(proc.stdout) if success else proc

    def head(self):
        return self.git(self.root, 'rev-parse', 'HEAD').stdout.strip()

    def verify_check(self, target):
        return json.loads(subprocess.run([sys.executable, str(INDEX.with_name('gx-verify-target.py')),
                                          '--cwd', str(self.root), 'check', '--target', target],
                                         capture_output=True, encoding='utf-8', env=self.env, check=True).stdout)

    def tdd_state(self, proof=None):
        """proof가 있으면 그 지문의 통과 기록, 없으면 검증 전 기록을 쓴다."""
        verify = (f'verify-status: passed\nverify-fingerprint: {proof["fingerprint"]}\nverify-tree: {proof["tree"]}\n'
                  if proof else 'verify-status: pending\n')
        self.write(self.root, '.dev/feat-a/state.md', 'pipeline: gx-tdd\nstatus: in_progress\n' + verify)

    def pre_commit(self, body):
        hook = self.root / '.git/empty-hooks/pre-commit'
        hook.write_bytes(('#!/bin/sh\n' + body).encode('utf-8'))
        hook.chmod(0o755)

    def test_commit_action_commits_the_prepared_files_with_the_message_file(self):
        self.write(self.root, 'app.txt', 'changed\n')
        prepared = self.index('prepare')
        content = 'feat: 커밋 도우미\n\n- 메시지 파일을 그대로 쓴다\n'
        result = self.commit(prepared['snapshot'], messageFile=str(self.message(content)))
        self.assertEqual(result, {'committed': True, 'commit': self.head(), 'subject': 'feat: 커밋 도우미',
                                  'files': [{'status': 'M', 'path': 'app.txt'}], 'gate': 'untracked',
                                  'unverified': False, 'restoredStaging': []})
        self.assertEqual(self.git(self.root, 'cat-file', 'commit', 'HEAD').stdout.split('\n\n', 1)[1], content)
        self.assertEqual(self.snapshots(), [])

    def test_commit_action_proceeds_for_passed_and_cancelled_records(self):
        for status in ('passed', 'cancelled'):
            with self.subTest(status=status):
                self.write(self.root, 'app.txt', status + '\n')
                prepared = self.index('prepare', paths=['app.txt'])
                if status == 'passed':
                    self.tdd_state(self.verify_check('index'))
                else:
                    self.write(self.root, '.dev/feat-a/state.md', 'pipeline: gx-tdd\nstatus: cancelled\n')
                result = self.commit(prepared['snapshot'])
                self.assertEqual((result['committed'], result['gate'], result['unverified']), (True, status, False))

    def test_commit_action_leaves_staging_prepared_when_verification_is_required(self):
        self.tdd_state()
        self.write(self.root, 'app.txt', 'changed\n')
        prepared = self.index('prepare', paths=['app.txt'])
        before = self.head()
        result = self.commit(prepared['snapshot'])
        self.assertEqual(result, {'committed': False, 'gate': 'required', 'snapshot': prepared['snapshot'],
                                  'worktreeVerified': False})
        self.assertEqual((self.head(), self.staged()), (before, ['app.txt']))

    def test_commit_action_explains_files_left_out_of_a_verified_worktree(self):
        self.write(self.root, 'app.txt', 'changed\n')
        self.write(self.root, 'extra.txt', 'later\n')
        self.tdd_state(self.verify_check('worktree'))
        prepared = self.index('prepare', paths=['app.txt'])
        result = self.commit(prepared['snapshot'])
        self.assertEqual({key: result.get(key) for key in ('committed', 'gate', 'worktreeVerified', 'notInTarget',
                                                           'notInTargetTruncated')},
                         {'committed': False, 'gate': 'required', 'worktreeVerified': True,
                          'notInTarget': ['extra.txt'], 'notInTargetTruncated': False})

    def test_commit_action_accepts_risk_only_in_claude_code(self):
        # 하위 프로세스 커밋은 PreToolUse 훅이 보지 않으므로 도우미가 직접 Claude Code인지 확인한다.
        self.tdd_state()
        self.write(self.root, 'app.txt', 'changed\n')
        prepared = self.index('prepare', paths=['app.txt'])
        before = self.head()
        refused = self.commit(prepared['snapshot'], acceptRisk=True)
        self.assertEqual((refused['committed'], refused['gate'], refused['notice']),
                         (False, 'required', '위험 수용 커밋은 Claude Code에서만 합니다'))
        self.assertEqual((self.head(), self.staged()), (before, ['app.txt']))
        result = self.commit(prepared['snapshot'], acceptRisk=True, claude_code=True)
        self.assertEqual((result['committed'], result['gate'], result['unverified']), (True, 'required', True))

    def test_commit_action_names_the_commit_when_finishing_fails(self):
        """커밋이 생긴 뒤의 실패는 종류와 무관하게 SHA를 알려 restore로 되돌리려 하지 않게 한다."""
        spec = importlib.util.spec_from_file_location('gx_commit_index', INDEX)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        original = module.run

        def failing(payload):
            if payload['action'] == 'finish':
                raise OSError('파일을 지우지 못했습니다')
            return original(payload)

        module.run = failing
        self.write(self.root, 'app.txt', 'changed\n')
        prepared = self.index('prepare', paths=['app.txt'])
        with self.assertRaises(ValueError) as caught:
            module.commit(self.root, {'cwd': str(self.root), 'snapshot': prepared['snapshot'],
                                      'messageFile': str(self.message())})
        self.assertIn(self.head(), str(caught.exception))
        self.assertIn('restore하지 마세요', str(caught.exception))

    def test_commit_action_refuses_protected_branch_and_detached_head(self):
        for switch, expected in ((('switch', '-qc', 'main'), 'main'), (('switch', '-q', '--detach'), 'detached HEAD')):
            with self.subTest(branch=expected):
                self.git(self.root, *switch)
                self.write(self.root, 'app.txt', expected + '\n')
                prepared = self.index('prepare', paths=['app.txt'])
                before = self.head()
                error = self.commit(prepared['snapshot'], success=False)
                self.assertIn(expected, error.stderr)
                self.assertEqual((self.head(), self.staged()), (before, ['app.txt']))
                self.index('restore', snapshot=prepared['snapshot'])

    def test_commit_action_reports_a_failed_commit_hook_and_keeps_staging(self):
        self.write(self.root, 'app.txt', 'changed\n')
        self.pre_commit('echo "lint failed" >&2\nexit 1\n')
        prepared = self.index('prepare', paths=['app.txt'])
        before = self.head()
        result = self.commit(prepared['snapshot'])
        self.assertEqual((result['committed'], result['gate'], result['snapshot']),
                         (False, 'untracked', prepared['snapshot']))
        self.assertIn('lint failed', result['error'])
        self.assertEqual((self.head(), self.staged()), (before, ['app.txt']))
        self.assertTrue((Path(prepared['snapshot']) / 'metadata.json').is_file())

    def test_commit_action_reports_a_commit_changed_by_its_hook(self):
        self.write(self.root, 'app.txt', 'changed\n')
        self.pre_commit('echo formatted > formatter.txt\ngit add formatter.txt\n')
        prepared = self.index('prepare', paths=['app.txt'])
        error = self.commit(prepared['snapshot'], success=False)
        self.assertIn(self.head(), error.stderr)
        self.assertIn('실제 커밋', error.stderr)
        self.assertIn('restore하지 마세요', error.stderr)
        # PR 검증은 그 커밋을 막고 지울 표식을 알린다. 사용자가 확인해 표식을 지우면 다시 검증할 수 있다.
        checked = self.verify_check('head')
        self.assertEqual(checked['gate'], 'commit-mismatch')
        self.assertEqual([item['commit'] for item in checked['unverifiedCommits']], [self.head()])
        Path(checked['unverifiedCommits'][0]['marker']).unlink()
        self.assertEqual(self.verify_check('head')['gate'], 'untracked')

    def merge_in_progress(self):
        """base 브랜치를 병합하다 app.txt가 충돌한 상태를 만들고 작업 파일만 해결한다(아직 git add 전)."""
        self.git(self.root, 'checkout', '-q', '-b', 'base')
        self.write(self.root, 'app.txt', 'base side\n')
        self.git(self.root, 'commit', '-qam', 'base')
        self.git(self.root, 'checkout', '-q', 'feat/a')
        self.write(self.root, 'app.txt', 'feature side\n')
        self.git(self.root, 'commit', '-qam', 'feature')
        self.assertNotEqual(self.git(self.root, 'merge', '--no-edit', 'base', check=False).returncode, 0)
        self.write(self.root, 'app.txt', 'resolved\n')

    def test_commit_action_leaves_an_unverified_merge_commit_to_git_commit(self):
        self.merge_in_progress()
        self.tdd_state()
        # 미해결 충돌이 남아 있으면 지금처럼 준비하지 않는다.
        self.assertIn('ls-files -u', self.helper(INDEX, {'action': 'prepare', 'cwd': str(self.root)}, False).stderr)
        self.git(self.root, 'add', 'app.txt')
        prepared = self.index('prepare')
        before = self.head()
        # 위험 수용을 받았어도 병합 마무리 커밋은 훅이 판정하도록 넘긴다.
        result = self.commit(prepared['snapshot'], acceptRisk=True)
        self.assertEqual(result, {'committed': False, 'gate': 'required', 'merging': True,
                                  'snapshot': prepared['snapshot'],
                                  'notice': '병합 마무리 커밋은 git commit -F로 직접 하세요(훅이 판정합니다)'})
        self.assertEqual(self.head(), before)
        self.assertTrue(self.git(self.root, 'rev-parse', '-q', '--verify', 'MERGE_HEAD', check=False).stdout.strip())

    def test_commit_action_commits_a_verified_merge(self):
        self.merge_in_progress()
        self.git(self.root, 'add', 'app.txt')
        prepared = self.index('prepare')
        self.tdd_state(self.verify_check('index'))
        result = self.commit(prepared['snapshot'])
        self.assertEqual((result['committed'], result['gate']), (True, 'passed'))
        self.assertEqual(len(self.git(self.root, 'show', '-s', '--format=%P', 'HEAD').stdout.split()), 2)

    def test_commit_action_needs_an_existing_absolute_message_file(self):
        self.write(self.root, 'app.txt', 'changed\n')
        prepared = self.index('prepare', paths=['app.txt'])
        for value in ('message.txt', str(self.parent / 'missing.txt'), None):
            with self.subTest(messageFile=value):
                self.assertIn('messageFile', self.commit(prepared['snapshot'], False, messageFile=value).stderr)
        self.assertEqual(self.staged(), ['app.txt'])

    def test_nested_dev_worktree_and_old_risk_token_are_not_committed(self):
        # .dev를 공유하는 저장소에서 .dev/worktrees/<이름> 워크트리가 add -A로 gitlink가 되어 커밋에 섞이지 않는다.
        # 이전 버전이 남긴 위험 수용 토큰도 런타임 파일로 뺀다.
        self.git(self.root, 'worktree', 'add', '-q', '-b', 'feat/wt1', '.dev/worktrees/wt1')
        self.write(self.root, '.dev/feat-a/verify-risk-accepted', 'tree: 000000000000\n')
        self.write(self.root, 'app.txt', 'changed\n')
        rows = {row['path']: row for row in self.index('preview')['files']}
        for path in ('.dev/worktrees/wt1/', '.dev/feat-a/verify-risk-accepted'):
            with self.subTest(path=path):
                self.assertFalse(rows[path]['included'])
                self.assertTrue(any('runtime' in reason for reason in rows[path]['reasons']))
        result = self.index('prepare')
        self.assertEqual(result['files'], [{'status': 'M', 'path': 'app.txt'}])
        self.git(self.root, 'commit', '-qm', 'feat: 변경')
        self.index('finish', snapshot=result['snapshot'])
        self.assertEqual(self.git(self.root, 'ls-tree', '-r', '--name-only', 'HEAD').stdout.split(), ['app.txt'])

    def test_dev_sharing_block_ignores_nested_worktrees_and_risk_tokens(self):
        block = INDEX.parents[1] / '.claude/skills/gx-work/references/dev-sharing.gitignore'
        self.write(self.root, '.gitignore', '.dev*\n' + block.read_text(encoding='utf-8'))
        self.git(self.root, 'worktree', 'add', '-q', '-b', 'feat/wt1', '.dev/worktrees/wt1')
        self.write(self.root, '.dev/feat-a/verify-risk-accepted', 'tree: 000000000000\n')
        self.write(self.root, '.dev/feat-a/state.md', 'pipeline: gx-tdd\n')
        self.git(self.root, 'add', '-A')
        self.assertEqual(self.staged(), ['.dev/feat-a/state.md', '.gitignore'])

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
