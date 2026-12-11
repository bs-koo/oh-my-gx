"""실행 지시문이 필요한 시점에 읽히고 단일 파일에 보관되는지 검증한다."""

from pathlib import Path
import re
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".claude/skills"
CONTEXT_MODES = {
    "신규": "modes/create.md",
    "문서 기반": "modes/from-document.md",
    "갱신": "modes/update.md",
    "동기화": "modes/sync.md",
    "작업 계획": "modes/plan.md",
}


class SkillInstructionLayoutTests(unittest.TestCase):
    def text(self, path: Path) -> str:
        return path.read_text(encoding="utf-8")

    def assert_relative_links_resolve(self, path: Path) -> None:
        """출력 템플릿을 제외한 지시문 링크를 파일 위치 기준으로 확인한다."""
        fence = None
        for line in self.text(path).splitlines():
            marker = re.match(r"^[ \t]*(`{3,}|~{3,})(.*)$", line)
            if marker:
                token, rest = marker.groups()
                if fence is None:
                    fence = token
                elif token[0] == fence[0] and len(token) >= len(fence) and not rest.strip():
                    fence = None
                continue
            if fence is not None:
                continue
            for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", line):
                target = target.split("#", 1)[0]
                if not target or "://" in target or target.startswith("mailto:"):
                    continue
                self.assertTrue((path.parent / target).is_file(), f"{path}: {target}")

    def test_relative_links_ignore_output_template_but_check_instructions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "mode.md"
            (source.parent / "existing.md").write_text("참조 본문", encoding="utf-8")
            source.write_text(
                "참조: [실제 지시문](existing.md)\n"
                "```markdown\n"
                "# 생성될 context/README.md\n"
                "- [공통 용어 사전](glossary.md)\n"
                "```\n",
                encoding="utf-8",
            )
            self.assert_relative_links_resolve(source)
            source.write_text(
                source.read_text(encoding="utf-8") + "참조: [누락된 지시문](missing.md)\n",
                encoding="utf-8",
            )
            with self.assertRaises(AssertionError):
                self.assert_relative_links_resolve(source)

    def test_context_modes_are_conditionally_loaded(self):
        directory = SKILLS / "gx-context"
        main = self.text(directory / "SKILL.md")
        for mode, relative in CONTEXT_MODES.items():
            with self.subTest(mode=mode):
                self.assertTrue((directory / relative).is_file())
                pointer = rf'^\s*-\s*`{re.escape(mode)}`\s*→\s*`Read\("{re.escape(relative)}"\)`'
                self.assertRegex(main, re.compile(pointer, re.MULTILINE))
                self.assert_relative_links_resolve(directory / relative)
        self.assertLessEqual(len(main.splitlines()), 320)

    def test_context_mode_sections_have_one_owner(self):
        directory = SKILLS / "gx-context"
        expected = {
            "## 모드 A: 스캔 (코드베이스 분석)": "modes/create.md",
            "## 모드 B: 신규 (Q&A 기반)": "modes/create.md",
            "## 모드 C: 문서 기반 (--from)": "modes/from-document.md",
            "## 모드 D: 갱신": "modes/update.md",
            "## 모드 E: 동기화 (--sync)": "modes/sync.md",
            "### C-4-1. 요구사항 원장 반영": "modes/from-document.md",
            "## 주제 문서 헤더 템플릿": "modes/update.md",
            "## 작업 계획 갱신 (모든 모드 공통 마무리)": "modes/plan.md",
        }
        paths = [directory / "SKILL.md", *(directory / p for p in CONTEXT_MODES.values())]
        for heading, owner in expected.items():
            with self.subTest(heading=heading):
                self.assertTrue((directory / owner).is_file())
                self.assertIn(heading, self.text(directory / owner).splitlines())
                owners = [p for p in paths if p.is_file() and heading in self.text(p).splitlines()]
                self.assertEqual(owners, [directory / owner])

    def test_context_internal_reads_resolve_from_skill_directory(self):
        directory = SKILLS / "gx-context"
        document_mode = self.text(directory / "modes/from-document.md")
        for relative in ("modes/create.md", "modes/update.md"):
            with self.subTest(relative=relative):
                self.assertIn(f'Read("{relative}")', document_mode)
                self.assertTrue((directory / relative).is_file())
        for relative in CONTEXT_MODES.values():
            with self.subTest(mode=relative):
                self.assertIn("상대경로는 gx-context/SKILL.md 위치를 기준으로", self.text(directory / relative))

    def test_scan_lives_with_the_templates_it_uses(self):
        # 스캔(모드 A)은 B-0·B-9-1 템플릿과 같은 create.md에 두어 SKILL.md가 모든 모드에 읽히지 않게 한다.
        main = self.text(SKILLS / "gx-context/SKILL.md")
        self.assertNotIn("## 모드 A:", main)
        self.assertRegex(main, re.compile(r'^\s*-\s*`스캔`\s*→\s*`Read\("modes/create\.md"\)`의 모드 A', re.MULTILINE))
        create = self.text(SKILLS / "gx-context/modes/create.md")
        self.assertLess(create.index("## 모드 A: 스캔"), create.index("### B-0. context/ 디렉토리 초기화"))
        self.assertIn("### B-9-1. status.md 작성", create)

    def test_scan_reads_b0_when_readme_is_missing_but_glossary_exists(self):
        create = self.text(SKILLS / "gx-context/modes/create.md")
        section = create.split("### A-3. 초안 생성", 1)[1].split("### A-4. 사용자 검토", 1)[0]
        self.assertIn("`context/README.md` 또는 `context/glossary.md`가 없으면 아래 B-0", section)
        self.assertLess(section.index("아래 B-0"), section.index("1. 도메인별 디렉토리 생성"))
        self.assertIn("B-0과 동일하게 `context/README.md` 생성", section)
        self.assertNotIn('Read("modes/create.md")', section)

    def test_scan_reads_status_template_when_root_files_exist_and_domain_is_new(self):
        create = self.text(SKILLS / "gx-context/modes/create.md")
        section = create.split("### A-3. 초안 생성", 1)[1].split("### A-4. 사용자 검토", 1)[0]
        self.assertIn("새 도메인의 `status.md`는 두 루트 파일이 모두 있어도 아래 B-9-1", section)
        self.assertLess(section.index("아래 B-9-1"), section.index("1. 도메인별 디렉토리 생성"))
        self.assertIn("5열 요구사항 원장", section)
        self.assertIn("`<!-- gx-sync", section)

    def test_existing_domain_create_choice_hands_off_once_to_update(self):
        main = self.text(SKILLS / "gx-context/SKILL.md")
        load_rule = main.split("## 모드 실행", 1)[1].split("---", 1)[0]
        create = self.text(SKILLS / "gx-context/modes/create.md")
        section = create.split("### B-1. 도메인 확인", 1)[1].split("### B-2. 공통 정보 점검과 필요한 질문", 1)[0]
        self.assertIn("신규 B-1에서 기존 도메인의 갱신을 선택할 때", load_rule)
        self.assertIn("해당 mode 파일을 추가로 Read한다", load_rule)
        self.assertLess(section.index("`context/{도메인}/`이 이미 존재하면"), section.index('"갱신" → `Read("modes/update.md")`'))
        self.assertIn('"갱신" → `Read("modes/update.md")` 후 모드 D를 실행하고 모드 B를 종료한다.', section)
        self.assertIn('"취소" → 작업을 종료한다.', section)
        self.assertEqual(section.count('Read("modes/update.md")'), 1)
        self.assertLess(section.index('"갱신" → `Read("modes/update.md")`'), create.index("### B-2. 공통 정보 점검과 필요한 질문"))

    def test_manual_scan_choice_has_valid_description_and_switches_to_create_in_same_file(self):
        create = self.text(SKILLS / "gx-context/modes/create.md")
        section = create.split("### A-0. 사용자 확인", 1)[1].split("### A-1. 프로젝트 구조 스캔", 1)[0]
        self.assertIn('description: "질문에 답하며 도메인을 수동으로 생성합니다"', section)
        self.assertNotIn('description: "`Read(', section)
        self.assertIn('"수동 생성" → 아래 모드 B(신규)로 전환', section)


if __name__ == "__main__":
    unittest.main()
