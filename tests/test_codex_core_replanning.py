"""red-writer 역할이 재계획에서 기존 GREEN 케이스를 보존하도록 구분하는지 확인한다.

문서 문구 검사이며 모델의 지시 준수, 실제 앱 또는 인증 설치 smoke가 아니다.
"""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude/skills"


class CoreReplanningPolicyTests(unittest.TestCase):
    def test_red_writer_role_preserves_green_cases_during_replanning(self):
        for path in (
            ROOT / "agents/red-writer.md",
            SKILLS / "gx-work/references/codex-roles/red-writer.md",
        ):
            with self.subTest(role=path.name):
                text = path.read_text(encoding="utf-8")
                for phrase in ("재계획", "add", "replace", "keep", "retire"):
                    self.assertTrue(phrase in text, f"{path}: 케이스 구분 {phrase} 누락")
                self.assertNotIn("3. **테스트가 반드시 실패해야 합니다.**", text,
                                 "역할의 절대 규칙도 신규 케이스와 기존 GREEN을 구분해야 함")


if __name__ == "__main__":
    unittest.main()
