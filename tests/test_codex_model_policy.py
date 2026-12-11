import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from codex_test_support import ROOT, load


policy = load("gx_model_policy", "scripts/codex-model-policy.py")


class ModelPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.project = Path(self.temporary.name)
        self.capabilities = {
            "models": {
                "gpt-6-astra": ["low", "medium", "high", "xhigh"],
                "gpt-6.1-sol": ["low", "medium", "high"],
            },
            "parent_model": "gpt-6-astra", "parent_reasoning_effort": "xhigh",
        }

    def resolve(self, role="reviewer", **kwargs):
        inputs = {"capabilities": self.capabilities, "cwd": self.project, "role": role}
        inputs.update(kwargs)
        return policy.resolve_policy(**inputs)

    def config(self, value):
        path = self.project / ".claude/config.json"
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        return path

    def test_complete_role_matrix_uses_installed_tiers(self):
        # 역할 9개는 모두 opus라 high다.
        roles = {"architect", "design-critic", "humanizer-fidelity", "humanizer-naturalness", "implementer",
                 "red-writer", "researcher", "reviewer", "security-auditor"}
        self.assertEqual(roles, set(policy.read_object(ROOT / policy.ROLE_INDEX)))
        # index의 티어를 그대로 쓴다(파이프라인·에코·태스크 리뷰·수정 회차 조정은 없다).
        for role in sorted(roles):
            with self.subTest(role=role):
                result = self.resolve(role)
                self.assertEqual(result["tier"], "high")
                self.assertEqual((result["model"], result["reasoning_effort"]), ("gpt-6-astra", "low"))
                for removed in ("pipeline", "base_tier", "effective_tier", "warnings"):
                    self.assertNotIn(removed, result)

    def test_pipeline_is_not_a_policy_input(self):
        with self.assertRaises(TypeError):
            self.resolve(pipeline="gx-tdd")

    def test_override_selects_supported_custom_model_and_effort_without_writing_config(self):
        path = self.config({"vcs": "git", "codex": {"modelTiers": {
            "high": {"model": "team-astra", "reasoning_effort": "low"}}}})
        before = path.read_bytes()
        self.capabilities["models"]["team-astra"] = ["low"]
        result = self.resolve("implementer")
        self.assertEqual((result["model"], result["reasoning_effort"], result["source"]),
                         ("team-astra", "low", "project-config"))
        self.assertEqual(path.read_bytes(), before)
        # mid만 바꾼 설정은 high 역할의 배정을 바꾸지 않는다.
        self.config({"codex": {"modelTiers": {"mid": {"model": "team-sol", "reasoning_effort": "low"}}}})
        self.assertEqual(self.resolve("architect")["source"], "default")

    def test_unsupported_override_falls_back_with_explicit_config_reason(self):
        self.config({"codex": {"modelTiers": {"high": {"model": "unavailable", "reasoning_effort": "high"}}}})
        result = self.resolve()
        self.assertEqual((result["model"], result["source"]), ("gpt-6-astra", "fallback"))
        self.assertIn("project-config", result["reason"])
        self.assertIn("unavailable/high", result["reason"])
        self.assertEqual(result["reasoning_effort"], "high")

    def test_candidate_effort_must_be_allowed_and_effort_is_never_silently_downgraded(self):
        self.capabilities["models"] = {"gpt-6-astra": ["medium", "high"], "gpt-6-sol": ["low"]}
        result = self.resolve("architect")
        self.assertEqual((result["model"], result["reasoning_effort"], result["source"]),
                         ("gpt-6-sol", "low", "fallback"))
        self.capabilities["models"] = {"gpt-6-astra": ["medium"]}
        with self.assertRaisesRegex(ValueError, "low"):
            self.resolve("architect")

    def test_high_selection_prefers_astra_variants_over_parent_sol(self):
        self.capabilities["parent_model"] = "gpt-6.1-sol"
        for available, expected in ((["gpt-6-astra", "gpt-5.6-astra"], "gpt-6-astra"),
                                    (["gpt-5.6-astra"], "gpt-5.6-astra")):
            self.capabilities["models"] = {name: ["low"] for name in ["gpt-6.1-sol", *available]}
            result = self.resolve("implementer")
            self.assertEqual(result["model"], expected)

    def test_auto_selects_newest_available_version_per_family_without_a_release_list(self):
        # 가상 버전은 정렬 규칙 fixture이며 실제 출시/사용 가능 여부를 주장하지 않는다.
        self.capabilities["models"].update({
            "gpt-6.2-astra": ["low", "high"],
            "gpt-6.10-astra": ["low", "high"],
            "gpt-7-sol": ["low", "medium"],
        })
        for role in ("architect", "red-writer"):
            with self.subTest(role=role):
                result = self.resolve(role)
                self.assertEqual((result["model"], result["reasoning_effort"]), ("gpt-6.10-astra", "low"))
                self.assertIn("최신 허용", result["reason"])

    def test_versions_are_numeric_and_major_versions_override_minor_versions(self):
        self.capabilities["models"] = {
            "gpt-6.9-astra": ["low"], "gpt-6.10-astra": ["low"],
            "gpt-7-astra": ["low"], "gpt-10-astra": ["low"],
        }
        self.assertEqual(self.resolve("implementer")["model"], "gpt-10-astra")
        del self.capabilities["models"]["gpt-10-astra"]
        del self.capabilities["models"]["gpt-7-astra"]
        self.assertEqual(self.resolve("implementer")["model"], "gpt-6.10-astra")

    def test_latest_family_choice_filters_effort_and_does_not_guess_snapshot_or_preview_versions(self):
        self.capabilities["models"].update({
            "gpt-7-astra": ["high"],
            "gpt-99-astra-preview": ["low"],
            "gpt-99-astra-2027-01-01": ["low"],
            "gpt-astra-latest": ["low"],
            "gpt-6.2-astra": ["low"],
        })
        result = self.resolve("implementer")
        self.assertEqual((result["model"], result["reasoning_effort"]), ("gpt-6.2-astra", "low"))

    def test_absent_family_fallback_uses_newest_compatible_other_family(self):
        self.capabilities["models"] = {
            "gpt-6.1-sol": ["low", "high", "medium"], "gpt-7-sol": ["low", "high", "medium"]}
        result = self.resolve("architect")
        self.assertEqual((result["model"], result["source"]), ("gpt-7-sol", "fallback"))
        self.assertIn("family:astra", result["reason"])
        self.assertEqual(result["reasoning_effort"], "low")

    def test_pinned_model_override_keeps_older_available_model(self):
        self.capabilities["models"]["gpt-7-astra"] = ["low"]
        self.config({"codex": {"modelTiers": {
            "high": {"model": "gpt-6-astra", "reasoning_effort": "low"}}}})
        self.assertEqual(self.resolve("implementer")["model"], "gpt-6-astra")

    def test_family_override_selects_latest_and_custom_effort(self):
        self.capabilities["models"]["gpt-7-sol"] = ["high"]
        self.config({"codex": {"modelTiers": {
            "high": {"family": "sol", "reasoning_effort": "high"}}}})
        result = self.resolve("architect")
        self.assertEqual((result["model"], result["source"]), ("gpt-7-sol", "project-config"))

    def test_auto_selection_never_changes_parent_session(self):
        self.capabilities["models"]["gpt-10-sol"] = ["high", "medium"]
        result = self.resolve("implementer", execution="session")
        self.assertEqual((result["model"], result["reasoning_effort"]), ("gpt-6-astra", "xhigh"))

    def test_family_config_rejects_unknown_family_and_ambiguous_pin(self):
        for candidate in (
                {"family": "unknown", "reasoning_effort": "high"},
                {"family": "sol", "model": "gpt-6.1-sol", "reasoning_effort": "medium"}):
            with self.subTest(candidate=candidate):
                self.config({"codex": {"modelTiers": {"mid": candidate}}})
                with self.assertRaises(ValueError):
                    self.resolve("implementer")

    def test_shared_allowed_model_is_used_with_the_tier_effort(self):
        self.capabilities["models"] = {"gpt-6-astra": ["low", "medium"]}
        result = self.resolve("implementer")
        self.assertEqual((result["model"], result["reasoning_effort"]), ("gpt-6-astra", "low"))

    def test_other_allowed_fallback_is_deterministic_and_prefers_allowed_parent(self):
        self.capabilities["models"] = {"z-model": ["low"], "a-model": ["low"]}
        self.capabilities["parent_model"] = "z-model"
        self.assertEqual(self.resolve()["model"], "z-model")
        self.capabilities["parent_model"] = "unlisted-model"
        self.assertEqual(self.resolve()["model"], "a-model")

    def test_empty_allowlist_or_empty_effort_support_blocks_new_dispatch(self):
        for models in ({}, {"gpt-6-astra": []}):
            self.capabilities["models"] = models
            with self.assertRaisesRegex(ValueError, "허용 모델"):
                self.resolve()

    def test_unavailable_override_falls_back_to_a_model_supporting_the_effort(self):
        self.config({"codex": {"modelTiers": {
            "high": {"model": "unavailable-high", "reasoning_effort": "high"},
            "mid": {"model": "unavailable-mid", "reasoning_effort": "high"},
        }}})
        self.capabilities["models"] = {"shared-model": ["high"]}
        result = self.resolve("architect")
        self.assertEqual((result["model"], result["reasoning_effort"], result["source"]),
                         ("shared-model", "high", "fallback"))

    def test_unsupported_other_tier_does_not_block_current_dispatch(self):
        self.capabilities["models"] = {"gpt-6-astra": ["low"]}
        result = self.resolve("architect")
        self.assertEqual((result["model"], result["reasoning_effort"]), ("gpt-6-astra", "low"))

    def test_session_returns_parent_even_outside_child_allowlist_and_does_not_spawn(self):
        self.capabilities["models"] = {}
        self.capabilities["parent_model"] = "current-parent-only"
        result = self.resolve("implementer", execution="session")
        self.assertEqual((result["model"], result["reasoning_effort"], result["source"]),
                         ("current-parent-only", "xhigh", "parent-session"))
        self.assertEqual(result["tier"], "high")
        self.assertIn("부모 모델", result["reason"])
        self.assertIsNone(result["spawn_args"])
        self.assertIsNone(result["fork_turns"])

    def test_session_requires_actual_parent_model_and_effort(self):
        for field in ("parent_model", "parent_reasoning_effort"):
            for value in (None, "", ["high"]):
                caps = dict(self.capabilities, **{field: value})
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    self.resolve(execution="session", capabilities=caps)

    def test_spawn_arguments_keep_red_isolated_and_do_not_bind_harness_roles(self):
        result = self.resolve("red-writer")
        self.assertEqual(result["spawn_args"], {
            "model": "gpt-6-astra", "reasoning_effort": "low", "fork_turns": "none"})
        self.assertNotIn("agent_type", result)
        self.assertNotIn("agent_type", result["spawn_args"])

    def test_consumer_index_cannot_override_installed_role_tier(self):
        fake = self.project / policy.ROLE_INDEX
        fake.parent.mkdir(parents=True)
        fake.write_text('{"architect":{"tier":"mid"}}', encoding="utf-8")
        self.assertEqual(self.resolve("architect")["tier"], "high")

    def test_unknown_role_and_invalid_contract_values_fail(self):
        for kwargs in ({"role": "not-a-gx-role"}, {"execution": "other"}, {"cwd": self.project / "missing"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.resolve(**kwargs)
        # 없앤 옵션(파이프라인·프로파일·태스크 범위·수정 회차)은 더 받지 않는다.
        for kwargs in ({"pipeline": "gx-tdd"}, {"profile": "eco"}, {"scope": "task"}, {"fix_round": 4}):
            with self.subTest(removed=kwargs), self.assertRaises(TypeError):
                self.resolve(**kwargs)

    def test_invalid_capabilities_fail_without_guessing_permissions(self):
        for models in (None, [], {"gpt-6-astra": "high"}, {"gpt-6-astra": [None]},
                       {"gpt-6-astra": [""]}, {"": ["high"]}):
            with self.subTest(models=models), self.assertRaises(ValueError):
                self.resolve(capabilities={"models": models})

    def test_invalid_configuration_fails_instead_of_silently_using_defaults(self):
        for value in ([], {"codex": None}, {"codex": {"modelTiers": []}},
                      {"codex": {"modelTiers": {"typo": {}}}},
                      {"codex": {"modelTiers": {"mid": {"model": "x"}}}},
                      {"codex": {"modelTiers": {"high": {"model": "", "reasoning_effort": "high"}}}}):
            with self.subTest(value=value):
                self.config(value)
                with self.assertRaises(ValueError):
                    self.resolve()

    def cli(self, *extra, script=None):
        caps = self.project / "capabilities.json"
        caps.write_text(json.dumps(self.capabilities), encoding="utf-8")
        return subprocess.run([sys.executable, str(script or ROOT / "scripts/codex-model-policy.py"),
                               "--capabilities", str(caps), "--cwd", str(self.project),
                               "--pipeline", "gx-tdd", "--role", "implementer", *extra],
                              cwd=self.project, capture_output=True, text=True, encoding="utf-8")

    def test_cli_json_success_and_policy_failure_exit_two(self):
        result = self.cli()
        self.assertEqual(result.returncode, 0, result.stderr)
        installed = policy.read_object(ROOT / policy.ROLE_INDEX)["implementer"]["tier"]
        self.assertEqual(json.loads(result.stdout)["tier"], installed)
        self.capabilities["models"] = {}
        result = self.cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("error", json.loads(result.stdout))
        self.assertNotIn("Traceback", result.stderr)

    def stdin_cli(self, payload):
        return subprocess.run([sys.executable, str(ROOT / "scripts/codex-model-policy.py"),
                               "--capabilities", "-", "--cwd", str(self.project),
                               "--pipeline", "standalone", "--role", "architect"],
                              input=payload, cwd=self.project, capture_output=True,
                              text=True, encoding="utf-8")

    def test_stdin_capabilities_preserve_project_files_and_respect_profile_overrides(self):
        self.config({"modelProfile": "eco", "codex": {"modelTiers": {"high": {
            "model": "gpt-6-astra", "reasoning_effort": "high"}}}})
        before = {p.relative_to(self.project): p.read_bytes()
                  for p in self.project.rglob("*") if p.is_file()}
        result = self.stdin_cli(json.dumps(self.capabilities))
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertEqual(json.loads(result.stdout)["spawn_args"], {
            "fork_turns": "none", "model": "gpt-6-astra", "reasoning_effort": "high"})
        self.assertEqual(before, {p.relative_to(self.project): p.read_bytes()
                                 for p in self.project.rglob("*") if p.is_file()})

    def test_stdin_capabilities_validate_json_allowlist_and_effort_without_fallback_files(self):
        for payload in ('{broken', '[]', '{"models":{}}', '{"models":{"gpt-6-astra":["medium"]}}'):
            with self.subTest(payload=payload):
                result = self.stdin_cli(payload)
                self.assertEqual(result.returncode, 2)
                self.assertIn("error", json.loads(result.stdout))
                self.assertNotIn("No such file", result.stdout)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_cli_argument_errors_return_json_and_exit_two(self):
        for args in (("--execution", "wrong"), ("--pipeline", "gx-dev"), ("--profile", "eco"),
                     ("--scope", "task"), ("--fix-round", "4")):
            with self.subTest(args=args):
                result = self.cli(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("error", json.loads(result.stdout))

    def test_cli_pipeline_is_optional_and_only_kept_for_old_calls(self):
        caps = self.project / "capabilities.json"
        caps.write_text(json.dumps(self.capabilities), encoding="utf-8")
        result = subprocess.run([sys.executable, str(ROOT / "scripts/codex-model-policy.py"), "--capabilities",
                                 str(caps), "--cwd", str(self.project), "--role", "implementer"],
                                cwd=self.project, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout), json.loads(self.cli().stdout))

    def test_cli_relocated_install_uses_its_own_index(self):
        install = self.project / "installed-plugin"
        script = install / "scripts/codex-model-policy.py"
        script.parent.mkdir(parents=True)
        shutil.copyfile(ROOT / "scripts/codex-model-policy.py", script)
        index = install / policy.ROLE_INDEX
        index.parent.mkdir(parents=True)
        # 설치본의 역할은 모두 high라, 다른 티어(mid)를 적은 사본 index를 읽는지로 확인한다.
        index.write_text('{"implementer":{"tier":"mid"}}', encoding="utf-8")
        result = self.cli(script=script)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["tier"], "mid")
        for tier in ("unknown", None, [], {}):
            with self.subTest(tier=tier):
                index.write_text(json.dumps({"implementer": {"tier": tier}}), encoding="utf-8")
                result = self.cli(script=script)
                self.assertEqual(result.returncode, 2)
                self.assertIn("error", json.loads(result.stdout))

    def test_cli_invalid_config_and_missing_index_are_json_failures(self):
        path = self.config({})
        path.write_text("{invalid-json", encoding="utf-8")
        result = self.cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("error", json.loads(result.stdout))
        with self.assertRaises(OSError):
            self.resolve(plugin_root=self.project / "no-install")


if __name__ == "__main__":
    unittest.main()
