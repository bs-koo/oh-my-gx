import json
import importlib.util
from types import SimpleNamespace
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class TestRunBudgetContractTests(unittest.TestCase):
    def test_same_run_evidence_replaces_legacy_baseline_marker_approximation(self):
        spec = importlib.util.spec_from_file_location("gx_test_evidence", ROOT / "scripts/gx-test-plan.py")
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(root), "-c", "user.email=test@example.invalid",
                            "-c", "user.name=Test", "commit", "--allow-empty", "-qm", "fixture"],
                           check=True, capture_output=True)
            config = root / "config.json"
            config.write_text("{}", encoding="utf-8")
            dev = root / ".dev"
            dev.mkdir()
            log = dev / "test.log"
            log.write_text("1 test passed", encoding="utf-8")
            entry = {"id": "test", "project": ".", "type": "node", "cwd": ".",
                     "kind": "test", "command": "node --test", "scope": ["a.test.js"]}
            plan = {"root": str(root), "fingerprint": helper.fingerprint(root),
                    "configPath": str(config), "configHash": helper.digest({}),
                    "runId": "current", "entries": [entry]}
            plan_path = dev / "plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            args = SimpleNamespace(cwd=root, plan=plan_path, proof=dev / "proof.json", action="record",
                                   exit_code=0, failures=0, tests=1, log=log, entry="test")
            self.assertTrue(helper.proof_action(args)["recorded"])
            args.action = "reuse"
            self.assertTrue(helper.proof_action(args)["reusable"])
            plan["runId"] = "other"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "matching successful evidence"):
                helper.proof_action(args)
            plan["runId"] = "current"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            log.write_text("changed log", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "log changed"):
                helper.proof_action(args)
            args.action = "record"
            args.tests = 0
            with self.assertRaisesRegex(ValueError, "zero/unconfirmed"):
                helper.proof_action(args)
            self.assertFalse(json.loads(args.proof.read_text(encoding="utf-8"))["passed"])


if __name__ == "__main__":
    unittest.main()
