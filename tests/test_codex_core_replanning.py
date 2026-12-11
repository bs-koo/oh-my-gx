"""red-writer 역할이 새 실패 케이스와 이미 통과하는 기존 케이스를 구분하는지 확인한다.

문서 문구 검사이며 모델의 지시 준수, 실제 앱 또는 인증 설치 smoke가 아니다.
4.1.0에서 v3 재계획 표(add·replace·keep·retire)를 없애고, 승인된 계획 변경으로 바뀐 기존 케이스만 고치는 규칙으로 줄였다.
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
                for phrase in ("새로 쓰는 케이스는 반드시 실패해야 합니다",
                               "이미 통과하는 기존 케이스를 억지로 실패시키지 않습니다",
                               "주 진행자가 지정한 케이스만 고치고"):
                    self.assertIn(phrase, text, f"{path}: 기존 GREEN 보존 규칙 누락")
                self.assertNotIn("3. **테스트가 반드시 실패해야 합니다.**", text,
                                 "역할의 절대 규칙도 신규 케이스와 기존 GREEN을 구분해야 함")


if __name__ == "__main__":
    unittest.main()
