"""gx-work 전수조사(2026-11-09) G4 범위의 배포 스킬·에이전트·사용자 문서 회귀 검사.

커밋·PR 스킬은 실제 git 동작으로, 나머지 지시문은 사용자에게 약속한 결과가
문서에 남아 있는지로 검사한다. 감사 항목 ID(F18 등)는 .dev/fix-gx-work-audit/audit-report.md다.
"""

import ast
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude/skills"
COMMIT = SKILLS / "gx-commit/SKILL.md"
PULL_REQUEST = SKILLS / "gx-pull-request/SKILL.md"
PROTECTED_CAPTURES = tuple(f".dev/{name}/decisions.md" for name in ("main", "master", "develop", "trunk"))


def text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def between(body: str, start: str, end: str | None = None) -> str:
    """start 이후부터 end 전까지를 돌려준다. 표식이 없으면 테스트가 실패하도록 예외를 낸다."""
    tail = body.split(start, 1)[1]
    return tail.split(end, 1)[0] if end else tail


def staged_after_reset(files: list[str], specs: list[str]) -> list[str]:
    """files를 모두 스테이징한 뒤 문서의 pathspec으로 reset하고 남은 스테이징 목록을 반환한다."""
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary)

        def git(*args):
            return subprocess.run(
                ["git", "-c", "user.name=gx", "-c", "user.email=gx@example.com",
                 "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
                cwd=root, check=True, capture_output=True, text=True,
            )

        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "init")
        for relative in files:
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x\n", encoding="utf-8")
        git("add", "-A")
        subprocess.run(["git", "reset", "-q", "--", *specs], cwd=root, check=False, capture_output=True)
        return sorted(git("diff", "--cached", "--name-only").stdout.split())


class CommitRunInputExclusionTests(unittest.TestCase):
    """F18·I10: 보호 브랜치 결정 기록은 gx-commit-index.py의 제외 목록으로만 unstage되고, 현재 run 입력은 남는다.

    실행 입력(handoff·intake·진입 결정)은 state의 포인터가 가리키므로 공유돼야 다른 PC·워크트리에서
    재개할 수 있다. 보호 브랜치 결정 기록은 작업 브랜치 생성 전 질문의 잔재라 이후 브랜치에 섞이면 안 된다.
    """

    @unittest.skipUnless(shutil.which("git"), "git 필요")
    def test_helper_exclusions_unstage_only_protected_branch_captures(self):
        source = text(ROOT / "scripts/gx-commit-index.py")
        specs = ast.literal_eval(re.search(r"(?m)^RUNTIME = (\[.*\])$", source).group(1))
        staged = staged_after_reset(
            [*PROTECTED_CAPTURES, ".dev/f3a9-run/handoff.json", ".dev/f3a9-run/decisions.md",
             ".dev/feat-x/decisions.md", ".dev/feat-x/state.md", "src/App.java"], specs)
        self.assertEqual(staged, [".dev/f3a9-run/decisions.md", ".dev/f3a9-run/handoff.json",
                                  ".dev/feat-x/decisions.md", ".dev/feat-x/state.md", "src/App.java"])


LEGACY_MARKERS = ("제거", "레거시", "기존 gx-dev", "pipeline: gx-dev", "구버전")
CURRENT_GUIDES = (
    COMMIT, PULL_REQUEST,
    *sorted((SKILLS / "gx-setup").rglob("*.md")),
    *sorted((SKILLS / "gx-edge-cases").rglob("*.md")),
    *sorted((SKILLS / "gx-visualize").rglob("*.md")),
    *sorted((ROOT / "agents").glob("*.md")),
    ROOT / ".claude/rules/skill-routing.md",
    ROOT / "README.md", ROOT / "index.html",
    *(ROOT / "docs" / name for name in (
        "guide.md", "codex-guide.md", "onboarding-guide.md", "prompt-examples.md", "tdd-guide.md",
        "test-harness-guide.md", "gx-visualize-guide.md", "design-decisions.md")),
)


class RemovedDevPipelineGuidanceTests(unittest.TestCase):
    """F32: 현행 안내는 제거된 gx-dev를 쓰라고 하지 않는다. 레거시 처리 문맥만 남는다."""

    def test_every_gx_dev_mention_is_legacy_context(self):
        for path in CURRENT_GUIDES:
            for number, line in enumerate(text(path).splitlines(), 1):
                if "gx-dev" in line:
                    with self.subTest(path=path.relative_to(ROOT).as_posix(), line=number):
                        self.assertTrue(any(marker in line for marker in LEGACY_MARKERS), line.strip())

    def test_agent_descriptions_name_their_current_callers(self):
        def description(name):
            return between(text(ROOT / "agents" / f"{name}.md"), "description: |", "<example>")

        for name in ("red-writer", "implementer", "reviewer", "researcher"):
            with self.subTest(role=name):
                self.assertIn("oh-my-gx:gx-tdd", description(name))
                self.assertNotIn("gx-cross-review", description(name))
        for name in ("architect", "security-auditor"):
            with self.subTest(role=name):
                self.assertIn("oh-my-gx:gx-lens", description(name))
        # v4.1.0에서 어떤 스킬도 부르지 않던 역할과 단독 RGR 전용 역할을 삭제했다.
        for name in ("coder", "qa-manager", "hacker", "simplifier", "product-owner",
                     "test-architect", "green-coder", "refactor-coder"):
            with self.subTest(removed=name):
                self.assertFalse((ROOT / "agents" / f"{name}.md").exists())


class UserDocumentBehaviourTests(unittest.TestCase):
    """F01·F19·F28·F34: 사용자 문서가 실제 스킬 동작과 같은 결과를 약속한다."""

    def test_routing_documents_open_ended_work_ids(self):
        routing = text(ROOT / ".claude/rules/skill-routing.md")
        self.assertIn("W01 시작해줘", routing)
        self.assertIn("두 자리 이상", routing)
        self.assertIn("W100", routing)

    def test_docs_do_not_fix_work_ids_to_two_digits(self):
        for path in (ROOT / "README.md", ROOT / "index.html", ROOT / ".claude/rules/skill-routing.md",
                     *(ROOT / "docs").glob("*.md")):
            for line in text(path).splitlines():
                if "두 자리" in line:
                    with self.subTest(path=path.name):
                        self.assertIn("두 자리 이상", line)

    def test_onboarding_explains_removed_ralph_exit(self):
        onboarding = text(ROOT / "docs/onboarding-guide.md")
        self.assertIn("--ralph", onboarding)
        self.assertIn("새 브랜치", onboarding)
        self.assertIn("워크트리", onboarding)

    def test_pages_do_not_promise_removed_unattended_runs(self):
        self.assertNotIn("무인 실행", text(ROOT / "index.html"))

    def test_direct_tdd_example_names_an_explicit_tdd_request(self):
        """F02: gx-tdd 직접 호출 예시는 TDD를 명시한 요청이어야 한다."""
        rows = re.findall(r'<span class="usage-say">"([^"]+)"</span><span class="usage-arrow">→</span>'
                          r'<span class="usage-skill">gx-tdd</span>', text(ROOT / "index.html"))
        self.assertEqual(len(rows), 1)
        self.assertIn("TDD", rows[0])
        self.assertIn("테스트 먼저", rows[0])


if __name__ == "__main__":
    unittest.main()
