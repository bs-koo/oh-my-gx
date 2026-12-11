"""총괄 스킬의 route가 다른 진행 중 작업에 새 목표를 합치거나 미응답 질문을 잃지 않는다."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from codex_test_support import load
from test_gx_work import configure


work = load("gx_work_orchestration", "scripts/gx-work.py")


class OrchestrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gx-work-flow-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        configure(self.root)

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_new_goal_is_not_silently_merged_into_a_different_active_work(self):
        subprocess.run(["git", "init", "-b", "feature/export", str(self.root)], check=True, capture_output=True)
        state = self.root / ".dev/feature-export/state.md"
        state.parent.mkdir(parents=True)
        state.write_text("pipeline: gx-tdd\nstatus: in_progress\nrun-id: old-run\ngoal: 기존 사용량 조회\nstop-at: verify\n", encoding="utf-8")
        before = self.snapshot()
        result = work.route(self.root, "implement", goal="새 정산 보고서")
        self.assertEqual(result["action"], "scope-review-required")
        self.assertEqual(result["requested-goal"], "새 정산 보고서")
        self.assertEqual(result["goal"], "기존 사용량 조회")
        # 같은 기능의 후속 요청은 묻지 않고 이어가고, 다른 기능은 합치지 않고 새 브랜치·워크트리로 시작하게 알린다.
        for needle in ("같은 기능의 후속 요청이면 이 브랜치에서 묻지 않고 이어갑니다", "다른 기능이면",
                       "새 브랜치", "git worktree add <경로> -b <새 브랜치> <베이스>", "/oh-my-gx:gx-work <새 목표>"):
            self.assertIn(needle, result["reason"])
        self.assertNotIn("구버전", result["reason"])
        self.assertNotIn("read-only", result)
        self.assertEqual(self.snapshot(), before)

    def test_svn_pending_without_active_pointer_or_state_is_not_lost(self):
        configure(self.root, vcs="svn")
        pending = self.root / ".dev/export/pending-question.json"
        pending.parent.mkdir(parents=True)
        pending.write_text('{"phase":"plan","question_set_id":"q-plan"}', encoding="utf-8")
        before = self.snapshot()
        self.assertEqual(work.route(self.root, "resume")["action"], "awaiting-decision")
        another = self.root / ".dev/another/pending-question.json"
        another.parent.mkdir(parents=True)
        another.write_bytes(pending.read_bytes())
        result = work.route(self.root, "resume")
        self.assertEqual(result["action"], "resume-selection-required")
        self.assertEqual(len(result["candidate-pending-files"]), 2)
        self.assertEqual(len(self.snapshot()), len(before) + 1)

    def test_pending_question_without_pipeline_state_is_resumed_readonly(self):
        subprocess.run(["git", "init", "-b", "feature/export", str(self.root)], check=True, capture_output=True)
        pending = self.root / ".dev/feature-export/pending-question.json"
        pending.parent.mkdir(parents=True)
        pending.write_text(json.dumps({"question_set_id": "q-plan", "phase": "plan",
                                      "questions": [{"id": "plan_approval", "question": "이 계획으로 진행할까요?"}]}),
                           encoding="utf-8")
        before = self.snapshot()
        for intent in ("implement", "resume"):
            result = work.route(self.root, intent)
            self.assertEqual(result["action"], "awaiting-decision")
        self.assertEqual(work.route(self.root, "implement", goal="새 요청")["requested-goal"], "새 요청")
        self.assertEqual(self.snapshot(), before)


if __name__ == "__main__":
    unittest.main()
