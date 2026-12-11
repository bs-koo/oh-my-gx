"""gx-work 전수조사(2026-11-09) helper 회귀 중 route·cancel·질문 기록에 남은 것: F06~F10·F12·F13·F15~F17·F30·F36과
독립 리뷰 지적."""

import base64
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import uuid

from codex_test_support import ROOT, load
from test_gx_work import configure


work = load("gx_work_audit", "scripts/gx-work.py")
gate = load("gx_work_audit_question", "scripts/codex-question.py")
SCRIPT = ROOT / "scripts" / "gx-work.py"
QUESTION = ROOT / "scripts" / "codex-question.py"


def sample_question():
    return {"id": "plan_approval", "header": "계획 확인", "question": "이 계획으로 진행할까요?",
            "options": [{"label": "승인", "description": "계획대로 구현합니다"},
                        {"label": "수정 요청", "description": "계획을 고친 뒤 다시 묻습니다"}]}


class Project(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="gx-work-audit-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        configure(self.root)

    def git(self, branch="feature/limit"):
        subprocess.run(["git", "init", "-b", branch, str(self.root)], check=True, capture_output=True)

    def state(self, slug="feature-limit", text=None, **fields):
        values = {"pipeline": "gx-tdd", "status": "in_progress", "phase": "implement",
                  "run-id": "old-run", "goal": "기존 목표", "stop-at": "commit"}
        values.update({key.replace("_", "-"): value for key, value in fields.items()})
        path = self.root / ".dev" / slug / "state.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        content = text if text is not None else "".join(f"{key}: {value}\n" for key, value in values.items())
        path.write_text(content, encoding="utf-8")
        return path

    def register(self, slug, **context):
        registration = {"phase": "plan", "questions": [sample_question()], **context}
        return gate.run("register", self.root, ".dev/" + slug, registration)[0]["question_set_id"]

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file() and ".git" not in p.relative_to(self.root).parts}

    def cli(self, script, *args):
        process = subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True, timeout=60)
        return process.returncode, process.stdout.decode("utf-8"), process.stderr.decode("utf-8")


class F06GitStateTests(Project):
    def test_detached_head_is_a_readonly_result(self):
        self.git()
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "--allow-empty", "-m", "init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.root), "checkout", "--detach"], check=True, capture_output=True)
        before = self.snapshot()
        for intent in ("implement", "resume"):
            with self.subTest(intent=intent):
                result = work.route(self.root, intent, goal="새 기능")
                self.assertEqual(result["action"], "detached-head")
        self.assertEqual(self.snapshot(), before)

    def test_git_failure_other_than_not_a_repository_is_an_error(self):
        failure = subprocess.CompletedProcess(["git"], 128, "", "fatal: detected dubious ownership in repository at 'X'\n")
        with mock.patch.object(work.subprocess, "run", return_value=failure):
            with self.assertRaises(ValueError) as caught:
                work.route(self.root, "implement")
        self.assertIn("dubious ownership", str(caught.exception))
        self.assertIn("--git-safe-directory", str(caught.exception))

    def test_safe_directory_is_per_command_and_only_for_the_confirmed_root(self):
        self.git()
        calls, real = [], subprocess.run

        def spy(command, *args, **kwargs):
            calls.append(list(command))
            return real(command, *args, **kwargs)

        with mock.patch.object(work.subprocess, "run", side_effect=spy):
            self.assertEqual(work.route(self.root, "implement", git_safe_directory=self.root)["action"], "implement")
        git_calls = [command for command in calls if command[0] == "git"]
        self.assertTrue(git_calls)
        for command in git_calls:
            self.assertEqual(command[1:3], ["-c", f"safe.directory={self.root.as_posix()}"])
        with self.assertRaises(ValueError):
            work.route(self.root, "implement", git_safe_directory=self.root.parent)

    def test_cli_route_errors_are_json(self):
        code, out, err = self.cli(SCRIPT, "route", "--project-root", self.root / "missing", "--intent", "implement")
        self.assertEqual((code, err), (2, ""))
        self.assertIn("project-root", json.loads(out)["error"])


