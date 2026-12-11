"""gx-work 전수조사(2026-11-09) 결함 중 gx-work 문서·gx-context·gx-research 계약의 회귀 검사.

결함 ID는 `.dev/fix-gx-work-audit/audit-report.md`를 따른다. 문서 지시문이 소비 프로젝트에
설치되어 모델이 읽는 계약이므로, 수정한 결정이 문서에서 다시 사라지거나 옛 문구가 되살아나지
않는지 확인한다. 실제 세션의 스킬 선택·질문 UI는 여기서 검증하지 않는다.
"""

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude/skills"
WORK = SKILLS / "gx-work"
REFS = WORK / "references"
CONTEXT = SKILLS / "gx-context"
RESEARCH = SKILLS / "gx-research"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def description(path: Path) -> str:
    front = read(path).split("---", 2)[1]
    return re.search(r"(?m)^description:\s*(.+)$", front).group(1)


def section(text: str, start: str, end: str = "\n## ") -> str:
    tail = text.split(start, 1)[1]
    return tail.split(end, 1)[0]


class TriggerDescriptionTests(unittest.TestCase):
    """F02: 자연어 개발 요청이 gx-work로 들어올 수 있게 설명 앞부분과 eval 세트를 둔다."""

    def test_work_description_leads_with_entry_triggers(self):
        text = description(WORK / "SKILL.md")
        first = text.split("다.", 1)[0]
        for marker in ("기능 구현", "버그 수정", "PR까지", "이어서", "W01", "계획만"):
            self.assertIn(marker, first)
        self.assertLessEqual(len(text), 1024)

    def test_context_description_sends_development_to_work(self):
        text = description(CONTEXT / "SKILL.md")
        for marker in (".dev/plan.md", "요구사항 추가", "작업 나눠줘"):
            self.assertIn(marker, text)
        self.assertRegex(text, r"개발[^.]*gx-work")

    def test_trigger_eval_set_covers_audit_scenarios_without_claiming_a_run(self):
        data = json.loads(read(WORK / "evals/evals.json"))
        self.assertEqual(data["skill_name"], "gx-work")
        self.assertEqual(data["run-status"], "NOT_RUN")
        evals = data["evals"]
        self.assertEqual([item["id"] for item in evals], list(range(1, len(evals) + 1)))
        expected = {
            "기능 구현": "gx-work", "버그 수정": "gx-work", "기획서로 PR까지": "gx-work",
            "계획만": "gx-work", "구조 파악": "gx-work", "이어서": "gx-work", "W03 시작": "gx-work",
            "요구사항 추가": "gx-context", "요구사항 추가 후 개발까지": "gx-work", "용어 정리": "gx-context",
            "기술 비교": "gx-research", "정책 영향": "gx-lens", "TDD로": "gx-tdd", "커밋": "gx-commit",
            "커밋하고 PR": "gx-commit", "랄프로": "gx-work", "context 동기화": "gx-context",
            "문서 정리": "gx-context",
        }
        self.assertEqual({item["scenario"]: item["expected_skill"] for item in evals},
                         {name: f"oh-my-gx:{skill}" for name, skill in expected.items()})
        for item in evals:
            with self.subTest(scenario=item["scenario"]):
                self.assertTrue(item["prompt"].strip())
                self.assertTrue(item["expectations"])
                self.assertIs(item["should_trigger"], item["expected_skill"] == "oh-my-gx:gx-work")
        chained = next(item for item in evals if item["scenario"] == "커밋하고 PR")
        self.assertEqual(chained["follow-up-skill"], "oh-my-gx:gx-pull-request")


class WorkIdFormatDocTests(unittest.TestCase):
    """F01: 작업 ID는 `W` + 두 자리 이상 ASCII 숫자(I1)로 문서도 통일한다."""

    def test_documents_describe_two_or_more_digit_ids(self):
        plan_mode = read(CONTEXT / "modes/plan.md")
        self.assertIn("두 자리 이상", plan_mode)
        self.assertIn("W100", plan_mode)
        self.assertNotIn("ID는 `W` + 두 자리 숫자.", plan_mode)
        history = read(REFS / "decision-history.md")
        self.assertIn("두 자리 이상", history)
        self.assertNotIn("자릿수를 제한하지 않는다", history)
        self.assertNotIn("--work Wnn", read(CONTEXT / "references/development-sync.md"))

    def test_plan_helper_message_matches_the_shared_format(self):
        helper = read(CONTEXT / "scripts/plan.py")
        self.assertIn("두 자리 이상", helper)
        self.assertNotIn(r"\d{2}", helper)


