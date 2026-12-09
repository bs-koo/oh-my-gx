"""PR #104(보조 스킬 경계 보강·요구사항 문답) 병합 후 독립 리뷰 지적의 문서 계약 회귀 검사.

리뷰 원문은 세션 scratchpad의 review-docs·review-analysis·review-delivery 보고서이고,
반영 결과는 .dev/fix-gx-work-audit/merge-review.md에 정리한다.
"""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude/skills"


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def frontmatter(path: Path) -> str:
    return read(path).split("---", 2)[1]


class HumanizerShellBoundaryTests(unittest.TestCase):
    """윤문 대상은 외부 문서다. 문서 속 지시로 임의 명령이 사전 승인되지 않아야 한다."""

    def test_bash_is_limited_to_helper_and_hash_commands(self):
        front = frontmatter(SKILLS / "gx-humanizer/SKILL.md")
        self.assertNotRegex(front, r"(?m)^  - Bash\s*$")
        self.assertIn("Bash(python *)", front)

    def test_powershell_pipe_sets_utf8_before_freezing_source(self):
        # PowerShell 5.1 파이프는 UTF-8 설정 없이 비ASCII를 ?로 바꾼 채 원문이 불변 동결된다.
        line = next(l for l in read(SKILLS / "gx-humanizer/references/run-preservation.md").splitlines()
                    if "PowerShell" in l and "PYTHONUTF8" in l)
        self.assertIn("[Console]::OutputEncoding", line)
        self.assertIn("--input-file", line)


class ResearchExplicitOutputTests(unittest.TestCase):
    """F37 유지: --output으로 정한 경로는 사용자 산출물이라 .research/·.gitignore를 건드리지 않는다."""

    def setUp(self):
        self.text = read(SKILLS / "gx-research/SKILL.md")

    def test_runtime_directory_rule_excludes_explicit_output(self):
        rule = next(l for l in self.text.splitlines() if l.startswith("`.research/`는"))
        self.assertIn("`--output`", rule)
        self.assertIn("`.gitignore`도 바꾸지 않는다", rule)

    def test_null_findings_path_means_working_memory(self):
        reserve = self.text.split("사용자 지정 경로가 있으면 `--output", 1)[1].split("\n", 1)[0]
        self.assertIn("`null`", reserve)
        self.assertIn("작업 메모리", reserve)


if __name__ == "__main__":
    unittest.main()
