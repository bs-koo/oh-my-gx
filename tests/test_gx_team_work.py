import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('gx_team_work', ROOT / 'scripts/gx-team-work.py')
TEAM = importlib.util.module_from_spec(SPEC)
PLAN = """# 계획

| ID | 작업 | 도메인 | 요구사항 | 의존 | 작업 위치 | 상태 |
| --- | --- | --- | --- | --- | --- | --- |
| W07 | 현재 작업 | 결제 | FR-1 | - | - | 대기 |
| W08 | 다음 작업 | 결제 | FR-2 | W07 | - | 대기 |
"""


class TeamWorkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        SPEC.loader.exec_module(TEAM)

    def test_remote_unavailable_is_never_reported_as_available(self):
        with patch.object(TEAM, 'git', return_value=(128, '')):
            self.assertEqual(TEAM.remote_claim(Path.cwd(), 'chore/gx-w07'), {'status': 'unknown'})

    def test_remote_absence_is_distinct_from_an_existing_claim(self):
        oid = 'a' * 40
        with patch.object(TEAM, 'git', return_value=(2, '')):
            self.assertEqual(TEAM.remote_claim(Path.cwd(), 'chore/gx-w07'), {'status': 'absent'})
        with patch.object(TEAM, 'git', return_value=(0, f'{oid}\trefs/heads/chore/gx-w07\n')):
            self.assertEqual(TEAM.remote_claim(Path.cwd(), 'chore/gx-w07'), {'status': 'present', 'oid': oid})

    def test_plan_preflight_blocks_when_another_row_is_modified(self):
        with patch.object(TEAM, 'git', return_value=(0, ' M .dev/plan.md\0')):
            self.assertTrue(TEAM.plan_is_dirty(Path.cwd()))

    def test_claim_confirmation_checks_only_the_requested_remote_ref(self):
        oid = 'a' * 40
        with patch.object(TEAM, 'git', return_value=(0, f'{oid}\trefs/heads/chore/gx-w70\n')):
            self.assertEqual(TEAM.remote_claim(Path.cwd(), 'chore/gx-w07'), {'status': 'unknown'})

    def test_plan_check_rejects_changes_to_another_row_or_scope(self):
        claim = PLAN.replace('FR-1 | - | - | 대기', 'FR-1 | - | chore/gx-w07 | 진행')
        self.assertTrue(TEAM.selected_row_only(PLAN, claim, 'W07'))
        self.assertFalse(TEAM.selected_row_only(PLAN, claim.replace('다음 작업', '팀원 수정'), 'W07'))
        self.assertFalse(TEAM.selected_row_only(PLAN, claim.replace('현재 작업', '다른 범위'), 'W07'))
        self.assertFalse(TEAM.selected_row_only(PLAN, PLAN, 'W07'))

    def test_assigned_or_cancelled_work_does_not_restart(self):
        row, _ = TEAM.plan_rows(PLAN, 'W07')
        self.assertEqual(TEAM.next_action(row, [], None, 'unconfirmed', 'unknown', False), 'remote-unconfirmed')
        self.assertEqual(TEAM.next_action(row, [], None, 'unconfirmed', 'not-requested', False), 'start-local')
        self.assertEqual(TEAM.next_action(row, [], None, 'unconfirmed', 'unknown', True), 'plan-dirty')
        self.assertEqual(TEAM.next_action(row, [], None, 'other-or-unconfirmed', 'present', False), 'assignment-unconfirmed')
        self.assertEqual(TEAM.next_action(row, [], 'cancelled', 'same-run', 'present', False), 'cancelled')

    def test_predecessor_and_existing_completion_are_respected(self):
        next_row, pending = TEAM.plan_rows(PLAN, 'W08')
        self.assertEqual(TEAM.next_action(next_row, pending, None, 'unconfirmed', 'absent', False), 'blocked')
        finished = PLAN.replace('FR-1 | - | - | 대기', 'FR-1 | - | chore/gx-w07 | 완료')
        row, _ = TEAM.plan_rows(finished, 'W07')
        self.assertEqual(TEAM.next_action(row, [], None, 'unconfirmed', 'absent', False), 'assignment-unconfirmed')
        self.assertEqual(TEAM.next_action(row, [], 'completed', 'same-run', 'present', False), 'resume-shared')
        self.assertEqual(TEAM.next_action(row, [], 'in_progress', 'unconfirmed', 'unknown', True), 'resume-local')

    def test_ownership_checks_claim_marker_and_both_branches(self):
        branch, run_id = 'chore/gx-w07', 'run-w07-first'
        claim, tip = 'a' * 40, 'b' * 40
        remote = {'status': 'present', 'oid': tip}
        marker = f'docs: claim\n\nGX-Work-Run: W07 {run_id}\n'
        with patch.object(TEAM, 'git', side_effect=[(0, marker), (0, ''), (0, '')]):
            self.assertEqual(TEAM.ownership(Path.cwd(), branch, branch, remote, 'W07', run_id, claim), 'same-run')
        with patch.object(TEAM, 'git', side_effect=[(0, marker), (0, ''), (128, '')]):
            self.assertEqual(TEAM.ownership(Path.cwd(), branch, branch, remote, 'W07', run_id, claim), 'other-or-unconfirmed')
        with patch.object(TEAM, 'git', return_value=(0, 'an unrelated commit')):
            self.assertEqual(TEAM.ownership(Path.cwd(), branch, branch, remote, 'W07', run_id, claim), 'other-or-unconfirmed')

    def test_shared_start_checks_actual_remote_base_before_claiming(self):
        def git(cwd, *args):
            return subprocess.run(['git', '-c', 'user.name=GX', '-c', 'user.email=gx@example.invalid',
                                   *args], cwd=cwd, capture_output=True, check=True)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            origin, teammate, stale = [root / name for name in ('origin', 'a', 'b')]
            git(root, 'init', '--bare', '-b', 'main', str(origin))
            git(root, 'clone', str(origin), str(teammate))
            plan = teammate / '.dev' / 'plan.md'
            plan.parent.mkdir()
            plan.write_text(PLAN, encoding='utf-8')
            git(teammate, 'add', '.dev/plan.md')
            git(teammate, 'commit', '-m', 'plan')
            git(teammate, 'push', 'origin', 'main')
            git(root, 'clone', str(origin), str(stale))
            branch = 'chore/gx-w07'
            self.assertEqual(TEAM.inspect(stale, 'W07', branch)['action'], 'start')
            git(stale, 'switch', '-c', branch)
            other_plan = stale / '.dev' / 'plan.md'
            other_plan.write_text(PLAN.replace('FR-1 | - | - | 대기', f'FR-1 | - | {branch} | 진행'), encoding='utf-8')
            self.assertTrue(TEAM.inspect(stale, 'W07', branch, check_change=True, base='main')['claim-ready'])
            plan.write_text(PLAN.replace('FR-1 | - | - | 대기', 'FR-1 | - | done | 완료'), encoding='utf-8')
            git(teammate, 'commit', '-am', 'done')
            git(teammate, 'push', 'origin', 'main')
            stale_claim = TEAM.inspect(stale, 'W07', branch, check_change=True, base='main')
            self.assertEqual(stale_claim['action'], 'base-sync-required')
            self.assertFalse(stale_claim['claim-ready'])
            self.assertEqual(TEAM.inspect(teammate, 'W07', branch)['base']['status'], 'assigned-or-completed')
            self.assertEqual(TEAM.inspect(teammate, 'W07', branch, base='missing')['base']['status'], 'unknown')


if __name__ == '__main__':
    unittest.main()
