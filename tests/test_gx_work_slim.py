"""줄인 gx-verify·gx-tdd·gx-work 지시문의 크기와 연결을 확인한다."""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude/skills"
SLIM = ("gx-verify", "gx-tdd", "gx-work", "gx-commit", "gx-pull-request")
LIMIT = 8192

MINIMAL_STATE = """pipeline: gx-tdd
status: in_progress
verify-status: pending
verify-fingerprint: ""
run-id: "20261207-153000-delete-timeout"
goal: "건물 일괄 삭제 실패 수정"
stop-at: verify
branch: fix/delete-timeout
current-step: "원인 확인, 수정 전"
"""

LINK = re.compile(r"\]\(([^)\s]+)\)|Read\(\"([^\"]+)\"\)")
TICK = re.compile(r"`((?:\.\./)*(?:gx-[\w-]+/)?(?:references|phases)/[\w./-]+\.md)`")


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
    def test_tdd_exposes_a_plan_before_small_changes(self):
        skill = (SKILLS / "gx-tdd/SKILL.md").read_text(encoding="utf-8")
        planning = skill.split("## 작업 시작과 계획", 1)[1].split("\n## ", 1)[0]
        small_change = next(line for line in planning.splitlines() if "한두 파일" in line)
        for field in ("기대 동작", "변경 범위", "검증 방법"):
            with self.subTest(field=field):
                self.assertIn(field, small_change)
        self.assertRegex(small_change, r"테스트[^.]*구현[^.]*전")
        self.assertRegex(small_change, r"사용자에게[^.]*(보여|제시|알리|전달)")
        self.assertRegex(small_change, r"승인[^.]*(없이|생략|않)")
        self.assertIn("독립 설계 비판", planning)
        record = next(line for line in skill.splitlines() if "`state.md`" in line and "기록" in line)
        self.assertRegex(record, r"수정 전[^\n]*작은 수정")

    def test_skill_md_is_within_limit(self):
        for name in SLIM:
            body = (SKILLS / name / "SKILL.md").read_bytes().replace(b"\r\n", b"\n")
            self.assertLessEqual(len(body), LIMIT, name)

    def test_links_in_slim_skills_resolve(self):
        self.assertEqual(broken_links([SKILLS / name for name in SLIM]), [])

    def test_other_skills_do_not_point_to_removed_files(self):
        everything = sorted(path for path in SKILLS.glob("gx-*") if path.is_dir())
        self.assertEqual(broken_links(everything, only=("gx-tdd/", "gx-work/", "gx-verify/")), [])

    def test_backticked_reference_paths_exist_in_some_skill(self):
        """링크가 아닌 `references/x.md` 표기도 어느 스킬엔가 실제로 있어야 한다(다른 스킬 폴더를 말로 가리키는 경우 포함)."""
        everything = sorted(path for path in SKILLS.glob("gx-*") if path.is_dir())
        missing = []
        for root in everything:
            for path in sorted(root.rglob("*.md")):
                for match in TICK.finditer(path.read_text(encoding="utf-8-sig")):
                    target = match.group(1)
                    bases = [path.parent, root, SKILLS, *everything]
                    if not any((base / target).resolve().is_file() for base in bases):
                        missing.append(f"{path.relative_to(ROOT).as_posix()}: {target}")
        self.assertEqual(missing, [])


class MinimalStateTests(unittest.TestCase):
    def test_route_resumes_minimal_state(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            subprocess.run(["git", "init", "-q", "-b", "fix/delete-timeout", str(root)], check=True, capture_output=True)
            (root / ".claude").mkdir()
            (root / ".claude/config.json").write_text(
                json.dumps({"projectTypes": {"node": {"detect": ["package.json"], "test": "node --test"}}}), encoding="utf-8")
            (root / "package.json").write_text("{}", encoding="utf-8")
            state = root / ".dev/fix-delete-timeout/state.md"
            state.parent.mkdir(parents=True)
            state.write_text(MINIMAL_STATE, encoding="utf-8")
            done = subprocess.run([sys.executable, str(ROOT / "scripts/gx-work.py"), "route", "--project-root", str(root),
                                   "--intent", "resume", "--goal", "이어서 해줘"], capture_output=True)
            result = json.loads(done.stdout.decode("utf-8"))
        self.assertEqual(result["action"], "resume", result)
        self.assertEqual(result["run-id"], "20261207-153000-delete-timeout")
        self.assertEqual(result["stop-at"], "verify")


if __name__ == "__main__":
    unittest.main()