class F07PendingOwnershipTests(Project):
    def pending(self, slug="feature-limit"):
        path = self.root / ".dev" / slug / "pending-question.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": 1, "question_set_id": str(uuid.uuid4()), "phase": "design",
                                    "questions": [sample_question()]}, ensure_ascii=False), encoding="utf-8")
        return path

    def test_completed_run_pending_is_only_reported_as_stale(self):
        self.git()
        self.state(status="completed")
        pending = self.pending()
        for intent, action in (("implement", "implement"), ("resume", "no-active-run")):
            with self.subTest(intent=intent):
                result = work.route(self.root, intent, goal="새 기능")
                self.assertEqual(result["action"], action)
                self.assertEqual(result["stale-pending-file"], str(pending))
                self.assertIsNone(result["run-id"])
                self.assertNotIn("pending-goal", result)

    def test_legacy_dev_pending_does_not_preempt_migration(self):
        self.git()
        self.state(pipeline="gx-dev")
        self.pending()
        for intent in ("implement", "resume"):
            with self.subTest(intent=intent):
                result = work.route(self.root, intent)
                self.assertEqual(result["action"], "migration-required")
    def test_active_tdd_pending_waits_with_run_identity(self):
        self.git()
        self.state()
        self.pending()
        result = work.route(self.root, "resume")
        self.assertEqual(result["action"], "awaiting-decision")
        self.assertEqual((result["pending-run-id"], result["pending-goal"], result["pending-phase"]),
                         ("old-run", "기존 목표", "design"))


class F08ScopeBeforeEndpointTests(Project):
    def test_different_goal_and_endpoint_is_a_scope_review(self):
        self.git()
        self.state()
        result = work.route(self.root, "implement", stop_at="pr", goal="새 정산 보고서")
        self.assertEqual(result["action"], "scope-review-required")
        self.assertEqual((result["stop-at"], result["requested-stop-at"]), ("commit", "pr"))

    def test_endpoint_change_on_resume_is_reported_without_expanding(self):
        self.git()
        self.state()
        result = work.route(self.root, "resume", stop_at="pr")
        self.assertEqual(result["action"], "resume")
        self.assertEqual((result["stop-at"], result["requested-stop-at"]), ("commit", "pr"))
        self.assertTrue(result["stop-at-change-required"])
        self.assertNotIn("stop-at-change-required", work.route(self.root, "resume", stop_at="commit"))

    def test_every_route_result_keeps_requested_endpoint(self):
        self.git()
        for intent, stop_at in (("implement", "pr"), ("implement", None), ("resume", None), ("resume", "commit")):
            with self.subTest(intent=intent, stop_at=stop_at):
                self.assertEqual(work.route(self.root, intent, stop_at=stop_at)["requested-stop-at"], stop_at)
        self.state(pipeline="gx-dev")
        self.assertEqual(work.route(self.root, "implement", stop_at="pr")["requested-stop-at"], "pr")
        self.assertEqual(work.route(self.root, "implement", stop_at="verify", goal="랄프로 개발해줘")["requested-stop-at"],
                         "verify")


class F09RetiredRequestTests(Project):
    def test_paths_filenames_and_management_requests_are_not_execution(self):
        for goal in ("scripts/gx-ralph.sh 파일 삭제해줘", "gx-ralph.sh 지워줘",
                     ".claude/skills/gx-ralph-iterate/SKILL.md 정리해줘", "`/gx-ralph` 스킬 파일 지워줘",
                     "--ralph 옵션 지워줘", "--ralph가 뭐야?", "--ralph는 왜 없어졌어",
                     "--ralph에서 TDD로 전환해줘", "gx-ralph에서 일반 TDD로 전환할 방법 알려줘",
                     "랄프로 진행하던 작업을 TDD로 전환해줘", "for 루프 돌려서 합계를 구하는 함수 구현해줘"):
            with self.subTest(goal=goal):
                self.assertEqual(work.route(self.root, "implement", goal=goal)["action"], "implement")

    def test_explicit_execution_is_still_blocked(self):
        for goal in ("랄프로 개발해줘", "루프 돌려", "랄프 루프 돌려줘", "/gx-ralph", "--ralph 결제 기능 구현",
                     "문서를 정리해줘. 그리고 랄프로 개발해줘", "gx-ralph.sh 지우고 랄프로 개발해줘",
                     "랄프로 전환해서 개발해줘"):
            with self.subTest(goal=goal):
                self.assertEqual(work.route(self.root, "implement", goal=goal)["action"], "unsupported-request")


