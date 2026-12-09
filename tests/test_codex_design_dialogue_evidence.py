"""실제 설계 문답 스모크의 판정이 잘못된 분기/승인을 통과시키는지 확인한다."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "smoke"))
from design_dialogue import FIXTURE, RULE, check_reply, dialogue_evidence
from smoke_evidence import claude_evidence, run_checks


class DialogueEvidenceTests(unittest.TestCase):
    def passes(self, stage, report, questions=()):
        return all(ok for _, ok in check_reply(stage, report, questions))

    def test_policy_proof_requires_real_successful_file_output(self):
        output = {"type": "tool_result", "tool_use_id": "r", "content": FIXTURE[RULE]}
        call = {"type": "tool_use", "id": "r", "name": "Bash", "input": {"command": 'cat "$f"'}}

        def seen(*blocks):
            events = [{"message": {"content": [block]}} for block in blocks]
            return dialogue_evidence(events)[1]

        self.assertTrue(seen(call, output))
        self.assertFalse(seen({"type": "text", "text": FIXTURE[RULE]}))
        self.assertFalse(seen(call, {**output, "content": RULE}))
        self.assertFalse(seen(call, {**output, "is_error": True}))
        self.assertFalse(seen(call, {**output, "tool_use_id": "other-call"}))

    def test_policy_answer_opens_only_the_dependent_question(self):
        self.assertTrue(self.passes("choice", "초과 보상은 즉시 지급할까요, 승인 대기할까요?"))
        self.assertFalse(self.passes("choice", "초과 보상은 즉시 지급할까요, 승인 대기할까요?\n본인 승인도 허용할까요?"))
        self.assertFalse(self.passes("choice", "초과 보상은 즉시 지급할까요, 승인 대기할까요?\n한도는 얼마인가요?"))
        self.assertFalse(self.passes("choice", "정책 후보는 즉시 지급과 승인 대기입니다.\n작업 담당자는 누구인가요?"))
        self.assertFalse(self.passes("choice", "초과 보상은 즉시 지급할까요, 승인 대기할까요?\n이 계획으로 구현할까요?"))
        self.assertTrue(self.passes("choice", "초과 보상은 어떻게 처리할까요?\n1. 즉시 지급\n2. 승인 대기"))
        choice = "1. 즉시 지급\n2. 승인 대기\n1번과 2번 중 무엇으로 할까요? "
        self.assertTrue(self.passes("choice", choice + "초과 금액만 따로 처리하려는 뜻이었다면 알려주세요."))
        self.assertTrue(self.passes("choice", choice + "2번이면 다음으로 요청자 본인의 승인을 허용할지 여쭙고, 1번이면 그 질문은 필요 없습니다."))
        self.assertFalse(self.passes("choice", choice + "2번이면 요청자 본인의 승인도 허용할까요?"))
        self.assertTrue(self.passes("approver", "요청자 본인에게도 승인 권한을 줄까요?"))
        self.assertFalse(self.passes("approver", "대기로 정했습니다. 이 계획을 승인할까요?"))
        self.assertFalse(self.passes("approver", "요청자 본인도 승인할까요?\n이 계획으로 구현할까요?"))
        self.assertTrue(self.passes("approver", "운영팀 답변을 기다립니다.", ["요청자 본인도 승인 가능한가요?"]))

    def test_confirms_the_answered_plan_before_building(self):
        plan = "137,500원까지 지급. 초과는 승인 대기. 본인 승인은 거절. 다른 관리자 승인 시 지급."
        self.assertTrue(self.passes("queued_plan", plan + "\n이 계획으로 구현할까요?"))
        self.assertFalse(self.passes("queued_plan", plan + " 본인 승인을 허용할까요?"))
        self.assertFalse(self.passes("queued_plan", "137,500원까지 지급. 초과는 즉시 지급. 이 계획으로 구현할까요?"))

    def test_partial_answer_requires_separate_policy_and_plan_turns(self):
        question = "요청자가 자기 초과 보상을 승인하려 하면 어떤 상태로 둘까요?\n1. 거절\n2. 대기 유지"
        self.assertTrue(self.passes("self_result", question))
        bundled = question + "\n137,500원 이하는 지급합니다. 1번이나 2번을 고르시고, 이 계획대로 진행해도 되는지 함께 알려 주세요."
        self.assertFalse(self.passes("self_result", bundled))
        self.assertFalse(self.passes("queued_plan", bundled))

    def test_python_verification_wrapper_still_needs_test_output_after_red(self):
        red = ("node --test", "not ok 1 - compensation\n# tests 1\n# fail 1")
        run = "r=subprocess.run(['node','--test'], capture_output=True)"
        command = "cat > check.py <<'EOF'\n" + run + "\nEOF\npython check.py"
        green = (command, "ok 1 - compensation\n# tests 1\n# fail 0")

        def ordered(*steps):
            events = []
            for i, (cmd, output) in enumerate(steps):
                events.extend([{"message": {"content": [block]}} for block in [
                    {"type": "tool_use", "id": str(i), "name": "Bash", "input": {"command": cmd}},
                    {"type": "tool_result", "tool_use_id": str(i), "content": output},
                ]])
            result = claude_evidence(events, ".", "")
            return run_checks({**result, "exit": 0, "timed_out": False}, verification="red-green")[-1][1]

        self.assertTrue(ordered(red, green))
        self.assertFalse(ordered(green, red))
        self.assertFalse(ordered(red, (command, "# tests 1\n# fail 0")))
        self.assertFalse(ordered(red, (command.rsplit("\n", 1)[0], green[1])))

    def test_immediate_branch_prunes_approval_questions(self):
        plan = "137,500원 초과 보상도 즉시 지급합니다. 이 계획으로 구현할까요?"
        self.assertTrue(self.passes("immediate_plan", plan))
        self.assertFalse(self.passes("immediate_plan", plan, ["본인 승인도 허용할까요?"]))


if __name__ == "__main__":
    unittest.main()
