"""gx-work 전수조사 수정본(fix/gx-work-audit)의 독립 리뷰 지적 회귀 검사.

지시문은 소비 프로젝트에서 모델이 읽는 계약이다. 리뷰가 찾은 모순·막다른 길이 문서에 다시
생기지 않는지 확인한다. 지적 번호는 문서 리뷰의 High/Medium/Low 순번이다.
"""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude/skills"
WORK = SKILLS / "gx-work"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def row(text: str, prefix: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(prefix))


class NewScopeWorktreeTests(unittest.TestCase):
    """High-3: 새 범위 안내의 워크트리 명령은 하나로, 미커밋 변경이면 워크트리만."""

    COMMAND = "git worktree add <경로> -b <새 브랜치> <베이스>"
    FILES = (ROOT / "docs/onboarding-guide.md", ROOT / "scripts/gx-work.py")

    def test_every_worktree_hint_uses_a_new_branch(self):
        for path in self.FILES:
            text = read(path)
            with self.subTest(path=path.name):
                self.assertIn(self.COMMAND, text)
                for bad in re.findall(r"git worktree add[^`\"\n]*", text):
                    self.assertIn("-b <새 브랜치>", bad)
                self.assertNotIn("--detach", text)

    def test_base_checkout_is_only_for_clean_work(self):
        for path in (ROOT / "docs/onboarding-guide.md", ROOT / "scripts/gx-work.py"):
            with self.subTest(path=path.name):
                self.assertIn("미커밋", read(path))


class ReviewOnlyTests(unittest.TestCase):
    """Medium-6: 리뷰만 요청과 엣지케이스 조사의 범위를 확인한다."""

    def test_explicit_edge_case_requests_route_to_the_standalone_skill(self):
        routing = read(ROOT / ".claude/rules/skill-routing.md")
        self.assertIn("`/gx-edge-cases`", row(routing, "| `엣지케이스 조사`"))
        self.assertNotIn("gx-cross-review", routing)


class LowFindingTests(unittest.TestCase):
    def test_auto_stash_pointer_stays_local(self):
        self.assertIn("/.dev/*/auto-stash.txt", read(WORK / "references/dev-sharing.gitignore"))
        self.assertIn("'.dev/*/auto-stash.txt'", read(ROOT / "scripts/gx-commit-index.py"))

    def test_research_findings_follow_output_mode(self):
        body = read(SKILLS / "gx-research/SKILL.md")
        policy = body.split("**Phase 0 응답 실패 정책**", 1)[1].split("\n", 1)[0]
        self.assertIn("저장 모드", policy)
        merge = next(line for line in body.splitlines() if line.startswith("4. 결과를 아래 findings 형식"))
        for marker in ("FINDINGS_PATH", "대화 모드", "덮어쓰지 않는다"):
            self.assertIn(marker, merge)

    def test_research_run_reservation_is_save_mode_only(self):
        # Codex 보강의 실행별 경로 helper는 저장 모드에서만 쓰고, 대화 모드는 파일을 만들지 않는다.
        body = read(SKILLS / "gx-research/SKILL.md")
        reserve = body.split("**실행별 경로 확보", 1)[1].split("\n\n", 1)[0]
        self.assertIn("저장 모드", reserve)
        self.assertIn("gx-research-output.py", reserve)
        finish = body.split("### Step 5: 완료 안내", 1)[1]
        for marker in ("대화로 전달, 파일 없음", "{OUTPUT_PATH}", "{context_command}"):
            self.assertIn(marker, finish)

    def test_dev_repo_routing_exception_matches_current_completion(self):
        rules = read(ROOT / ".claude/rules/skill-routing.md")
        self.assertNotIn("Step 3~4", rules)


if __name__ == "__main__":
    unittest.main()