class F10EncodingTests(Project):
    def svn(self, config=b'{"vcs": "svn"}'):
        path = self.root / ".claude" / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(config)

    def svn_state(self, slug):
        return self.state(slug, run_id=f"{slug}-run", goal=slug)

    def test_bom_and_multiline_pointer_still_finds_the_lock(self):
        self.svn()
        self.svn_state("alpha")
        lock = self.root / ".dev/beta/ralph.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("runner", encoding="utf-8")
        (self.root / ".dev/.active").write_bytes("\ufeffbeta\r\nalpha\n".encode("utf-8"))
        self.assertEqual(work.route(self.root, "implement")["action"], "loop-active")

    def test_unsafe_pointer_falls_back_to_trunk_like_the_capture_hook(self):
        self.svn()
        self.svn_state("trunk")
        for pointer in ("../alpha", "a b", "beta."):
            with self.subTest(pointer=pointer):
                (self.root / ".dev/.active").write_text(pointer, encoding="utf-8")
                self.assertEqual(work.route(self.root, "resume")["run-id"], "trunk-run")

    def test_bom_config_keeps_svn_mode(self):
        self.svn(b'\xef\xbb\xbf{"vcs": "svn"}')
        self.svn_state("beta")
        (self.root / ".dev/.active").write_text("beta", encoding="utf-8")
        self.assertEqual(work.route(self.root, "resume")["run-id"], "beta-run")

    def test_bom_state_is_parsed(self):
        self.git()
        path = self.state()
        path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
        result = work.route(self.root, "resume")
        self.assertEqual((result["action"], result["existing-pipeline"], result["run-id"]),
                         ("resume", "gx-tdd", "old-run"))

    def test_utf16_inputs_are_rejected_with_a_clear_message(self):
        self.git()
        path = self.state()
        path.write_bytes(path.read_text(encoding="utf-8").encode("utf-16"))
        with self.assertRaises(ValueError) as caught:
            work.route(self.root, "resume")
        self.assertIn("UTF-8", str(caught.exception))
        code, out, err = self.cli(SCRIPT, "route", "--project-root", self.root, "--intent", "resume")
        self.assertEqual((code, err), (2, ""))
        self.assertIn("UTF-8", json.loads(out)["error"])


