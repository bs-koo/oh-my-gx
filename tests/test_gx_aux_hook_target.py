"""커밋·푸시 보호 훅(G1·G2·G3·G4)의 대상 판정 회귀 — 셸 래퍼·디렉터리 변경·거짓 차단·Python 부재·GIT_DIR 환경·
실제로 실행되는 명령만 판정·커밋 형태별 검증 대상·helper와 같은 검증 판정."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
GUARD = REPO / '.claude/hooks/pre-tool-guard.sh'
TARGET = REPO / 'scripts/gx-git-target.py'
VERIFY = REPO / 'scripts/gx-verify-target.py'
BASH = shutil.which('bash')
if os.name == 'nt' and Path('C:/Program Files/Git/bin/bash.exe').is_file():
    BASH = 'C:/Program Files/Git/bin/bash.exe'
PENDING = 'pipeline: gx-tdd\nstatus: in_progress\nverify-status: pending\n'
# 테스트 원문에 강제 푸시 글자를 그대로 두지 않는다 — 이 파일을 다루는 셸 명령이 설치된 훅에 걸리지 않게 조립한다.
FORCE = '--' + 'force'


@unittest.skipUnless(shutil.which('git') and BASH, 'Git·Bash 필요')
class HookTargetFixture(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='gx 훅 대상 ')
        self.addCleanup(self.temporary.cleanup)
        self.parent = Path(self.temporary.name).resolve()
        self.env = os.environ.copy()
        for name in ('GIT_DIR', 'GIT_WORK_TREE'):
            self.env.pop(name, None)
        self.env['GIT_CONFIG_GLOBAL'] = str(self.parent / 'global.config')
        (self.parent / 'global.config').write_text('', encoding='utf-8')
        # 저장소가 아닌 워크스페이스 아래에 저장소를 둔다 — gx-commit의 `(cd <git-root> && …)` 실행 위치를 재현한다.
        self.workspace = self.parent / '워크스페이스'
        self.workspace.mkdir()
        self.root = self.repository(self.workspace / '작업', 'feat/a')
        self.protected = self.repository(self.workspace / '보호', 'main')

    def git(self, root, *args):
        return subprocess.run(['git', '-c', f'safe.directory={root.as_posix()}', '-c', 'commit.gpgsign=false', *args],
                              cwd=root, capture_output=True, check=True, encoding='utf-8', env=self.env)

    def repository(self, root, branch):
        root.mkdir(parents=True)
        self.git(root, 'init', '-q', '-b', branch)
        hooks = root / '.git/empty-hooks'
        hooks.mkdir()
        self.git(root, 'config', 'core.hooksPath', str(hooks))
        self.git(root, '-c', 'user.name=GX fixture', '-c', 'user.email=gx@example.invalid',
                 'commit', '-q', '--allow-empty', '-m', 'fixture')
        return root

    def open_gate(self, root, slug):
        state = root / '.dev' / slug / 'state.md'
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(PENDING, encoding='utf-8')

    def guard_output(self, command, cwd=None, tool='Bash', mode=None, env=None):
        cwd = cwd or self.root
        payload = {'cwd': str(cwd), 'tool_name': tool, 'tool_input': {'command': command}}
        if mode:
            payload['permission_mode'] = mode
        proc = subprocess.run([BASH, str(GUARD)], input=json.dumps(payload, ensure_ascii=False), cwd=cwd,
                              capture_output=True, encoding='utf-8', env=env or self.env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        # 사유에 따옴표·역슬래시가 섞여도 출력은 JSON이어야 한다(json.loads가 깨지면 실패).
        return json.loads(proc.stdout)['hookSpecificOutput'] if proc.stdout.strip() else {}

    def guard(self, command, cwd=None, **options):
        output = self.guard_output(command, cwd, **options)
        if not output:
            return 'PASS', ''
        return output['permissionDecision'], output.get('permissionDecisionReason', '')

    def decision(self, command, cwd=None, **options):
        return self.guard(command, cwd, **options)[0]

    def targets(self, command, cwd=None, env=None):
        payload = {'cwd': str(cwd or self.root), 'tool_input': {'command': command}}
        proc = subprocess.run([sys.executable, str(TARGET)], input=json.dumps(payload, ensure_ascii=False),
                              capture_output=True, encoding='utf-8', env=env or self.env)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc.stdout.splitlines()

    def assertDecisions(self, commands, expected, cwd=None, **options):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.decision(command, cwd, **options), expected)

    def check(self, root, target):
        """gx-commit·gx-pull-request가 읽는 검증 대상 도우미의 check 결과."""
        proc = subprocess.run([sys.executable, str(VERIFY), '--cwd', str(root), 'check', '--target', target],
                              capture_output=True, encoding='utf-8', env=self.env)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def record_pass(self, root, slug, target, status='in_progress'):
        """도우미가 계산한 지금 대상의 지문으로 검증 통과를 기록한다(gx-verify finish 뒤의 상태)."""
        fingerprint = self.check(root, target)['fingerprint']
        state = root / '.dev' / slug / 'state.md'
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(f'pipeline: gx-tdd\nstatus: {status}\nverify-status: passed\n'
                         f'verify-fingerprint: {fingerprint}\n', encoding='utf-8')


class WrappedCommitTests(HookTargetFixture):
    def test_wrapped_commit_on_protected_cwd_is_denied(self):
        # 셸 래퍼·치환 안의 커밋을 대상 0개로 보고 통과시키면 보호 브랜치 커밋이 그대로 들어간다(H1).
        self.assertDecisions([
            "bash -c 'git commit -m x'",
            'sh -c "git commit -m x"',
            'eval "git commit -m x"',
            'echo $(git commit -m x)',
            'echo `git commit -m x`',
            'python -c "import os; os.system(\'git commit -m x\')"',
        ], 'deny', cwd=self.protected)

    def test_wrapped_commit_uses_inner_target(self):
        protected = self.protected.as_posix()
        self.assertDecisions([
            f"bash -c 'git -C \"{protected}\" commit -m x'",
            f"echo \"$(git -C '{protected}' commit -m x)\"",
            f"bash -lc 'cd \"{protected}\" && git commit -m x'",
        ], 'deny')

    def test_opaque_interpreter_commit_checks_current_repository(self):
        # 해석할 수 없는 인터프리터 안의 커밋은 현재 저장소로 대신 검사한다(검증 게이트 ask로 확인).
        self.open_gate(self.root, 'feat-a')
        self.assertEqual(self.decision('python -c "import os; os.system(\'git commit -m x\')"'), 'ask')
        command = 'python -c "import subprocess; subprocess.run([\'git\',\'commit\',\'-m\',\'x\'])"'
        self.assertEqual(self.targets(command), ['probe worktree - ' + self.root.as_posix()])

    def test_unquoted_heredoc_substitution_is_executed(self):
        # 따옴표 없는 구분자의 heredoc 본문은 명령 치환이 실행된다. 따옴표 구분자의 본문은 데이터다.
        self.assertDecisions(["cat <<EOF > note.md\n$(git commit -m x)\nEOF",
                              f"cat <<EOF\nnote $(git push {FORCE} origin x)\nEOF"], 'deny', cwd=self.protected)
        self.assertDecisions(["cat <<'EOF' > note.md\n$(git commit -m x)\nEOF",
                              f"cat <<'EOF'\nnote $(git push {FORCE} origin x)\nEOF"], 'PASS', cwd=self.protected)

    def test_text_piped_into_a_shell_is_judged_as_commands(self):
        # 데이터 명령(echo·printf·cat)의 출력이 셸로 들어가면 그 글자가 실행된다.
        self.assertDecisions([
            'echo "git commit -m x" | bash',
            "printf 'git commit -m x\\n' | sh",
            "cat <<'EOF' | bash\ngit commit -m x\nEOF",
        ], 'deny', cwd=self.protected)


class DirectoryChangeTests(HookTargetFixture):
    def test_changed_directory_commit_targets_that_repository(self):
        protected = self.protected.as_posix()
        self.assertDecisions([
            f'(cd "{protected}" && git commit -m x)',
            f'{{ cd "{protected}"; git commit -m x; }}',
            f'command cd "{protected}" && git commit -m x',
            f'cd "{protected}" && git commit -m x',
        ], 'deny')

    def test_workspace_root_cd_commit_uses_repository_state(self):
        self.open_gate(self.root, 'feat-a')
        self.assertDecisions(['(cd 작업 && git commit -m x)', 'cd 작업 && git commit -m x'], 'ask', cwd=self.workspace)
        self.assertEqual(self.decision('(cd 보호 && git commit -m x)', cwd=self.workspace), 'deny')

    def test_subshell_directory_change_does_not_leak(self):
        root = self.root.as_posix()
        self.assertEqual(self.decision(f'(cd "{root}" && git commit -m x) && git log -1', cwd=self.protected), 'PASS')
        self.assertEqual(self.decision(f'(cd "{root}" && git log -1) && git commit -m x', cwd=self.protected), 'deny')
        self.assertEqual(self.targets(f'(cd "{root}" && git log -1) && git commit -m x', cwd=self.protected),
                         ['commit index - ' + self.protected.as_posix()])

    def test_dynamic_directory_change_is_denied_with_cd_reason(self):
        for command in ('cd "$TARGET_REPO" && git commit -m x', 'cd "$(pwd)" && git commit -m x'):
            with self.subTest(command=command):
                decision, reason = self.guard(command)
                self.assertEqual(decision, 'deny')
                self.assertIn('cd', reason)
                self.assertNotIn('Python', reason)


class FalseBlockTests(HookTargetFixture):
    COMMITS = [
        "git commit -F - <<'EOF'\nfix: don't break\nEOF",
        "git commit -F - <<'EOF'\n- commit 규칙 정리\nEOF",
        "git commit -m \"$(cat <<'EOF'\nfix: 5\" 모니터 지원\n\nCo-Authored-By: Claude <noreply@anthropic.com>\nEOF\n)\"",
        'rtk proxy git commit -m x',
        'git -P commit -m x',
    ]

    def test_read_commands_mentioning_commit_pass(self):
        # 검증 게이트를 열어 두어 cwd 대신 검사(ask)도 일어나지 않음을 함께 확인한다.
        self.open_gate(self.root, 'feat-a')
        self.assertDecisions([
            'git --no-pager log --oneline | grep commit',
            f'git -C "{self.root.as_posix()}" log -1 && grep -n commit README.md',
            'git -C "$SOME_REPO" log -1 | grep commit',
        ], 'PASS')

    def test_heredoc_and_wrapper_commits_are_judged_on_target(self):
        self.open_gate(self.root, 'feat-a')
        self.assertDecisions(self.COMMITS, 'ask')
        self.assertDecisions(self.COMMITS, 'deny', cwd=self.protected)

    def test_deny_reason_names_the_cause(self):
        cases = (('git -C "$UNKNOWN_TARGET" commit -m x', '동적'),
                 ('git commit -m "unterminated', '따옴표'),
                 ('git --git-dir=.git commit -m x', '--git-dir'))
        for command, cause in cases:
            with self.subTest(command=command):
                decision, reason = self.guard(command)
                self.assertEqual(decision, 'deny')
                self.assertIn(cause, reason)
                self.assertNotIn('Python', reason)

    def test_data_command_text_is_not_a_commit(self):
        # git을 실행하지 않는 명령의 인자·heredoc 본문은 데이터다 — main에서 문서를 검색해도 커밋 차단이 아니다.
        self.open_gate(self.protected, 'main')
        self.assertDecisions([
            'grep -rn "git commit" .',
            'rtk grep -rn "git commit" docs/',
            'gh pr create --title "git commit 규칙 정리" --body-file body.md',
            'echo "next: git commit -m x"',
            "cat <<'EOF' > note.md\ngit commit -m x\nEOF",
            'git log --grep "git commit"',
        ], 'PASS', cwd=self.protected)
        self.assertEqual(self.targets('grep -rn "git commit" .', cwd=self.protected), [])

    def test_script_input_json_is_data_but_stdin_code_is_checked(self):
        # gx-commit은 commit 액션 JSON을 helper 표준 입력으로 준다. .git 경로·commit 값이 한 줄에 있어도 실행이 아니다.
        helper = (REPO / 'scripts/gx-commit-index.py').as_posix()
        snapshot = (self.protected / '.git/gx-index-snapshots/abc').as_posix()
        message = (self.parent / 'commit.txt').as_posix()
        data = f'{{"cwd": "{self.protected.as_posix()}", "snapshot": "{snapshot}", "action": "commit", "messageFile": "{message}"}}'
        self.assertDecisions([
            f"python '{helper}' <<'EOF'\n{data}\nEOF",
            f"echo '{data}' | python3 '{helper}'",
            f'python -m json.tool <<< \'{data}\'',
        ], 'PASS', cwd=self.protected)
        # 스크립트 파일 없이 표준 입력을 코드로 읽는 인터프리터는 계속 검사한다.
        self.assertEqual(self.decision("python - <<'EOF'\nimport os; os.system('git commit -m x')\nEOF",
                                       cwd=self.protected), 'deny')


class ForcePushTests(HookTargetFixture):
    def test_executed_force_push_is_denied(self):
        # 마지막 "push" 뒤만 보던 판정은 뒤에 이어진 명령·묶은 옵션·콜론 없는 +refspec·git.exe를 놓쳤다.
        self.assertDecisions([
            f'git push {FORCE} origin feat/x && echo pushed',
            'git push -f origin x; echo done-push',
            'git push -fu origin x',
            'git push -uf origin x',
            'git push origin +HEAD',
            'git push origin +feat/x:main',
            'git push -f origin x\necho next',
            'echo start\ngit push -f origin x',
            'git.exe push -f origin x',
            'GIT push -f origin x',
            'git push --mirror origin',
            f'git push {FORCE}-with-lease origin x',
            f'git push {FORCE}-with-lease=main:abc123 origin main',
            f'git push {FORCE}-if-includes origin x',
            'git push --mir origin',
            f'rtk git push {FORCE} origin x',
            f'rtk proxy git push {FORCE} origin x',
            'git -C . push -f origin x',
            'git -c push.default=current push -f',
            'git push origin x -f',
            'git push origin -- +x',
            f'timeout 60 git push {FORCE} origin x',
            "bash -c 'git push -f origin x'",
            f'eval "git push {FORCE} origin x"',
            'echo "$(git push -f origin x)"',
            f'echo "git push {FORCE} origin x" | bash',
            "bash <<'EOF'\ngit push -f origin x\nEOF",
            f'python -c "import subprocess; subprocess.run([\'git\',\'push\',\'{FORCE}\'])"',
        ], 'deny')

    def test_force_text_that_is_not_executed_passes(self):
        self.assertDecisions([
            f'grep -rn "git push {FORCE}" docs/',
            f'gh pr create --title "git push {FORCE} 차단 보강" --body-file body.md',
            f"git commit -F - <<'EOF'\nfix: git push {FORCE} 차단\n\n- git push -f도 막는다\nEOF",
            f'echo "next: push {FORCE} 금지"',
            f"cat <<'EOF' > note.md\ngit push {FORCE} origin main\nEOF",
            f'git log --grep "push {FORCE}"',
            f'git push origin feat/x # {FORCE}는 쓰지 않는다',
        ], 'PASS')

    def test_ordinary_push_forms_pass(self):
        # gx-pull-request는 검증한 커밋을 `<SHA>:refs/heads/<브랜치>`로 올린다.
        self.assertDecisions([
            'git push origin 0123456789abcdef0123456789abcdef01234567:refs/heads/feat/x',
            'git push -u origin feat/x',
            'git push --set-upstream origin feat/x',
            'git push -o ci.skip origin feat/x',
            'git push origin feat/x --follow-tags',
            'git push origin :refs/heads/old',
        ], 'PASS')

    def test_scan_reports_force_evidence(self):
        self.assertEqual(self.targets('git push -fu origin x && echo pushed'), ['force-push -fu'])
        self.assertEqual(self.targets(f'grep -rn "git push {FORCE}" docs/'), [])


class SvnCommitTests(HookTargetFixture):
    def test_executed_svn_commit_is_denied(self):
        self.assertDecisions([
            'svn commit -m x',
            'svn ci -m x',
            'svn --non-interactive commit -m x',
            'svn --username me ci -m x',
            'cd sub && svn ci',
            'python -c "import os; os.system(\'svn commit -m x\')"',
        ], 'deny')

    def test_svn_text_that_is_not_executed_passes(self):
        # "svn ci" 부분 문자열(svn cinema, 문서 검색)은 SVN 커밋이 아니다.
        self.assertDecisions([
            'grep -rn "svn ci" docs/',
            'echo "svn commit은 사용자가 직접 실행"',
            'svn log --search commit',
            'svn info --show-item wc-root',
            'git svn dcommit --dry-run',
        ], 'PASS')


class CommitTargetKindTests(HookTargetFixture):
    """인덱스만 담는 커밋은 index, 작업 트리 내용을 더 담는 커밋은 worktree로 검증 상태를 대조한다."""

    INDEX_FORMS = [
        "git commit -F '{message}'",
        "rtk git commit -F '{message}'",
        "git -C '{root}' commit -F '{message}'",
        'git commit -F "{message}"',
        "git commit -F '{message}' --no-verify",
        "git -c 'safe.directory={root}' commit -F '{message}'",
        'git commit -m x 2>&1',
        'git commit -qm x',
        'git commit -ma',
        "git commit -F - <<< 'subject'",
        'git commit --amend --no-edit',
    ]
    WORKTREE_FORMS = [
        'git commit -am x',
        'git commit -a -m x',
        'git commit --all -m x',
        'git commit -m x -- a.txt',
        'git commit -m x a.txt',
        'git commit -i a.txt -m x',
        'git commit --only -m x a.txt',
        'git commit --inc a.txt -m x',
        'git commit --pathspec-from-file=list.txt -m x',
        'git commit -p -m x',
    ]

    def forms(self, forms):
        message = (self.parent / 'message.txt').as_posix()
        return [form.format(message=message, root=self.root.as_posix()) for form in forms]

    def test_scan_reports_commit_kind(self):
        root = self.root.as_posix()
        for command in self.forms(self.INDEX_FORMS):
            with self.subTest(command=command):
                self.assertEqual(self.targets(command), [f'commit index - {root}'])
        for command in self.forms(self.WORKTREE_FORMS):
            with self.subTest(command=command):
                self.assertEqual(self.targets(command), [f'commit worktree - {root}'])

    def test_verified_index_passes_in_every_index_form_and_worktree_forms_recheck(self):
        # 지금은 `git commit -F '<abs>'` 한 형태만 인덱스 커밋으로 알아봐 나머지 형태가 매번 확인 창을 띄웠다.
        (self.root / 'a.txt').write_text('verified\n', encoding='utf-8')
        self.git(self.root, 'add', 'a.txt')
        self.record_pass(self.root, 'feat-a', 'index')
        (self.root / 'a.txt').write_text('verified\nunstaged change\n', encoding='utf-8')
        self.assertDecisions(self.forms(self.INDEX_FORMS), 'PASS')
        self.assertDecisions(self.forms(self.WORKTREE_FORMS), 'ask')


class VerifyStateTests(HookTargetFixture):
    """훅 G3는 gx-verify-target.py check와 같은 판정을 쓴다(gx-commit이 읽는 gate)."""

    def write_state(self, text, encoding='utf-8'):
        state = self.root / '.dev/feat-a/state.md'
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_bytes(text.encode(encoding))

    def test_bom_state_keeps_gate(self):
        self.write_state('\ufeff' + PENDING)
        self.assertEqual(self.check(self.root, 'index')['gate'], 'required')
        self.assertEqual(self.decision('git commit -m x'), 'ask')

    def test_completed_but_unverified_state_asks_like_helper(self):
        self.write_state('pipeline: gx-tdd\nstatus: completed\nverify-status: pending\n')
        self.assertEqual(self.check(self.root, 'index')['gate'], 'required')
        self.assertEqual(self.decision('git commit -m x'), 'ask')

    def test_cancelled_work_does_not_block(self):
        self.write_state('pipeline: gx-tdd\nstatus: cancelled\nverify-status: pending\n')
        self.assertEqual(self.decision('git commit -m x'), 'PASS')

    def test_tracked_ignored_file_matches_helper_fingerprint(self):
        # 추적 중인 무시 파일이 있으면 bash 지문(빈 임시 인덱스 + add -A)과 helper 지문이 갈렸다.
        (self.root / '.gitignore').write_text('generated.txt\n', encoding='utf-8')
        (self.root / 'generated.txt').write_text('tracked but ignored\n', encoding='utf-8')
        self.git(self.root, 'add', '.gitignore')
        self.git(self.root, 'add', '-f', 'generated.txt')
        self.git(self.root, '-c', 'user.name=GX fixture', '-c', 'user.email=gx@example.invalid',
                 'commit', '-q', '-m', 'ignored file')
        self.record_pass(self.root, 'feat-a', 'worktree')
        self.assertEqual(self.check(self.root, 'worktree')['gate'], 'passed')
        self.assertDecisions(['git commit -m x', 'git commit -am x'], 'PASS')

    def test_unreadable_state_asks_with_valid_json_reason(self):
        # helper 오류(UTF-16 상태 파일)는 확인으로 돌리고, 경로의 역슬래시가 섞여도 JSON이 깨지지 않는다.
        self.write_state(PENDING, 'utf-16')
        decision, reason = self.guard('git commit -m x')
        self.assertEqual(decision, 'ask')
        self.assertIn('UTF-16', reason)

    def test_detached_head_stops_only_active_work(self):
        self.git(self.root, 'checkout', '-q', '--detach', 'HEAD')
        self.assertEqual(self.decision('git commit -m x'), 'PASS')
        self.write_state('pipeline: gx-tdd\nstatus: completed\nverify-status: passed\n')
        self.assertEqual(self.decision('git commit -m x'), 'PASS')
        self.write_state(PENDING)
        decision, reason = self.guard('git commit -m x')
        self.assertEqual(decision, 'deny')
        self.assertIn('detached', reason)

    def test_quote_in_branch_name_keeps_json_valid(self):
        branch = 'feat/q"x'
        try:
            (self.root / '.dev/feat-q"x').mkdir(parents=True)
        except OSError:
            self.skipTest('이 파일 시스템은 큰따옴표가 든 이름을 만들 수 없다')
        self.git(self.root, 'symbolic-ref', 'HEAD', 'refs/heads/' + branch)
        (self.root / '.dev/feat-q"x/ralph.lock').write_text('pid', encoding='utf-8')
        decision, reason = self.guard('git commit -m x')
        self.assertEqual(decision, 'deny')
        self.assertIn('feat-q"x', reason)


class NoPythonFallbackTests(HookTargetFixture):
    def setUp(self):
        super().setUp()
        # python3·python이 모두 실행에 실패하는 PATH — Python 3.10+가 없는 환경을 재현한다.
        shims = self.parent / 'shims'
        shims.mkdir()
        for name in ('python3', 'python'):
            (shims / name).write_text('#!/bin/sh\nexit 1\n', encoding='utf-8', newline='\n')
            (shims / name).chmod(0o755)
        self.env['PATH'] = str(shims) + os.pathsep + self.env['PATH']

    def test_feature_commit_passes_without_python(self):
        self.assertEqual(self.decision('git commit -m feature-work'), 'PASS')

    def test_verify_gate_still_asks_without_python(self):
        self.open_gate(self.root, 'feat-a')
        self.assertEqual(self.decision('git commit -m feature-work'), 'ask')

    def test_bom_state_keeps_gate_without_python(self):
        state = self.root / '.dev/feat-a/state.md'
        state.parent.mkdir(parents=True)
        state.write_bytes(('\ufeff' + PENDING).encode('utf-8'))
        self.assertEqual(self.decision('git commit -m feature-work'), 'ask')

    def test_protected_cwd_and_plain_c_path_are_denied_without_python(self):
        decision, reason = self.guard('git commit -m x', cwd=self.protected)
        self.assertEqual(decision, 'deny')
        self.assertIn('main', reason)
        # sed 폴백은 따옴표·공백 없는 `git -C <경로>`만 읽는다(이전 훅과 같은 범위).
        plain = Path(tempfile.mkdtemp(prefix='gxplain')).resolve()
        self.addCleanup(shutil.rmtree, plain, True)
        target = self.repository(plain / 'main', 'main')
        decision, reason = self.guard(f'git -C {target.as_posix()} commit -m x')
        self.assertEqual(decision, 'deny')
        self.assertIn('main', reason)

    def test_non_repository_cwd_passes_without_python(self):
        self.assertEqual(self.decision('cd 작업 && git commit -m x', cwd=self.workspace), 'PASS')

    def test_force_push_and_svn_keep_conservative_text_judgment_without_python(self):
        # 명령을 해석할 Python이 없으면 이전 bash 판정을 그대로 쓴다 — 문서 검색 글자도 보수적으로 막는다.
        self.assertDecisions([f'git push {FORCE} origin x', 'git push -f',
                              f'grep -rn "git push {FORCE}" docs/', 'svn commit -m x'], 'deny')
        self.assertEqual(self.decision('git push origin feat/x'), 'PASS')

    def test_unresolved_targets_and_force_tokens_are_denied_without_python(self):
        # 결함 8: 강제 푸시 뒤에 이은 명령·묶은 옵션·+refspec, 따옴표 친 -C·cd 대상과 변수 위치가 통과했다.
        protected = self.protected.as_posix()
        self.assertDecisions([f'git push {FORCE} origin x && echo pushed', 'git push -fu origin x',
                              'git push origin +x', 'git push --m origin', f'git -C "{protected}" commit -m x',
                              f'cd "{protected}" && git commit -m x', 'cd "$R" && git commit -m x'], 'deny')
        # 결함 5·9: 대문자 GIT, 변수·치환으로 쓴 실행 파일도 현재 위치의 커밋으로 검사한다.
        self.assertDecisions(['GIT commit -m x', '$(echo git) commit -m x', 'eval "$(echo git commit -m x)"',
                              'G=git; $G commit -m x', 'rtk err svn ci -m x'], 'deny', cwd=self.protected)


class PowerShellToolTests(HookTargetFixture):
    """결함 1: PowerShell 도구는 훅을 거치지 않았다. bash 렉서 대신 글자 기반 보수 판정을 쓴다."""

    def test_manifest_matches_bash_and_powershell(self):
        manifest = json.loads((REPO / '.claude-plugin/plugin.json').read_text(encoding='utf-8'))
        matchers = [entry['matcher'] for entry in manifest['hooks']['PreToolUse']]
        self.assertIn('Bash|PowerShell', matchers)

    def test_commit_is_judged_on_payload_repository(self):
        self.assertEqual(self.decision('git commit -m "x"', cwd=self.protected, tool='PowerShell'), 'deny')
        self.assertEqual(self.decision('git commit -m "x"', tool='PowerShell'), 'PASS')
        self.open_gate(self.root, 'feat-a')
        self.assertEqual(self.decision('git add -A; git commit -m "x"', tool='PowerShell'), 'ask')
        self.assertEqual(self.decision('git commit -m "x"', tool='PowerShell', mode='bypassPermissions'), 'allow')

    def test_force_push_and_svn_commit_are_denied_but_ordinary_force_parameters_pass(self):
        self.assertDecisions([f'git push {FORCE} origin x', 'git push origin +feat/x', 'git push --m origin',
                              'svn ci -m "x"'], 'deny', tool='PowerShell')
        self.assertDecisions(['git push origin feat/x; Remove-Item -Force tmp', 'Get-ChildItem -Force'],
                             'PASS', tool='PowerShell')

    def test_location_or_branch_change_with_commit_is_denied(self):
        protected = self.protected.as_posix()
        self.assertDecisions([f"Set-Location '{protected}'; git commit -m x", 'cd ..; git commit -m x',
                              f'git -C {protected} commit -m x', 'git checkout main; git commit -m x'],
                             'deny', tool='PowerShell')


class SameCommandChangeTests(HookTargetFixture):
    """결함 2·3: 같은 명령 안에서 commit 앞의 add·rm·브랜치 전환을 반영한다."""

    def test_index_changing_commands_before_commit_set_the_target(self):
        root = self.root.as_posix()
        self.assertEqual(self.targets('git add -A && git commit -m x'), [f'commit worktree - {root}'])
        self.assertEqual(self.targets('git add a.txt && git commit -m x'), [f'commit both - {root}'])
        self.assertEqual(self.targets('git rm -q a.txt && git commit -m x'), [f'commit unknown - {root}'])

    def test_add_then_commit_rechecks_what_is_actually_committed(self):
        # 회귀: add 전 인덱스로 판정해 검증하지 않은 수정이 같은 명령의 add로 들어가도 통과했다.
        (self.root / 'a.txt').write_text('verified\n', encoding='utf-8')
        self.git(self.root, 'add', 'a.txt')
        self.record_pass(self.root, 'feat-a', 'index')
        (self.root / 'a.txt').write_text('verified\nunverified\n', encoding='utf-8')
        self.assertEqual(self.decision('git commit -m x'), 'PASS')
        self.assertDecisions(['git add -A && git commit -m x', 'git add . ; git commit -m x',
                              'git add a.txt && git commit -m x', 'git rm -q --cached a.txt && git commit -m x'], 'ask')

    def test_worktree_verification_covers_add_all_then_commit(self):
        (self.root / 'a.txt').write_text('verified\n', encoding='utf-8')
        self.record_pass(self.root, 'feat-a', 'worktree')
        self.assertEqual(self.decision('git add -A && git commit -m x'), 'PASS')

    def test_switch_to_protected_or_unknown_branch_before_commit_is_denied(self):
        self.git(self.root, 'branch', 'main')
        self.assertEqual(self.targets('git checkout main && git commit -m x')[0].split()[2], ':main')
        self.assertDecisions(['git checkout main && git commit -m x', 'git switch main; git commit -m x',
                              'git branch -M main && git commit -m x'], 'deny')
        self.assertEqual(self.decision('git switch -c feat/next && git commit -m x', cwd=self.protected), 'PASS')
        self.assertEqual(self.decision('git switch -c feat/next; git commit -m x', cwd=self.protected), 'deny')


class CommandFormRegressionTests(HookTargetFixture):
    """결함 4·5·6·9: 래퍼 뒤 svn, 해석 실패 폴백, 쪼갠 글자, 별칭·치환·위치 변경 우회."""

    def test_tag_named_like_protected_branch_does_not_hide_it(self):
        # symbolic-ref --short는 같은 이름의 태그가 있으면 heads/main을 돌려줘 보호 브랜치 비교를 빠져나갔다.
        self.git(self.protected, 'tag', 'main')
        self.assertEqual(self.decision('git commit -m x', cwd=self.protected), 'deny')

    def test_tag_named_like_work_branch_does_not_hide_its_verify_gate(self):
        # 검증 도우미가 브랜치 짧은 이름(rev-parse --abbrev-ref)으로 작업 기록을 찾던 때는 같은 이름의 태그가 있으면
        # heads/feat/a가 되어 기록을 찾지 못하고(untracked) 커밋이 그대로 통과했다. 통과 기록은 그대로 인정해야 한다.
        self.git(self.root, 'tag', 'feat/a')
        self.open_gate(self.root, 'feat-a')
        self.assertEqual(self.decision('git commit -m x'), 'ask')
        self.record_pass(self.root, 'feat-a', 'index')
        self.assertEqual(self.decision('git commit -m x'), 'PASS')

    def test_svn_after_common_wrappers_is_a_commit(self):
        for command in ('env svn commit -m x', 'timeout 60 svn ci -m x', 'nice -n 5 svn ci -m x',
                        'xargs svn ci -m x < /dev/null', 'rtk err svn ci -m x', 'rtk summary svn commit -m x'):
            with self.subTest(command=command):
                self.assertEqual(self.targets(command), ['svn-commit'])
        self.assertEqual(self.decision('env svn commit -m x'), 'deny')

    def test_split_words_reach_the_judgment(self):
        self.assertDecisions(["git c'o'mmit -m x", 'git com""mit -m x', 'git co\\mmit -m x', 'git com\\\nmit -m x',
                              'GIT commit -m x'], 'deny', cwd=self.protected)
        self.assertDecisions(['git pu\\sh -f origin x', 's\\vn ci -m x'], 'deny')

    def test_unparsed_command_with_commit_or_force_is_denied(self):
        env = dict(self.env, R=self.protected.as_posix())
        self.assertEqual(self.decision('cd "$R" && "git" commit -m x', env=env), 'deny')
        self.assertDecisions([f"git push {FORCE} origin x && echo pushed $'it\\'s'",
                              f'git push {FORCE} origin x && echo pushed\necho "unclosed'], 'deny')

    def test_alias_substitution_and_location_bypasses_are_denied(self):
        protected = self.protected.as_posix()
        self.assertDecisions(['git -c alias.p=push p -f origin x', f"git -c 'alias.fp=push {FORCE}' fp origin x",
                              f'env -C {protected} git commit -m x',
                              f"powershell -Command \"Set-Location '{protected}'; git commit -m x\"",
                              f'cmd //c "cd /d {protected} && git commit -m x"'], 'deny')
        self.assertDecisions(['git -c alias.ci=commit ci -m x', 'eval "$(echo git commit -m x)"',
                              '$(echo git) commit -m x', 'echo commit -m x | xargs git',
                              'rtk err echo commit -m x | xargs git'], 'deny', cwd=self.protected)
        self.assertEqual(self.decision('git -c alias.ci=commit ci -m x'), 'PASS')


class FalseBlockRegressionTests(HookTargetFixture):
    """결함 10: 커밋 메시지의 $'…', ~ 경로, 저장소 맨 위 치환, 출력만 하는 스크립트 문자열을 막았다."""

    def test_legitimate_commands_pass(self):
        self.assertDecisions(["git commit -m $'feat: x\\n\\n- don\\'t break'",
                              'cd "$(git rev-parse --show-toplevel)" && git commit -m x'], 'PASS')
        home = dict(self.env, HOME=str(self.parent))
        self.assertDecisions(['cd ~/워크스페이스/작업 && git commit -m x', 'git -C ~/워크스페이스/작업 commit -m x'],
                             'PASS', cwd=self.protected, env=home)
        self.assertDecisions(["python -c \"print('git commit')\"", f"node -e \"console.log('never git push {FORCE}')\"",
                              f'python tools/check.py --pattern "git push {FORCE}"'], 'PASS', cwd=self.protected)


class GitDirEnvironmentTests(HookTargetFixture):
    def test_exported_git_dir_is_not_overwritten_by_hook_loop(self):
        # 훅 루프 변수가 GIT_DIR이면 export된 값을 덮어써 git 호출이 대상 저장소를 잃는다(L9).
        self.env['GIT_DIR'] = (self.root / '.git').as_posix()
        self.assertEqual(self.decision('git commit -m x'), 'PASS')


if __name__ == '__main__':
    unittest.main()
