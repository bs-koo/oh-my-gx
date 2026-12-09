"""실제 pending 파일 회귀. 앱·모델 행동 smoke는 아니다."""

from pathlib import Path
import tempfile
import unittest

from codex_test_support import load


gate = load("gx_requirements_dialogue_gate", "scripts/codex-question.py")


def read(path):
    return path.read_text(encoding="utf-8-sig")


def question(identifier, body):
    return {"id": identifier, "header": "정책 확인", "question": body,
            "options": [{"label": "적용", "description": "확인한 정책을 적용합니다."},
                        {"label": "제외", "description": "이번 변경 범위에서 제외합니다."}]}


class RequirementsDialoguePendingTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="gx 요구사항 문답 ")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.directory = self.root / ".dev/dialogue"
        self.directory.mkdir(parents=True)
        self.state = self.directory / "state.md"
        self.state.write_text("pipeline: gx-tdd\nmode: core\nphase: requirements\n"
                              "status: in_progress\ncore-plan-status: approved\n",
                              encoding="utf-8")
        self.original_state = self.state.read_bytes()

    def run_gate(self, command, value=None):
        return gate.run(command, self.root, ".dev/dialogue", value)

    def register(self, identifier, body):
        return self.run_gate("register", {"phase": "requirements", "questions": [
            question(identifier, body)]})[0]

    def response(self, pending, value="적용"):
        return {"question_set_id": pending["question_set_id"], "answers": {
            item["id"]: {"answers": [value]} for item in pending["questions"]}}

    def test_three_followup_rounds_keep_fresh_pending_tokens_in_original_phase(self):
        tokens = []
        for mode in ("core", "all"):
            with self.subTest(mode=mode):
                # 같은 질문 helper를 사용하며 모드별 질문 상태기계를 만들지 않는다.
                self.state.write_text(f"pipeline: gx-tdd\nmode: {mode}\nphase: requirements\n"
                                      "status: in_progress\n", encoding="utf-8")
                baseline = self.state.read_bytes()
                for identifier, body in (("duplicate_policy", "중복 신청을 막을까요?"),
                                         ("cancelled_policy", "취소 완료 후 재신청을 허용할까요?"),
                                         ("cancel_pending_policy", "취소 처리 중에도 신청을 막을까요?")):
                    pending = self.register(identifier, body)
                    tokens.append(pending["question_set_id"])
                    status, code = self.run_gate("status")
                    self.assertEqual(code, 2)
                    self.assertEqual(status["phase"], "requirements")
                    answered, code = self.run_gate("answer", self.response(pending))
                    self.assertEqual((code, answered["phase"]), (0, "requirements"))
                    self.assertEqual(self.run_gate("status"), ({"status": "clear"}, 0))
                    self.assertEqual(self.state.read_bytes(), baseline)
        self.assertEqual(len(tokens), len(set(tokens)))
        self.assertEqual(read(self.directory / "decisions.md").count("**Q.**"), 6)

    def test_stale_answer_for_same_policy_id_does_not_resolve_new_followup(self):
        first = self.register("cancel_policy", "취소 후 재신청을 허용할까요?")
        old_answer = self.response(first)
        self.run_gate("answer", old_answer)
        second = self.register("cancel_policy", "취소 처리 중에도 재신청을 허용할까요?")
        self.assertNotEqual(first["question_set_id"], second["question_set_id"])
        before = (self.directory / gate.PENDING).read_bytes()
        with self.assertRaises(ValueError):
            self.run_gate("answer", old_answer)
        self.assertEqual((self.directory / gate.PENDING).read_bytes(), before)
        self.assertEqual(self.run_gate("status")[1], 2)
        self.assertEqual(self.state.read_bytes(), self.original_state)

    def test_standalone_design_and_implement_keep_resume_phase_and_cursor_for_followups(self):
        for mode in ("core", "all"):
            for entry_phase, step in (("design", "설계 질문"), ("implement", "1.2 구현 계획")):
                with self.subTest(mode=mode, phase=entry_phase):
                    self.state.write_text(
                        f"pipeline: gx-tdd\nmode: {mode}\nphase: {entry_phase}\n"
                        f"requested-phase: {entry_phase}\ncurrent-step: {step}\n"
                        f"execution-phases: [{entry_phase}]\nstop-at: verify\nstatus: in_progress\n",
                        encoding="utf-8")
                    baseline = self.state.read_bytes()
                    previous_token = None
                    for identifier, body in (("expiry_scope", "기존 링크에도 만료를 적용할까요?"),
                                             ("expiry_pending_scope", "진행 중인 다운로드에도 적용할까요?")):
                        pending, code = self.run_gate("register", {
                            "phase": entry_phase, "questions": [question(identifier, body)]})
                        self.assertEqual((code, pending["phase"]), (0, entry_phase))
                        self.assertNotEqual(pending["question_set_id"], previous_token)
                        status, code = self.run_gate("status")
                        self.assertEqual((code, status["phase"]), (2, entry_phase))
                        self.assertEqual(self.state.read_bytes(), baseline)
                        result, code = self.run_gate("answer", self.response(pending))
                        resume_phase = result["phase"]
                        self.assertEqual((code, resume_phase), (0, entry_phase))
                        self.assertEqual(self.run_gate("status"), ({"status": "clear"}, 0))
                        self.assertEqual(self.state.read_bytes(), baseline)
                        previous_token = pending["question_set_id"]

    def test_ack_and_partial_followup_answers_preserve_prior_decision_and_pending(self):
        first = self.register("duplicate_policy", "중복 신청을 막을까요?")
        self.run_gate("answer", self.response(first))
        pending = self.run_gate("register", {"phase": "requirements", "questions": [
            question("cancel_policy", "취소 완료 후 허용할까요?"),
            question("pending_policy", "취소 처리 중에도 허용할까요?")]})[0]
        before = (self.directory / gate.PENDING).read_bytes()
        decisions = (self.directory / "decisions.md").read_bytes()
        invalid = [{"request_id": "ack"},
                   {"question_set_id": pending["question_set_id"], "answers": {
                       "cancel_policy": {"answers": ["적용"]},
                       "pending_policy": {"answers": []}}}]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.run_gate("answer", value)
            self.assertEqual((self.directory / gate.PENDING).read_bytes(), before)
            self.assertEqual((self.directory / "decisions.md").read_bytes(), decisions)
            self.assertEqual(self.run_gate("status")[1], 2)
        result, code = self.run_gate("answer", {"question_set_id": pending["question_set_id"],
                                               "answers": {"cancel_policy": {"answers": ["적용"]}}})
        self.assertEqual((result["status"], code), ("pending", 2))
        resumed = self.run_gate("status")[0]
        self.assertEqual(resumed["partial_answers"], {"cancel_policy": {"answers": ["적용"]}})
        self.assertEqual([q["id"] for q in resumed["questions"]], ["pending_policy"])
        self.assertEqual((self.directory / "decisions.md").read_bytes(), decisions)
        self.assertEqual(self.state.read_bytes(), self.original_state)

    def test_approval_cannot_replace_an_unanswered_followup(self):
        self.register("cancel_pending_policy", "취소 처리 중에도 신청을 막을까요?")
        before = (self.directory / gate.PENDING).read_bytes()
        with self.assertRaises(ValueError):
            self.run_gate("register", {"phase": "implement", "questions": [
                question("core_plan_approval", "AC와 구현 계획을 승인할까요?")]})
        self.assertEqual((self.directory / gate.PENDING).read_bytes(), before)
        self.assertEqual(self.run_gate("status")[0]["phase"], "requirements")
        self.assertEqual(self.state.read_bytes(), self.original_state)

    def test_new_approval_pending_is_independent_of_completed_dialogue(self):
        pending = self.register("duplicate_policy", "중복 신청을 막을까요?")
        self.run_gate("answer", self.response(pending))
        approval, code = self.run_gate("register", {"phase": "requirements", "questions": [
            question("core_plan_approval", "확정된 AC와 구현 계획을 승인할까요?")]})
        self.assertEqual(code, 0)
        self.assertNotEqual(approval["question_set_id"], pending["question_set_id"])
        self.assertEqual(self.run_gate("status")[1], 2)
        self.assertEqual(read(self.directory / "decisions.md").count("**Q.**"), 1)
        self.assertEqual(self.state.read_bytes(), self.original_state)

    def test_read_only_status_does_not_create_dialogue_files_or_pipeline_state(self):
        with tempfile.TemporaryDirectory(prefix="gx 조회만 ") as empty:
            root = Path(empty)
            self.assertEqual(gate.run("status", root, ".dev/dialogue"), ({"status": "clear"}, 0))
            self.assertEqual(list(root.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