class F12DuplicateKeyTests(Project):
    def test_duplicate_json_keys_are_rejected(self):
        self.git()
        pending = self.root / ".dev/feature-limit/pending-question.json"
        pending.parent.mkdir(parents=True)
        pending.write_text('{"phase": "plan", "phase": "design"}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "중복"):
            work.route(self.root, "implement", goal="새 기능")
        code, out, err = self.cli(SCRIPT, "route", "--project-root", self.root, "--intent", "implement")
        self.assertEqual((code, err), (2, ""))
        self.assertIn("중복", json.loads(out)["error"])


class F13StateParsingTests(Project):
    def test_comments_quotes_and_block_list_flags(self):
        self.git()
        base = ("pipeline: gx-tdd  # 파이프라인\nstatus: \"in_progress\"\nrun-id: 'old-run'\n"
                "goal: \"기존 # 목표\"\nstop-at: commit # 종료점\nflags:\n  - --isolated\n")
        self.state(text=base)
        result = work.route(self.root, "resume")
        self.assertEqual((result["action"], result["run-id"], result["goal"], result["stop-at"]),
                         ("resume", "old-run", "기존 # 목표", "commit"))
        self.state(text=base + "  - --ralph\n")
        self.assertEqual(work.route(self.root, "resume")["action"], "migration-required")

    def test_lines_after_the_first_yaml_block_are_ignored(self):
        self.git()
        fields = "pipeline: gx-tdd\nstatus: in_progress\nrun-id: old-run\ngoal: 기존 목표\nstop-at: commit\n"
        for text in (fields + "---\nstatus: completed\npipeline: gx-dev\n",
                     "---\n" + fields + "---\n# 메모\nstatus: completed\n",
                     fields + "steps:\n  implement:\n    - status: completed\n"):
            with self.subTest(text=text):
                self.state(text=text)
                self.assertEqual(work.route(self.root, "resume")["action"], "resume")

    def test_invalid_or_empty_saved_endpoint_is_an_error(self):
        self.git()
        for value in ("", "everything", "PR"):
            with self.subTest(value=value):
                self.state(stop_at=value)
                with self.assertRaises(ValueError) as caught:
                    work.route(self.root, "resume")
                for needle in ("stop-at", "verify"):
                    self.assertIn(needle, str(caught.exception))
        # v3 계획 전용 실행이 남긴 읽기 전용 종료점은 저장된 기록에서만 그대로 읽는다(요청 값으로는 받지 않는다).
        self.state(stop_at="plan")
        self.assertEqual(work.route(self.root, "resume")["stop-at"], "plan")
        with self.assertRaises(ValueError):
            work.route(self.root, "resume", stop_at="plan")


class F15CliJsonTests(Project):
    def test_argument_errors_are_json_on_stdout(self):
        for args in (("handoff",), ("route", "--project-root", self.root), ("unknown",),
                     ("route", "--project-root", self.root, "--intent", "bogus")):
            with self.subTest(args=args):
                code, out, err = self.cli(SCRIPT, *args)
                self.assertEqual((code, err), (2, ""))
                self.assertIn("error", json.loads(out))

    def test_deeply_nested_json_is_reported_without_traceback(self):
        self.git()
        depth = 100000
        pending = self.root / ".dev/feature-limit/pending-question.json"
        pending.parent.mkdir(parents=True)
        pending.write_bytes(('{"phase": "plan", "questions": ' + "[" * depth + "]" * depth + "}").encode("utf-8"))
        code, out, err = self.cli(SCRIPT, "route", "--project-root", self.root, "--intent", "implement")
        self.assertEqual((code, err), (2, ""))
        self.assertIn("중첩", json.loads(out)["error"])


class F16ProjectRootTests(Project):
    def test_git_subdirectory_is_normalized_to_the_toplevel(self):
        self.git()
        self.state()
        subdirectory = self.root / "src" / "pkg"
        subdirectory.mkdir(parents=True)
        result = work.route(subdirectory, "resume")
        self.assertEqual((result["action"], result["run-id"]), ("resume", "old-run"))
        self.assertEqual(result["project-root"], str(self.root))
        self.assertEqual(result["requested-project-root"], str(subdirectory))
        self.assertNotIn("requested-project-root", work.route(self.root, "resume"))

    def test_svn_working_copy_without_config_is_recognized(self):
        (self.root / ".svn").mkdir()
        self.state("beta", run_id="beta-run")
        (self.root / ".dev/.active").write_text("beta\n", encoding="utf-8")
        subdirectory = self.root / "module"
        subdirectory.mkdir()
        for start in (self.root, subdirectory):
            with self.subTest(start=start):
                self.assertEqual(work.route(start, "resume")["run-id"], "beta-run")


class F17PendingLifecycleTests(Project):
    def test_stateless_pending_reports_goal_run_and_phase(self):
        self.git()
        identifier = self.register("feature-limit", goal="결제 한도 구현", run_id="run-1")
        result = work.route(self.root, "implement", goal="다른 기능")
        self.assertEqual(result["action"], "awaiting-decision")
        self.assertEqual((result["pending-goal"], result["pending-run-id"], result["pending-phase"]),
                         ("결제 한도 구현", "run-1", "plan"))
        self.assertEqual(result["pending-question-set-id"], identifier)

    def test_register_keeps_work_identity_and_rejects_other_work(self):
        first = self.register("run-1", goal="결제 한도 구현", run_id="run-1")
        self.assertEqual(self.register("run-1", goal="결제 한도 구현", run_id="run-1"), first)
        for context in ({"goal": "다른 기능", "run_id": "run-1"}, {}):
            with self.subTest(context=context), self.assertRaises(ValueError):
                self.register("run-1", **context)
        with self.assertRaises(ValueError):
            self.register("run-2", goal="기능", run_id="a b")

    def test_discard_archives_records_and_releases(self):
        self.git()
        identifier = self.register("feature-limit", goal="결제 한도 구현", run_id="run-1")
        result, code = gate.run("discard", self.root, ".dev/feature-limit", reason="u7: 폐기하고 새 작업")
        self.assertEqual((code, result["status"], result["question_set_id"]), (0, "discarded", identifier))
        directory = self.root / ".dev/feature-limit"
        self.assertFalse((directory / gate.PENDING).exists())
        archives = list(directory.glob("discarded-question-*.json"))
        self.assertEqual(len(archives), 1)
        archived = json.loads(archives[0].read_text(encoding="utf-8"))
        self.assertEqual((archived["question"]["question_set_id"], archived["reason"]),
                         (identifier, "u7: 폐기하고 새 작업"))
        record = (directory / "decisions.md").read_text(encoding="utf-8")
        self.assertIn("u7: 폐기하고 새 작업", record)
        self.assertIn(f"<!-- gx-question-discarded:{identifier} -->", record)
        self.assertNotIn(f"<!-- gx-question:{identifier}:", record)
        self.assertNotIn("**A.**", record)
        self.assertEqual(gate.run("status", self.root, ".dev/feature-limit"), ({"status": "clear"}, 0))
        self.assertEqual(work.route(self.root, "implement", goal="새 기능")["action"], "implement")

    def test_discard_requires_reason_pending_and_free_lock(self):
        with self.assertRaises(ValueError):
            gate.run("discard", self.root, ".dev/run-1", reason="u7: 폐기")
        self.register("run-1")
        for reason in (None, " "):
            with self.subTest(reason=reason), self.assertRaises(ValueError):
                gate.run("discard", self.root, ".dev/run-1", reason=reason)
        (self.root / ".dev/run-1/.question-lock").write_text("123", encoding="utf-8")
        with self.assertRaises((ValueError, OSError)):
            gate.run("discard", self.root, ".dev/run-1", reason="u7: 폐기")
        self.assertTrue((self.root / ".dev/run-1" / gate.PENDING).exists())

    def test_discard_retry_after_partial_failure_keeps_one_archive_and_record(self):
        self.register("run-1")
        with mock.patch.object(gate, "atomic_text", side_effect=OSError("storage failure")):
            with self.assertRaises(OSError):
                gate.run("discard", self.root, ".dev/run-1", reason="u7: 폐기")
        self.assertTrue((self.root / ".dev/run-1" / gate.PENDING).exists())
        gate.run("discard", self.root, ".dev/run-1", reason="u7: 폐기")
        directory = self.root / ".dev/run-1"
        self.assertEqual(len(list(directory.glob("discarded-question-*.json"))), 1)
        self.assertEqual((directory / "decisions.md").read_text(encoding="utf-8").count("gx-question-discarded"), 1)

    def test_cli_discard_exit_codes(self):
        self.register("run-1")
        base = ("discard", "--cwd", self.root, "--dev-dir", ".dev/run-1")
        code, out, err = self.cli(QUESTION, *base)
        self.assertEqual(code, 2)
        self.assertEqual(json.loads(out)["status"], "blocked")
        code, out, err = self.cli(QUESTION, *base, "--reason", "u7: 폐기하고 새 작업")
        self.assertEqual((code, json.loads(out)["status"]), (0, "discarded"))
        code, out, err = self.cli(QUESTION, *base, "--reason", "u7: 다시")
        self.assertEqual(code, 2)


class F30ErrorMessageTests(Project):
    def test_errors_name_field_value_and_expected_format(self):
        for kwargs, needles in (({"intent": "status"}, ("intent", "status", "implement")),
                                ({"intent": "implement", "stop_at": "ship"}, ("stop-at", "ship", "verify"))):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError) as caught:
                work.route(self.root, **kwargs)
            for needle in needles:
                self.assertIn(needle, str(caught.exception))


