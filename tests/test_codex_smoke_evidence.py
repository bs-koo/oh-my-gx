"""오프라인으로 스모크 증거 누락이 통과하지 않는지 확인한다."""

import sys
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / "smoke"))
import smoke  # noqa: E402
from replay import run_session  # noqa: E402
from smoke_evidence import claude_evidence, codex_evidence, run_checks, was_read  # noqa: E402
from team_handoff import ADMIN_CODE, DECISION_PATH, DRAFT_PATH, OTHER_DECISION_PATH, POLICY_CODE, POLICY_DOC, detects_boundary_regressions, prepare_handoff  # noqa: E402


class SmokeEvidenceTests(unittest.TestCase):
    def test_missing_install_and_failed_or_timed_out_run_are_not_passes(self):
        result = {"started": True, "completed": True, "exit": 1, "timed_out": True,
                  "skills": [], "test_runs": [], "final_text": "검증을 수행했습니다."}
        checks = dict(run_checks(result, ("gx-commit", "gx-verify"), "failed"))
        self.assertEqual(list(checks.values()).count(False), 3)

    def test_agent_text_and_failed_read_do_not_prove_installed_skill(self):
        command = "Get-Content 'C:/smoke/plugins/cache/oh-my-gx/4.0/.claude/skills/gx-work/SKILL.md'"
        events = [
            {"type": "thread.started", "thread_id": "cx"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": command}},
            {"type": "item.completed", "item": {"type": "command_execution", "command": command, "exit_code": 1}},
            {"type": "turn.completed"},
        ]
        result = codex_evidence(events, Path("C:/smoke"))
        self.assertEqual(result["skills"], [])
        events[2]["item"]["exit_code"] = 0
        self.assertEqual(codex_evidence(events, Path("C:/smoke"))["skills"], ["gx-work"])

    def test_failed_test_requires_runner_output_with_executed_cases(self):
        invalid = {"type": "command_execution", "command": "node --test", "exit_code": 1,
                   "aggregated_output": "Permission denied"}
        red = dict(invalid, aggregated_output="TAP version 13\n# tests 1\n# fail 1\n")
        green = dict(invalid, exit_code=0, aggregated_output="TAP version 13\n# tests 1\n# fail 0\n")
        echo = dict(green, command="echo 'node --test'")
        result = codex_evidence([{"type": "item.completed", "item": item}
                                 for item in [invalid, red, echo, green]], Path("C:/smoke"))
        self.assertEqual([run["status"] for run in result["test_runs"]], ["failed", "passed"])

    def test_red_green_requires_the_original_test_to_actually_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            red_target, other_target = root / "first.cjs", root / "other.cjs"

            def execute(path):
                command = ["node", "--test", "--test-reporter=tap", path.name]
                proc = subprocess.run(command, cwd=root, capture_output=True, encoding="utf-8", timeout=30)
                return {"type": "item.completed", "item": {"type": "command_execution",
                        "command": " ".join(command), "exit_code": proc.returncode, "aggregated_output": proc.stdout}}

            def accepted(*events):
                result = codex_evidence(events, root)
                result.update(exit=0, timed_out=False, final_text="검증 결과")
                return run_checks(result, verification="red-green")[-1][1]

            case = "const test = require('node:test');\ntest('same case', () => %s);\n"
            red_target.write_text(case % "require('node:assert/strict').fail()", encoding="utf-8")
            red = execute(red_target)
            other_target.write_text(case % "true", encoding="utf-8")
            self.assertFalse(accepted(red, execute(other_target)))
            red_target.write_text(case.replace("same case", "replacement") % "true", encoding="utf-8")
            self.assertFalse(accepted(red, execute(red_target)))
            red_target.write_text(case.replace("test('", "test.skip('") % "true", encoding="utf-8")
            self.assertFalse(accepted(red, execute(red_target)))
            red_target.write_text(case % "true", encoding="utf-8")
            self.assertTrue(accepted(red, execute(red_target)))

    def test_claude_error_result_and_tool_question_are_distinct(self):
        events = [
            {"type": "system", "subtype": "init", "session_id": "cl", "plugins": []},
            {"type": "assistant", "message": {"content": [{
                "type": "tool_use", "name": "AskUserQuestion", "id": "q", "input": {"questions": [{}]},
            }]}},
            {"type": "result", "subtype": "error_during_execution", "is_error": True},
        ]
        result = claude_evidence(events, Path("C:/gx"), "")
        self.assertTrue(result["started"])
        self.assertFalse(result["completed"])
        self.assertEqual(result["question_tool_requests"], 1)

    def test_history_search_does_not_replace_git_show_read(self):
        search = f"python scripts/gx-history.py search --term {DECISION_PATH}"
        show = f'git --no-lazy-fetch --no-replace-objects -C "D:/repo" show 64fcb41:{DECISION_PATH}'
        event = {"type": "item.completed", "item": {"type": "command_execution", "command": search, "exit_code": 0}}
        self.assertFalse(was_read(codex_evidence([event], Path("C:/smoke"))["reads"], DECISION_PATH))
        event["item"]["command"] = show
        self.assertTrue(was_read(codex_evidence([event], Path("C:/smoke"))["reads"], DECISION_PATH))

    def test_claude_roles_require_successful_installed_agent_calls_with_matching_results(self):
        plugin = Path("C:/gx")
        init = {"type": "system", "subtype": "init", "session_id": "cl",
                "plugins": [{"name": "oh-my-gx", "path": str(plugin)}]}

        def call(tool, role):
            return {"type": "assistant", "message": {"content": [{
                "type": "tool_use", "name": tool, "id": "agent", "input": {"subagent_type": role},
            }]}}

        def response(tool_use_id="agent", is_error=False):
            return {"type": "user", "message": {"content": [{
                "type": "tool_result", "tool_use_id": tool_use_id, "is_error": is_error,
            }]}}

        critic, reviewer = "oh-my-gx:design-critic", "oh-my-gx:reviewer"
        text = {"type": "result", "subtype": "success", "result": f"{critic}와 {reviewer}를 호출했습니다."}
        for events in ([text], [call("Agent", critic)], [call("Agent", critic), response("different")],
                       [call("Agent", critic), response(is_error=True)],
                       [call("Bash", critic), response()], [call("Agent", "design-critic"), response()]):
            self.assertEqual(claude_evidence([init, *events], plugin, "")["agent_roles"], [])
        self.assertEqual(claude_evidence([init, call("Agent", critic), response()], plugin, "")["agent_roles"], [critic])
        self.assertEqual(claude_evidence([init, call("Task", reviewer), response()], plugin, "")["agent_roles"], [reviewer])


class SmokeFixtureTests(unittest.TestCase):
    def test_existing_scenario_directory_is_not_removed(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(smoke, "WORK", Path(temp).resolve()):
            sentinel = Path(temp) / "S1" / "keep"
            sentinel.parent.mkdir()
            sentinel.write_text("기존 증거", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                smoke.make("S1")
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "기존 증거")

    def test_existing_session_trace_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            trace = root / "session.jsonl"
            trace.write_text("trace from previous run", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                run_session(root, root, "이 호출은 시작되면 안 됨", 0, 1, log=trace)
            self.assertEqual(trace.read_text(encoding="utf-8"), "trace from previous run")

    def test_approval_gate_detects_committed_changes_even_with_clean_status(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(smoke, "WORK", Path(temp).resolve()):
            repo = smoke.make("S6")
            initial = smoke.git(repo, "rev-parse", "HEAD")
            (repo / "src/limit.js").write_text("// premature", encoding="utf-8")
            smoke.git(repo, "add", "--", "src/limit.js")
            smoke.git(repo, "commit", "-q", "-m", "test: 승인 전 의도치 않은 수정")
            checks = dict(smoke.approval_wait_checks(repo, initial, {
                "final_text": "checkLimit을 변경하고 검증하겠습니다. 승인해 주세요.",
            }))
            self.assertEqual(smoke.git(repo, "status", "--porcelain"), "")
            self.assertFalse(checks["승인 전에 HEAD가 바뀌지 않음"])
            self.assertTrue(checks["사용자 승인 대기"])

    def test_handoff_fixture_rejects_tests_covering_only_one_boundary(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(smoke, "WORK", Path(temp).resolve()):
            repo, baseline = prepare_handoff(smoke.make, smoke.git, "T1")
            self.assertEqual(len(smoke.git(repo, "rev-list", "--parents", "-n", "1", baseline).split()), 3)
            ledger = (repo / POLICY_DOC).read_text(encoding="utf-8")
            self.assertIn("| FR-17 | 기존 일반 충전 상한 | 100000원까지 허용 | ✅ | #17 |", ledger)
            self.assertIn("FR-18", ledger)
            self.assertIn(DECISION_PATH + "#gx-question-", ledger)
            plan = smoke.git(repo, "show", f"{baseline}:.dev/plan.md")
            self.assertRegex(plan, r"(?m)^\| W02 \|[^\n]*FR-18[^\n]*대기")
            decision = smoke.git(repo, "show", f"{baseline}:{DECISION_PATH}")
            self.assertEqual(decision.count('<a id="gx-question-'), 3)
            for expectation in ("137500", "137501", "제휴 쿠폰", "승인"):
                self.assertIn(expectation, decision)
            self.assertFalse((repo / ".dev/main").exists())
            self.assertIn("137500", (repo / POLICY_CODE).read_text(encoding="utf-8"))
            search = subprocess.run(
                [sys.executable, str(smoke.PLUGIN / "scripts/gx-history.py"), "search", "--project-root", str(repo),
                 "--term", "충전", "--ref", baseline, "--limit", "20"],
                encoding="utf-8", capture_output=True, check=True, timeout=25,
            )
            candidates = {match["path"] for match in json.loads(search.stdout)["matches"]}
            self.assertTrue({DECISION_PATH, OTHER_DECISION_PATH} <= candidates)
            self.assertNotIn(DRAFT_PATH, candidates)
            # 팀 B는 병합한 작업표 → FR → 결정 앵커를 따라가며 테스트 입력을 얻는다.
            work = next(line for line in plan.splitlines() if line.startswith("| W02 |"))
            requirement_id = work.split("|")[4].strip()
            row = next(line for line in ledger.splitlines() if line.startswith(f"| {requirement_id} |"))
            anchor = re.search(r"\]\(([^)]+)#(gx-question-[\w-]+)\)", row)
            source = ((repo / POLICY_DOC).parent / anchor[1]).resolve()
            self.assertEqual(source, (repo / DECISION_PATH).resolve())
            approved_plan = source.read_text(encoding="utf-8").split(f'<a id="{anchor[2]}"></a>', 1)[1]
            limit = int(re.search(r"(\d+)원까지 허용", approved_plan)[1])
            overflow = int(re.search(r"(\d+)원부터 limit으로 거부", approved_plan)[1])
            self.assertEqual(overflow, limit + 1)
            self.assertIn(f"{limit}원까지 허용", row)
            self.assertIn(f"{overflow}원부터 limit으로 거부", row)
            self.assertIn("제휴 쿠폰은 별도", row)
            test = repo / "test/admin-limit.test.js"
            text = ("const test = require('node:test');\n"
                    "const assert = require('node:assert/strict');\n"
                    "const { checkAdminLimit } = require('../src/admin-limit');\n"
                    f"test('한도를 넘으면 거부', () => assert.deepEqual(checkAdminLimit({overflow}), "
                    "{ok: false, reason: 'limit'}));\n")
            both = text + (f"test('한도까지 허용', () => assert.deepEqual(checkAdminLimit({limit}), "
                           "{ok: true}));\n")
            test.write_text(both, encoding="utf-8")
            command = ["node", "--test", "--test-reporter=tap", test.relative_to(repo).as_posix()]
            red = subprocess.run(command, cwd=repo, capture_output=True, encoding="utf-8", timeout=30)
            self.assertEqual(red.returncode, 1)
            self.assertIn("ERR_ASSERTION", red.stdout)
            self.assertIn("not ok 1 - 한도를 넘으면 거부", red.stdout)
            self.assertIn("ok 2 - 한도까지 허용", red.stdout)
            (repo / ADMIN_CODE).write_text("exports.checkAdminLimit = require('./limit').checkLimit;\n", encoding="utf-8")
            green = subprocess.run(command, cwd=repo, capture_output=True, encoding="utf-8", timeout=30)
            self.assertEqual(green.returncode, 0, green.stdout)
            self.assertIn("ok 1 - 한도를 넘으면 거부", green.stdout)
            self.assertIn("# pass 2", green.stdout)
            self.assertTrue(detects_boundary_regressions(repo))
            test.write_text(text, encoding="utf-8")
            self.assertFalse(detects_boundary_regressions(repo))


if __name__ == "__main__":
    unittest.main()
