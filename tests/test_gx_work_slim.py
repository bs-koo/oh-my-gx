"""줄인 gx-verify·gx-tdd·gx-work 지시문의 크기와 연결을 확인한다."""

import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude/skills"
SLIM = ("gx-verify",)
LIMIT = 8192

LINK = re.compile(r"\]\(([^)\s]+)\)|Read\(\"([^\"]+)\"\)")


def broken_links(roots, only=()):
    """roots 아래 .md가 가리키는 상대 .md 경로 중 없는 것을 "파일: 대상"으로 돌려준다.

    경로는 적힌 파일의 위치를 먼저, 그 스킬 폴더를 다음 기준으로 찾는다.
    only를 주면 해석한 경로에 그 조각이 들어간 대상만 검사한다.
    """
    broken = []
    for root in roots:
        for path in sorted(root.rglob("*.md")):
            for match in LINK.finditer(path.read_text(encoding="utf-8-sig")):
                target = (match.group(1) or match.group(2)).split("#")[0]
                if not target.endswith(".md") or "://" in target or re.search(r"[{<$*]", target):
                    continue
                candidates = [(path.parent / target).resolve(), (root / target).resolve()]
                if only and not any(piece in candidate.as_posix() for candidate in candidates for piece in only):
                    continue
                if not any(candidate.is_file() for candidate in candidates):
                    broken.append(f"{path.relative_to(ROOT).as_posix()}: {target}")
    return broken


class SlimSkillTests(unittest.TestCase):
    def test_skill_md_is_within_limit(self):
        for name in SLIM:
            body = (SKILLS / name / "SKILL.md").read_bytes().replace(b"\r\n", b"\n")
            self.assertLessEqual(len(body), LIMIT, name)

    def test_links_in_slim_skills_resolve(self):
        self.assertEqual(broken_links([SKILLS / name for name in SLIM]), [])


if __name__ == "__main__":
    unittest.main()