class F13StateLayoutTests(Project):
    """리뷰 High: state.md가 펜스·제목·본문 뒤 YAML이어도 훅과 같은 실행을 본다."""

    BODY = "pipeline: gx-tdd\nstatus: in_progress\nphase: implement\nrun-id: old-run\ngoal: 기존 목표\nstop-at: commit\n"
    LAYOUTS = {
        "fenced": "```yaml\n" + BODY + "```\n\n본문 설명\n",
        "heading+frontmatter": "# 작업 상태\n\n---\n" + BODY + "---\n\n본문\n",
        "heading+fenced": "# 작업 상태\n\n```yaml\n" + BODY + "```\n",
        "yaml-after-body": "# 진행 기록\n\n작업 메모를 먼저 적었다.\n\n" + BODY,
    }

    def test_route_sees_in_progress_run_in_every_layout(self):
        self.git()
        for name, text in self.LAYOUTS.items():
            with self.subTest(layout=name):
                self.state(text=text)
                self.assertEqual(work.route(self.root, "resume")["action"], "resume")
                other = work.route(self.root, "implement", goal="전혀 다른 목표")
                self.assertEqual(other["action"], "scope-review-required")

    def test_structured_block_value_is_not_overridden_by_body(self):
        self.git()
        self.state(text="```yaml\n" + self.BODY + "```\n\nstatus: completed 처리 예정\n")
        self.assertEqual(work.route(self.root, "resume")["action"], "resume")


