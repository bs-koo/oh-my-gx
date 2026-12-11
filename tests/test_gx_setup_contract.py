"""gx-setup이 설정 필드(베이스 브랜치·기본값)와 등록 직후 감지 확인을 실제 계약대로 안내하고,
쓰는 시점에 설정을 채우는 config helper가 사용자 값을 지키는지 검사한다."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SETUP = ROOT / ".claude/skills/gx-setup"
TEMPLATE = SETUP / "references/config.template.json"
DEV_IGNORE = ROOT / ".claude/skills/gx-work/references/dev-ignore-check.md"
CONFIG_HELPER = ROOT / "scripts/codex-project-config.py"


def read(path):
    return Path(path).read_text(encoding="utf-8")


class ConfigDefaultsTests(unittest.TestCase):
    def test_template_carries_shared_fields_with_current_behavior_defaults(self):
        config = json.loads(read(TEMPLATE))
        self.assertEqual(config["conventions"]["baseBranch"], "")
        # 읽는 곳이 없는 거절 기억(declined)과 경고 패턴(warningPattern)은 두지 않는다.
        self.assertEqual(config["notifications"]["googleChat"], {"enabled": False, "webhookUrl": ""})
        for name, project_type in config["projectTypes"].items():
            with self.subTest(project_type=name):
                self.assertNotIn("warningPattern", project_type)
        self.assertEqual(config["devSharing"], "")
        self.assertEqual(config["devArtifacts"], "commit")
        self.assertEqual(config["workflowDefaults"], {"stopAt": ""})
        for retired in ("modelProfile", "contextLimits", "buildArtifactPatterns", "documentChecks"):
            self.assertNotIn(retired, config)
        self.assertNotIn("commitFormat", config["conventions"])
        self.assertEqual(config["timeouts"]["build"], 600000)
        self.assertEqual(config, json.loads(read(ROOT / ".claude/config.json")))


class SetupContractTests(unittest.TestCase):
    def setUp(self):
        self.skill = read(SETUP / "SKILL.md")

    def test_base_branch_is_asked_once_only_when_main_and_develop_coexist(self):
        step = self.skill.split("### 3.6단계", 1)[1].split("\n### ", 1)[0]
        self.assertIn('Read("references/base-branch.md")', step)
        reference = read(SETUP / "references/base-branch.md")
        for contract in ("`main`과 `develop`이 **함께** 있을 때만", "conventions.baseBranch",
                         '{"conventions":{"baseBranch":"{선택}"}}', "매번 묻기", "기존 설정 유지"):
            self.assertIn(contract, reference)

    def test_skipped_chat_writes_nothing_and_setup_remains_the_way_to_change_it(self):
        chat = read(SETUP / "references/google-chat.md")
        skip = chat.split('- "건너뛰기" →', 1)[1].split("\n", 1)[0]
        self.assertIn("config를 바꾸지 않고", skip)
        self.assertIn("/gx-setup 재실행", skip)
        self.assertNotIn("declined", chat)
        ignore = read(DEV_IGNORE)
        self.assertIn('`devSharing`을 `"ignore"`로 기록', ignore)
        self.assertIn("바꾸려면 /gx-setup을 다시 실행하세요", ignore)
        first = ignore.split("## 1.", 1)[1].split("## 2.", 1)[0]
        self.assertIn('`"ignore"`', first)
        self.assertIn("gx-setup이 실행하는 것이 아니면 묻지 않고", first)


class ConfigOnDemandTests(unittest.TestCase):
    """gx-setup 없이 gx-verify·gx-pull-request가 쓰는 시점에 config를 채우는 helper 경로."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gx-config-on-demand-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.config = self.root / ".claude/config.json"

    def save(self, updates, *extra):
        return subprocess.run([sys.executable, str(CONFIG_HELPER), "--cwd", str(self.root), *extra,
                               "--updates", "-"], input=json.dumps(updates, ensure_ascii=False),
                              capture_output=True, text=True, encoding="utf-8", timeout=30)

    def test_missing_config_without_template_keeps_only_the_saved_values(self):
        # 템플릿 프리셋(java-spring·node의 검증 안 된 build/buildOnly)을 심지 않는다.
        node = {"detect": ["package.json"], "test": "node --test"}
        result = self.save({"projectTypes": {"node": node}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), {"projectTypes": {"node": node}})
        result = self.save({"conventions": {"baseBranch": "develop"}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")),
                         {"projectTypes": {"node": node}, "conventions": {"baseBranch": "develop"}})
        self.assertEqual(sorted(p.name for p in self.config.parent.iterdir()), ["config.json"])

    def test_template_is_used_only_when_given_for_a_missing_config(self):
        result = self.save({"vcs": "git"}, "--template", str(TEMPLATE))
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = json.loads(read(TEMPLATE))
        expected["vcs"] = "git"
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), expected)

    def test_object_values_are_never_replaced_by_non_objects(self):
        self.config.parent.mkdir()
        original = '{"conventions": {"baseBranch": "main", "custom": 1}}\n'
        self.config.write_text(original, encoding="utf-8")
        for updates in ({"conventions": "develop"}, {"conventions": None}, {"conventions": ["main"]}):
            with self.subTest(updates=updates):
                result = self.save(updates)
                self.assertEqual(result.returncode, 1)
                self.assertIn("conventions", result.stderr)
                self.assertEqual(self.config.read_text(encoding="utf-8"), original)

    def test_arrays_are_replaced_whole_and_the_rule_is_documented(self):
        self.config.parent.mkdir()
        self.config.write_text(json.dumps({"projectTypes": {"node": {
            "detect": ["package.json"], "roots": ["apps/web", "apps/api"]}}}), encoding="utf-8")
        result = self.save({"projectTypes": {"node": {"roots": ["apps/web"]}}})
        self.assertEqual(result.returncode, 0, result.stderr)
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(saved["projectTypes"]["node"], {"detect": ["package.json"], "roots": ["apps/web"]})
        usage = subprocess.run([sys.executable, str(CONFIG_HELPER), "--help"],
                               capture_output=True, text=True, encoding="utf-8", timeout=30).stdout
        self.assertIn("Arrays and other values are replaced as a whole", usage)
        self.assertIn("--missing-only", usage)
        self.assertIn("배열과 그 밖의 값은 통째로 바뀌므로", read(SETUP / "SKILL.md"))
        self.assertIn("전체 배열을 보낸다", read(SETUP / "references/project-type-registration.md"))

    def test_missing_only_keeps_set_values_and_fills_only_unset_paths(self):
        # gx-verify·gx-pull-request는 --missing-only로 사용자가 정한 값을 덮어쓰지 않는다.
        self.config.parent.mkdir()
        self.config.write_text(json.dumps({
            "conventions": {"baseBranch": "main", "branchTypes": ["feat", "hotfix"], "custom": 1},
            "projectTypes": {"node": {"detect": ["package.json"], "test": "pnpm test"}},
            "devSharing": "",
            "workflowDefaults": {"stopAt": None},
        }), encoding="utf-8")
        result = self.save({
            "conventions": {"baseBranch": "develop", "branchTypes": ["feat"],
                            "prTitleMapping": {"feat": "FEATURE"}},
            "projectTypes": {"node": {"detect": ["package.json", "web/package.json"], "test": "npm test",
                                      "buildOnly": "npm run build"},
                             "python": {"detect": ["pyproject.toml"], "test": "pytest"}},
            "devSharing": "ignore",
            "workflowDefaults": {"stopAt": "pr"},
        }, "--missing-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")), {
            "conventions": {"baseBranch": "main", "branchTypes": ["feat", "hotfix"], "custom": 1,
                            "prTitleMapping": {"feat": "FEATURE"}},
            "projectTypes": {"node": {"detect": ["package.json"], "test": "pnpm test",
                                      "buildOnly": "npm run build"},
                             "python": {"detect": ["pyproject.toml"], "test": "pytest"}},
            "devSharing": "ignore",
            "workflowDefaults": {"stopAt": "pr"},
        })

    def test_missing_only_fills_template_placeholders_and_creates_minimal_file(self):
        result = self.save({"conventions": {"baseBranch": "develop"}}, "--missing-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(self.config.read_text(encoding="utf-8")),
                         {"conventions": {"baseBranch": "develop"}})
        # gx-setup이 템플릿으로 만든 config의 빈 문자열은 미설정 자리표시자라 채우고, 채워진 값은 둔다.
        self.config.unlink()
        self.assertEqual(self.save({"vcs": "git"}, "--template", str(TEMPLATE)).returncode, 0)
        result = self.save({"conventions": {"baseBranch": "develop"},
                            "projectTypes": {"node": {"test": "node --test"}}}, "--missing-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        template = json.loads(read(TEMPLATE))
        self.assertEqual(saved["conventions"]["baseBranch"], "develop")
        self.assertEqual(saved["projectTypes"]["node"]["test"], template["projectTypes"]["node"]["test"])
        self.assertEqual(saved["vcs"], "git")

    def test_missing_only_leaves_a_complete_file_byte_for_byte(self):
        self.config.parent.mkdir()
        original = b'{\r\n    "conventions": {"baseBranch": "main"}\r\n}\r\n'
        self.config.write_bytes(original)
        result = self.save({"conventions": {"baseBranch": "develop"}}, "--missing-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.config.read_bytes(), original)
        # 객체를 객체가 아닌 값으로 바꾸려는 갱신은 이 옵션에서도 오류로 막는다.
        result = self.save({"conventions": "develop"}, "--missing-only")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.config.read_bytes(), original)

    @unittest.skipUnless(shutil.which("git"), "git 필요")
    def test_minimal_config_is_valid_for_routing_and_later_setup(self):
        (self.root / "package.json").write_text('{"scripts":{"test":"node --test"}}', encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, capture_output=True)

        def route():
            process = subprocess.run([sys.executable, str(ROOT / "scripts/gx-work.py"), "route",
                                      "--project-root", str(self.root), "--intent", "implement", "--goal", "로그인 수정"],
                                     capture_output=True, text=True, encoding="utf-8", timeout=60)
            return json.loads(process.stdout)

        def scan():
            process = subprocess.run([sys.executable, str(ROOT / "scripts/gx-setup-scan.py"),
                                      "--cwd", str(self.root), "--config-source", "existing"],
                                     capture_output=True, text=True, encoding="utf-8", timeout=60)
            return json.loads(process.stdout)

        self.assertEqual(self.save({"conventions": {"baseBranch": "develop"}}).returncode, 0)
        routed = route()
        self.assertNotEqual(routed.get("setup-reason"), "config-invalid")
        self.assertFalse(routed.get("blocking", False))
        self.assertTrue(scan()["requires_confirmation"])

        self.assertEqual(self.save({"projectTypes": {"node": {
            "detect": ["package.json"], "test": "node --test"}}}).returncode, 0)
        self.assertIsNone(route().get("setup-reason"))
        report = scan()
        self.assertFalse(report["requires_confirmation"])
        self.assertEqual([marker["registered_types"] for marker in report["markers"]], [["node"]])


class DetectionCheckTests(unittest.TestCase):
    """F2: 등록 직후 감지 확인 문서의 helper 호출이 실제 CLI와 맞는지 실제 저장소로 확인한다."""

    def command(self):
        registration = read(SETUP / "references/project-type-registration.md")
        found = re.search(r'`python "<GX_PLUGIN_ROOT>/scripts/gx-test-plan\.py" (plan [^`]+)`', registration)
        self.assertIsNotNone(found, "등록 직후 감지 확인 명령 누락")
        return found[1].replace('"<PROJECT_ROOT>"', "{root}").split()

    def run_check(self, root):
        args = [part.format(root=root) for part in self.command()]
        return subprocess.run([sys.executable, str(ROOT / "scripts/gx-test-plan.py"), *args],
                              capture_output=True, text=True, encoding="utf-8", timeout=60)

    def test_documented_command_reports_path_detect_and_failure(self):
        with tempfile.TemporaryDirectory(prefix="gx-setup-detect-") as directory:
            root = Path(directory).resolve()
            (root / "backend").mkdir()
            (root / "backend/build.gradle.kts").write_text("plugins {}\n", encoding="utf-8")
            (root / ".claude").mkdir()
            config = root / ".claude/config.json"

            def register(detect):
                config.write_text(json.dumps({"projectTypes": {"java": {
                    "detect": [detect], "test": "./gradlew test", "buildOnly": "./gradlew build -x test"}}}),
                    encoding="utf-8")

            register("backend/build.gradle.kts")
            env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.test",
                       GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.test")
            for git in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
                subprocess.run(["git", *git], cwd=root, check=True, capture_output=True, env=env)
            result = self.run_check(root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("java:backend", {entry["project"] for entry in json.loads(result.stdout)["entries"]})
            register("back/build.gradle.kts")
            missed = self.run_check(root)
            self.assertEqual(missed.returncode, 1)
            self.assertIn("no project types detected", missed.stderr)


if __name__ == "__main__":
    unittest.main()
