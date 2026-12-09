import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("gx_history_state", ROOT / "scripts/gx-history.py")
HISTORY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(HISTORY)


class StateHistoryTests(unittest.TestCase):
    def test_exact_commit_path_exposes_only_relevant_decision(self):
        path = ".dev/feat-limit/state.md"
        revision = "a" * 40
        oid = "b" * 40
        body = (
            "pipeline: gx-tdd\n"
            "goal: 충전 한도 검토\n"
            "verify-status: passed\n"
            "## 결정 기록\n"
            "- 충전 한도는 100원까지 승인했다.\n"
            "## 실행 기록\n"
            "- 충전 한도 위험 수용 실험. 현재 승인 아님.\n"
        ).encode("utf-8")
        def git(root, *args, input_bytes=None):
            return {
                "rev-parse": lambda: (str(ROOT) if "--show-toplevel" in args else revision).encode(),
                "ls-tree": lambda: f"100644 blob {oid} {len(body)}\t{path}\0".encode(),
                "cat-file": lambda: f"{oid} blob {len(body)}\n".encode() + body + b"\n",
            }[args[0]]()

        with patch.object(HISTORY, "git", side_effect=git) as git_call, \
                patch.object(HISTORY, "contributor", return_value={"role": "Git only"}):
            result = HISTORY.search(ROOT, ["충전 한도"], ref=revision, state_path=path)
        trees = [call.args for call in git_call.call_args_list if call.args[1] == "ls-tree"]
        self.assertEqual([call[-1] for call in trees], [path])
        self.assertEqual(len(result["matches"]), 1)
        decision = result["matches"][0]
        self.assertEqual(decision["line"], 5)
        self.assertEqual(decision["line_end"], 5)
        self.assertIn("100원", decision["excerpt"])
        self.assertNotIn("verify-status", decision["excerpt"])
        self.assertNotIn("위험 수용", decision["excerpt"])
        self.assertEqual(decision["approval"], "unknown")
        self.assertEqual(decision["current_validity"], "unknown")

    def test_fallback_rejects_noncanonical_paths_before_git(self):
        for path in (".dev", ".dev/../state.md", ".dev/one/../../state.md", ".dev/one/decisions.md"):
            with self.subTest(path=path), patch.object(HISTORY, "git") as git:
                with self.assertRaises(HISTORY.HistoryError):
                    HISTORY.search(ROOT, ["W07"], state_path=path)
                git.assert_not_called()


if __name__ == "__main__":
    unittest.main()