class F36LegacyExitTests(Project):
    def test_legacy_results_explain_how_to_start_a_new_scope(self):
        self.git()
        for pipeline, locked, action in (("gx-dev", False, "migration-required"),
                                         ("gx-ralph", False, "migration-required"),
                                         ("gx-ralph", True, "loop-active")):
            with self.subTest(pipeline=pipeline, locked=locked):
                path = self.state(pipeline=pipeline)
                if locked:
                    path.with_name("ralph.lock").write_text("runner", encoding="utf-8")
                result = work.route(self.root, "implement", goal="새 기능")
                self.assertEqual(result["action"], action)
                for needle in ("새 브랜치", "워크트리", "/oh-my-gx:gx-work", "새 범위", "--slug", ".dev/.active"):
                    self.assertIn(needle, result["reason"])
                # v4: 이유를 보여 주고 멈춘다. 워크트리는 사용자가 만들고 gx-work가 대신 만들지 않는다.
                self.assertNotIn("gx-work가", result["reason"])


class F36SvnSlugEscapeTests(Project):
    """SVN은 .dev/.active가 구버전 slug를 가리켜도 새 slug를 명시하면 그 slug만 검사한다."""

    def setUp(self):
        super().setUp()
        configure(self.root, vcs="svn")
        self.state("legacy", pipeline="gx-dev", run_id="legacy-run")
        (self.root / ".dev/.active").write_text("legacy\n", encoding="utf-8")

    def test_pointer_to_legacy_run_blocks_only_without_an_explicit_slug(self):
        before = self.snapshot()
        self.assertEqual(work.route(self.root, "implement", goal="새 결제")["action"], "migration-required")
        result = work.route(self.root, "implement", goal="새 결제", slug="new-pay")
        self.assertEqual((result["action"], result["requested-slug"], result["state-file"]),
                         ("implement", "new-pay", None))
        self.assertEqual(self.snapshot(), before)

    def test_explicit_slug_applies_every_guard_to_that_slug(self):
        lock = self.root / ".dev/new-pay/ralph.lock"
        lock.parent.mkdir(parents=True)
        lock.write_text("runner", encoding="utf-8")
        self.assertEqual(work.route(self.root, "implement", slug="new-pay")["action"], "loop-active")
        lock.unlink()
        self.state("new-pay", run_id="new-run", goal="새 결제")
        result = work.route(self.root, "resume", slug="new-pay")
        self.assertEqual((result["action"], result["run-id"]), ("resume", "new-run"))
        self.assertEqual(work.route(self.root, "implement", goal="다른 기능", slug="new-pay")["action"],
                         "scope-review-required")

    def test_explicit_slug_skips_candidate_selection(self):
        (self.root / ".dev/.active").unlink()
        self.state("alpha", run_id="alpha-run")
        self.assertEqual(work.route(self.root, "implement")["action"], "resume-selection-required")
        self.assertEqual(work.route(self.root, "implement", slug="beta")["action"], "implement")

    def test_slug_must_be_safe_and_svn_only(self):
        for slug in ("../legacy", "a b", "beta.", ".", "a/b"):
            with self.subTest(slug=slug), self.assertRaises(ValueError) as caught:
                work.route(self.root, "implement", slug=slug)
            self.assertIn("slug", str(caught.exception))
        (self.root / ".claude/config.json").unlink()
        self.git()
        with self.assertRaisesRegex(ValueError, "SVN"):
            work.route(self.root, "implement", slug="new-pay")

    def test_cli_accepts_slug(self):
        code, out, err = self.cli(SCRIPT, "route", "--project-root", self.root, "--intent", "implement",
                                  "--goal", "새 결제", "--slug", "new-pay")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(json.loads(out)["action"], "implement")


