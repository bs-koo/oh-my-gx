"""gx-work 전수조사(2026-11-09)의 gx-tdd 쪽 계약 회귀 검사 중 슬림화 뒤에도 유효한 것만 남긴다.

각 검사 이름에 결함 ID(fNN)를 붙였다. 실제 모델 세션의 행동(질문 UI·도구 호출)은 이 검사가 증명하지 않는다.
"""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TDD = ROOT / ".claude/skills/gx-tdd"
GOLDEN = ROOT / "tests/golden-scenarios.md"


def line_with(text: str, *needles: str) -> str:
    return next(line for line in text.splitlines() if all(needle in line for needle in needles))


def description() -> str:
    meta = (TDD / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[1]
    return line_with(meta, "description:")


class EntryDescriptionTests(unittest.TestCase):
    def test_f02_description_targets_explicit_tdd_handoff_and_resume(self):
        text = description()
        for needle in ("TDD", "gx-work", "재개"):
            self.assertIn(needle, text)
        self.assertNotIn("기능 개발·버그 수정의 TDD 실행", text)
        self.assertRegex(text, r"일반[^.]*gx-work", "일반 개발 요청은 gx-work가 먼저 받는다")


class LegacyAndReferenceTests(unittest.TestCase):
    def test_f32_only_legacy_context_mentions_gx_dev(self):
        for path in sorted(TDD.rglob("*.md")):
            for line in path.read_text(encoding="utf-8").splitlines():
                if "gx-dev" not in line:
                    continue
                with self.subTest(path=str(path.relative_to(TDD)), line=line[:50]):
                    self.assertRegex(line, r"제거|이력|다른 파이프라인|구버전")
                    self.assertNotRegex(line, r"gx-dev로|gx-dev를 사용|/gx-dev")
        self.assertNotIn("`/gx-dev", GOLDEN.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
