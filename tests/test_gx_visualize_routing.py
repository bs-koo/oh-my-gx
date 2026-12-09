"""gx-visualize 단독 입력 경로·자연어 라우트 계약."""
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude" / "skills"


class GxVisualizeRoutingTests(unittest.TestCase):
    def test_standalone_input_paths_and_natural_routes_remain_available(self):
        text = (SKILLS / "gx-visualize" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("[--input-path <path>]...", text)
        self.assertIn("기본 수집을 제한하지 않는다", text)
        self.assertIn("명시 경로와 기본 탐색 결과를 합친다", text)
        for phrase in ("시각화 포함", "구조를 그림으로 보여줘", "변경 영향도를 시각화해줘"):
            self.assertIn(phrase, text)
        self.assertIn("명시 요청이 없으면 자동 실행하지 않는다", text)


if __name__ == "__main__":
    unittest.main()
