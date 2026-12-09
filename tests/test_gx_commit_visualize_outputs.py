import importlib.util
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
COMMIT_INDEX = REPO / "scripts" / "gx-commit-index.py"


def _load_runtime():
    spec = importlib.util.spec_from_file_location("gx_commit_index", COMMIT_INDEX)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.RUNTIME


class CommitExcludesVisualizeOutputsTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("git"), "git not available on PATH")
    def test_documented_pathspecs_actually_unstage_the_outputs(self):
        """gx-commit-index.py의 제외 pathspec을 실제 저장소에서 실행한다 - 문자열 검사로는 매치 여부를 알 수 없다."""
        specs = [spec for spec in _load_runtime() if spec in (".dev/architecture", ".dev/*/visual/*")]
        self.assertEqual(len(specs), 2)
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)

            def git(*args):
                return subprocess.run(
                    ["git", "-c", "user.name=gx", "-c", "user.email=gx@example.com", "-c", "commit.gpgsign=false", *args],
                    cwd=root, check=True, capture_output=True, text=True,
                )

            git("init", "-q")
            git("commit", "-q", "--allow-empty", "-m", "init")
            for relative in (
                ".dev/architecture/domains/user.html",
                ".dev/architecture/assets/mermaid.min.js",
                ".dev/feat-x/visual/trace.html",
                ".dev/feat-x/visual/sub/trace.json",
                ".dev/feat-x/state.md",
                "src/App.java",
            ):
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x\n", encoding="utf-8")
            git("add", "-A")
            subprocess.run(["git", "reset", "-q", "--", *specs], cwd=root, check=False, capture_output=True)
            staged = git("diff", "--cached", "--name-only").stdout.split()
        self.assertEqual(sorted(staged), [".dev/feat-x/state.md", "src/App.java"])




if __name__ == "__main__":
    unittest.main()