class ContextBoundaryTests(unittest.TestCase):
    """F18·F25·F27·F38·F41: gx-context의 run 위치·직접 호출 안내·재질문·임시 파일."""

    def test_intake_reports_in_conversation_and_returns_work_id(self):
        # v4: gx-work는 run-id·인계 파일 없이 gx-context를 부른다. 결과는 대화로 보고한다.
        intake = read(CONTEXT / "references/intake.md")
        for stale in ("context-intake.json", "context-handoff.json", ".dev/<run-id>/", ".dev/{run-id}/"):
            self.assertNotIn(stale, intake)
        returned = intake.split("## 반환과 종료", 1)[1]
        self.assertIn("work-id", returned)
        self.assertIn("인계 파일을 만들지 않는다", returned)

    def test_direct_call_points_to_work_instead_of_claiming_handoff(self):
        intake = read(CONTEXT / "references/intake.md")
        self.assertIn("/oh-my-gx:gx-work", intake)
        self.assertIn("scripts/intake.py -", intake)
        p9 = read(CONTEXT / "modes/plan.md").split("### P-9. 안내", 1)[1]
        self.assertNotIn("다음: gx-work에 목표·종료 지점·원장/계획 포인터를 인계합니다.", p9)
        self.assertIn("/oh-my-gx:gx-work", p9)
        self.assertIn("/oh-my-gx:gx-work", read(CONTEXT / "SKILL.md"))

    def test_scan_confirmation_offers_cancel(self):
        a0 = read(CONTEXT / "modes/create.md").split("### A-0. 사용자 확인", 1)[1].split("### A-1.", 1)[0]
        self.assertIn('label: "취소"', a0)
        self.assertIn('"취소" →', a0)

    def test_named_targets_are_not_asked_again(self):
        main = read(CONTEXT / "SKILL.md")
        self.assertIn("요청에 이미 드러난 선택은 묻지 않는다", main)
        self.assertIn("요청에 갱신 항목이 드러나", read(CONTEXT / "modes/update.md"))
        self.assertIn("요청 문장에서", read(CONTEXT / "modes/sync.md").split("### E-1.", 1)[0])

    def test_stale_owner_references_are_removed(self):
        ignore = read(REFS / "dev-ignore-check.md")
        self.assertNotIn("gx-work·gx-tdd(phase-setup Step 6)", ignore)
        self.assertNotIn("phase-setup", ignore)
        self.assertNotIn("/gx-work·/gx-tdd가 PRD", read(CONTEXT / "modes/create.md"))
        self.assertNotIn("gx-work·gx-tdd의 AC 상한", read(CONTEXT / "modes/plan.md"))

    def test_dev_ignore_answer_is_reused_within_the_run(self):
        # 4.1.0: 같은 대화 안에서만 답을 재사용하고 .dev/<run-id>/ 기록 파일은 만들지 않는다.
        reuse = section(read(REFS / "dev-ignore-check.md"), "## 4. 같은 대화의 결과 재사용")
        for marker in ("그대로 두기", "다시 묻", "기록 파일을 만들지 않는다"):
            self.assertIn(marker, reuse)
        self.assertNotIn(".dev/<run-id>/decisions.md", reuse)


class ResearchOutputTests(unittest.TestCase):
    """F37: 조사 결과는 저장 요청이 있을 때만 파일과 .gitignore를 바꾼다."""

    def setUp(self):
        self.text = read(RESEARCH / "SKILL.md")

    def test_default_delivery_is_conversation(self):
        self.assertNotIn("스킬 실행 시 프로젝트 `.gitignore`에 `.research/` 항목이 없으면 자동 추가한다", self.text)
        delivery = section(self.text, "## 결과 전달 방식")
        for marker in ("gx-work", "저장하지 마", "대화", "--output"):
            self.assertIn(marker, delivery)

    def test_files_and_gitignore_only_in_save_mode(self):
        step0 = self.text.split("### Step 0", 1)[1].split("### Step 1", 1)[0]
        self.assertIn("저장 모드", step0)
        self.assertIn("대화 모드", step0)
        findings = self.text.split("**2-2b. WebSearch", 1)[1].split("**findings.md 형식:**", 1)[0]
        self.assertIn("저장 모드", findings)


class HelperSpecAlignmentTests(unittest.TestCase):
    """통합: G1 helper의 실제 인자·출력과 gx-work 문서가 어긋나지 않는지 확인한다."""

    def setUp(self):
        self.questions = read(REFS / "codex-questions.md")

    def test_register_example_carries_goal_and_run_id(self):
        example = section(self.questions, "등록 입력 예:", "Windows PowerShell 예시:")
        payload = json.loads(re.search(r"\{.+\}", example).group(0))
        self.assertIn("goal", payload)
        self.assertIn("run_id", payload)
        self.assertIn(".dev/<branch-slug>", self.questions)


if __name__ == "__main__":
    unittest.main()