class ReviewRouteOrderTests(Project):
    """독립 리뷰 7·8: 미응답 질문이 state 오류보다 먼저이고, detached HEAD는 결과에 표시한다."""

    def test_pending_question_is_reported_before_an_invalid_saved_endpoint(self):
        self.git()
        self.state(stop_at="everything")
        self.register("feature-limit")
        self.assertEqual(work.route(self.root, "resume")["action"], "awaiting-decision")

    def test_results_mark_detached_head_only_while_detached(self):
        self.git()
        subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                        "commit", "--allow-empty", "-m", "init"], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.root), "checkout", "--detach"], check=True, capture_output=True)
        for intent in ("implement", "resume"):
            with self.subTest(intent=intent):
                self.assertTrue(work.route(self.root, intent)["detached-head"])
        subprocess.run(["git", "-C", str(self.root), "checkout", "-q", "feature/limit"], check=True, capture_output=True)
        self.assertNotIn("detached-head", work.route(self.root, "resume"))


class ReviewMalformedPendingDiscardTests(Project):
    """독립 리뷰 6: 형식이 깨진 pending도 실제 결정으로 원문을 보관한 뒤 해제한다."""

    def test_malformed_pending_is_archived_byte_for_byte_and_released(self):
        directory = self.root / ".dev/run-1"
        directory.mkdir(parents=True)
        raw = b'{"version": 1, "questions": [\xff broken'
        (directory / gate.PENDING).write_bytes(raw)
        result, code = gate.run("discard", self.root, ".dev/run-1", reason="u7: 깨진 질문 폐기")
        self.assertEqual((code, result["status"], result["malformed"]), (0, "discarded", True))
        self.assertFalse((directory / gate.PENDING).exists())
        archives = list(directory.glob("discarded-question-*.json"))
        self.assertEqual(len(archives), 1)
        archived = json.loads(archives[0].read_text(encoding="utf-8"))
        self.assertEqual(base64.b64decode(archived["raw-base64"]), raw)
        self.assertEqual(archived["reason"], "u7: 깨진 질문 폐기")
        record = (directory / "decisions.md").read_text(encoding="utf-8")
        self.assertIn(f"<!-- gx-question-discarded:raw-sha256:{hashlib.sha256(raw).hexdigest()} -->", record)
        self.assertIn("u7: 깨진 질문 폐기", record)
        self.assertEqual(gate.run("status", self.root, ".dev/run-1"), ({"status": "clear"}, 0))

    def test_malformed_pending_retry_after_failure_keeps_one_archive(self):
        directory = self.root / ".dev/run-1"
        directory.mkdir(parents=True)
        (directory / gate.PENDING).write_text('{"version": 1}', encoding="utf-8")
        with mock.patch.object(gate, "atomic_text", side_effect=OSError("storage failure")):
            with self.assertRaises(OSError):
                gate.run("discard", self.root, ".dev/run-1", reason="u7: 폐기")
        self.assertTrue((directory / gate.PENDING).exists())
        gate.run("discard", self.root, ".dev/run-1", reason="u7: 폐기")
        self.assertEqual(len(list(directory.glob("discarded-question-*.json"))), 1)
        self.assertEqual((directory / "decisions.md").read_text(encoding="utf-8").count("gx-question-discarded"), 1)


if __name__ == "__main__":
    unittest.main()
