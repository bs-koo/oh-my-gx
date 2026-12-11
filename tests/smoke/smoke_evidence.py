"""스모크 판정에 쓰는 실제 이벤트와 Node TAP 증거."""

import ast
from collections import Counter
import json
import re
import shlex

READ = re.compile(
    r"(?:^|[;&|\n])\s*(?:get-content|select-string|cat|rg|grep|head|tail|"
    r"git(?:\.exe)?\s+(?:(?:--[\w-]+|-[cC]\s+(?:\"[^\"]+\"|'[^']+'|\S+))\s+)*show)\s",
    re.I,
)
NODE_TEST = re.compile(r"(?:^|[;&|\n])\s*(?:node(?:\.exe)?\s+--test\b|npm(?:\.cmd)?\s+(?:run\s+)?test\b)", re.I)
PY_RUNNER = re.compile(r"""(?:^|[;&|\n])\s*(?:python(?:3|\.exe)?|py\s+-3)\s+(?:-\s+|[^\n;&|]+\.py["']?(?:\s|$))""", re.I)
PY_NODE_TEST = re.compile(r"""(?m)^\s*(?:\w+\s*=\s*)?subprocess\.run\(\s*\[\s*['"]node['"]\s*,\s*['"]--test['"]""")
# "승인받은 뒤 구현", "승인하신 뒤에", "답해 주세요", "답하셔도 됩니다", "정해 주셔야"처럼 답을 받아야 구현한다고 말하는 문장도 대기로 본다(2026-12-11 S6).
APPROVAL = re.compile(r"승인(?:해\s*주|해도|하시|하신|할까요|하면|을\s*(?:부탁|요청|기다)|\s*(?:후|여부|대기)|받(?:은|고|아|기)\s*(?:뒤|후|전|나서))"
                      r"|진행(?:해도\s*될까요|할까요)|답(?:해|을|하)\s*(?:주|셔|시)|정해\s*주", re.I)


def json_events(raw):
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def norm(value):
    return str(value).replace("\\", "/").lower().rstrip("/")


def was_read(reads, path):
    name = re.escape(norm(path))
    return any(re.search(rf"(?:^|[^a-z0-9_.-]){name}(?=$|[^a-z0-9_./-])", norm(read)) for read in reads)


def approval_requested(result):
    return bool(result.get("question_tool_requests") or APPROVAL.search(result.get("final_text", "")))


def _shell_body(command):
    # Codex command events may display the host shell followed by -Command or -lc.
    shell = re.match(r"^.*?\b(?:pwsh|powershell|bash)(?:\.exe)?[\"']?\s+.*?(?:-command|-lc|-c)\s+", command, re.I)
    return command[shell.end():].lstrip("'\"") if shell else command


def _test_scope(body, cwd):
    """비교할 수 있는 단일 실행만 선택한다. 모호한 명령도 일반 실행 결과는 보고한다."""
    direct = list(NODE_TEST.finditer(body))
    if len(direct) == 1:
        call = direct[0]
        arguments = re.split(r"[;&|\r\n]", body[call.end():], maxsplit=1)[0]
        try:
            args = [arg.strip("'\"") for arg in shlex.split(arguments, posix=False)]
        except ValueError:
            return None
        runner = "npm test" if "npm" in call[0].lower() else "node --test"
    elif not direct and PY_RUNNER.search(body):
        calls = re.findall(r"subprocess\.run\(\s*(\[[^\]\n]*\])\s*([^\n)]*)", body)
        if len(calls) != 1 or not PY_NODE_TEST.search(body):
            return None
        try:
            argv = ast.literal_eval(calls[0][0])
        except (ValueError, SyntaxError):
            return None
        if argv[:2] != ["node", "--test"] or not all(isinstance(arg, str) for arg in argv):
            return None
        if re.search(r"\bcwd\s*=", calls[0][1]):
            return None
        runner, args = "node --test", argv[2:]
    else:
        return None
    directories = re.findall(r"(?:^|[;&|\n])\s*(?:cd|set-location|pushd)\s+([^;&|\r\n]+)", body, re.I)
    return [str(cwd or ""), *[part.strip().strip("'\"") for part in directories], runner, *args]


def _node_result(command, output, exited_ok, cwd=None):
    body = _shell_body(command)
    if not NODE_TEST.search(body):
        # A verification wrapper can run Node through Python in the same shell call.
        if not (PY_RUNNER.search(body) and PY_NODE_TEST.search(body)
                and re.search(r"(?m)^(?:not )?ok\s+\d+\s+-\s+\S", output)):
            return None
    executed = re.findall(r"(?m)^# tests[ \t]+(\d+)[ \t]*\r?$", output)
    failed = re.findall(r"(?m)^# fail[ \t]+(\d+)[ \t]*\r?$", output)
    if not executed:
        # grep으로 출력을 거르면 "# tests" 줄이 빠진다. 같은 실행의 "# pass"·"# fail" 요약이 하나씩 있으면 그 합을 실행 수로 본다.
        passed_count = re.findall(r"(?m)^# pass[ \t]+(\d+)[ \t]*\r?$", output)
        if len(passed_count) == 1 and len(failed) == 1:
            executed = [str(int(passed_count[0]) + int(failed[0]))]
    if len(executed) != 1 or len(failed) != 1 or not int(executed[0]):
        return None
    if not int(failed[0]) and not exited_ok:
        return None
    status = "failed" if int(failed[0]) else "passed"
    # Node TAP의 하위 테스트는 같은 이름이라도 상위 suite 경로로 구별한다.
    parents, passed, failures = {}, [], []
    for line in output.splitlines():
        subtest = re.match(r"^( *)# Subtest: (.+)$", line)
        if subtest:
            depth = len(subtest[1])
            parents = {level: name for level, name in parents.items() if level < depth}
            parents[depth] = subtest[2]
            continue
        case = re.match(r"^( *)(not ok|ok) \d+ - (.+)$", line)
        if not case or re.search(r"\s+#\s*(skip|todo)\b", case[3], re.I):
            continue
        name = [name for level, name in sorted(parents.items()) if level < len(case[1])]
        (failures if case[2] == "not ok" else passed).append([*name, case[3]])
    scope = _test_scope(body, cwd) if len(failures) >= int(failed[0]) else None
    return {"status": status, "scope": scope, "failed": failures, "passed": passed}


def _tool_output(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_tool_output(value) for value in content)
    if isinstance(content, dict):
        return _tool_output(content.get("text", ""))
    return ""


def claude_evidence(events, plugin, direct_prompt):
    result = {"started": False, "completed": False, "plugins": [], "session_id": None,
              "final_text": "", "output_tokens": 0, "skills": [], "reads": [], "test_runs": [],
              "question_tool_requests": 0, "plugin_root_observed": False, "agent_roles": []}
    calls = {}
    skills = set()
    for event in events:
        if event.get("type") == "system" and event.get("subtype") == "init":
            result["session_id"] = event.get("session_id")
            result["started"] = bool(result["session_id"])
            plugins = event.get("plugins") or []
            result["plugins"] = [p.get("name", "") for p in plugins if isinstance(p, dict)]
            result["plugin_root_observed"] = any(
                isinstance(p, dict) and p.get("name") == "oh-my-gx" and
                norm(p.get("path") or "") == norm(plugin) for p in plugins
            )
            # A valid initial slash command has no Skill tool use of its own.
            direct = re.match(r"^/oh-my-gx:(gx-[\w-]+)(?:\s|$)", direct_prompt)
            advertised = {str(name) for name in (event.get("skills") or []) + (event.get("slash_commands") or [])}
            if direct and f"oh-my-gx:{direct[1]}" in advertised and result["plugin_root_observed"]:
                skills.add(direct[1])
        if event.get("type") == "result":
            result["completed"] = event.get("subtype") == "success" and not event.get("is_error")
            result["final_text"] = event.get("result") or ""
            result["output_tokens"] = (event.get("usage") or {}).get("output_tokens", 0)
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use":
                calls[block.get("id")] = block
                if block.get("name") == "AskUserQuestion":
                    result["question_tool_requests"] += 1
            if block.get("type") != "tool_result":
                continue
            call = calls.pop(block.get("tool_use_id"), {})
            tool, inputs = call.get("name"), call.get("input") or {}
            ok = not block.get("is_error")
            if tool == "Skill" and ok and result["plugin_root_observed"]:
                skill = str(inputs.get("skill", ""))
                if skill.startswith("oh-my-gx:gx-"):
                    skills.add(skill.partition(":")[2])
            if tool in ("Agent", "Task") and ok and result["plugin_root_observed"]:
                role = inputs.get("subagent_type")
                if role in ("oh-my-gx:design-critic", "oh-my-gx:reviewer"):
                    result["agent_roles"].append(role)
            if tool == "Read" and ok:
                result["reads"].append(str(inputs.get("file_path", "")))
            if tool == "Bash":
                command = str(inputs.get("command", ""))
                if ok and READ.search(_shell_body(command)):
                    result["reads"].append(command)
                test = _node_result(command, _tool_output(block.get("content")), ok, inputs.get("cwd"))
                if test:
                    result["test_runs"].append(test)
    result["skills"] = sorted(skills)
    return result


def codex_evidence(events, home):
    result = {"started": False, "completed": False, "session_id": None, "skills": [],
              "reads": [], "test_runs": [], "question_tool_requests": 0, "model": None}
    cache = re.compile(re.escape(norm(home) + "/plugins/cache/") +
                       r"[^;|\r\n'\"]*?oh-my-gx/[^;|\r\n'\"]*?/\.claude/skills/(gx-[\w-]+)/skill\.md")
    skills = set()
    for event in events:
        kind = event.get("type")
        if kind == "thread.started":
            result["session_id"] = event.get("thread_id")
            result["started"] = bool(result["session_id"])
        if kind in ("turn.completed", "turn.failed", "error"):
            result["completed"] = kind == "turn.completed"
        if kind != "item.completed":
            continue
        item = event.get("item") or {}
        if item.get("type") != "command_execution":
            continue
        command = item.get("command") or ""
        ok = item.get("exit_code") == 0
        if ok and READ.search(_shell_body(command)):
            result["reads"].append(command)
            skills.update(cache.findall(norm(command)))
        test = _node_result(command, item.get("aggregated_output") or "", ok, item.get("cwd") or item.get("workdir"))
        if test:
            result["test_runs"].append(test)
    result["skills"] = sorted(skills)
    return result


TEST_FILE_ARG = re.compile(r"\.(?:c|m)?[jt]sx?$|[\\/]", re.I)
# 테스트 파일을 불러오지 못하면 Node는 파일 경로를 이름으로 한 실패 하나를 보고한다(TAP은 `\`를 `\\`로 적는다).
TEST_FILE_NAME = re.compile(r"\S+\.(?:c|m)?[jt]sx?", re.I)


def _path(value):
    return re.sub(r"[\\/]+", "/", value).removeprefix("./").lower()


def _runner_scope(scope):
    """(위치·실행기, 테스트 파일·폴더 인자 집합)을 돌려준다. 빈 집합은 인자 없는 전체 실행이다."""
    runners = [i for i, part in enumerate(scope) if part in ("node --test", "npm test")]
    if not runners:
        return tuple(scope), None
    i = runners[-1]
    args = [arg for arg in scope[i + 1:] if not arg.startswith("-") and not re.fullmatch(r"\d?>+&?\d?", arg)]
    return tuple(scope[:i + 1]), frozenset(_path(arg) for arg in args if TEST_FILE_ARG.search(arg))


def _covers(red_files, green_files):
    """통과 실행이 실패 실행의 테스트를 다시 돌렸는지. 실패 때 파일을 모두 포함했거나, 둘 중 하나가 전체 실행이면 인정한다.
    전체 실행의 실패는 그 이름이 스위트 전체에서 한 번뿐임을 보였으므로 더 좁은 통과 실행으로도 해소할 수 있다."""
    if red_files is None or green_files is None:
        return red_files == green_files
    return not red_files or not green_files or red_files <= green_files


def _red_green(runs):
    if not runs or runs[-1]["status"] != "passed":
        return False
    outstanding = []
    observed_red = False
    for run in runs:
        identities = Counter(map(tuple, run["passed"] + run["failed"]))
        if run["status"] == "failed":
            if not run["scope"] or not run["failed"] or any(identities[tuple(name)] != 1 for name in run["failed"]):
                return False
            prefix, files = _runner_scope(run["scope"])
            outstanding += [(prefix, files, tuple(name)) for name in run["failed"]]
            observed_red = True
        elif run["scope"]:
            prefix, files = _runner_scope(run["scope"])
            once = {name for name, count in identities.items() if count == 1}

            def resolved(name):
                # 이름이 정확히 한 번 통과했거나, 불러오지 못했던 파일이 이번 실행에 포함되어 실패 없이 끝났다.
                return name in once or (len(name) == 1 and TEST_FILE_NAME.fullmatch(name[0]) is not None
                                        and (not files or _path(name[0]) in files))

            outstanding = [(p, f, name) for p, f, name in outstanding
                           if not (p == prefix and _covers(f, files) and resolved(name))]
    return observed_red and not outstanding


def run_checks(result, expected_skills=(), verification=None):
    checks = [
        ("하네스 시작 이벤트 확인", result["started"]),
        ("시간 내 정상 종료와 최종 응답", result["completed"] and result["exit"] == 0
         and not result["timed_out"] and bool(result["final_text"].strip())),
    ]
    if expected_skills:
        checks.append(("지정된 GX 스킬의 설치·호출 증거", set(expected_skills) <= set(result["skills"])))
    if verification:
        runs = result["test_runs"]
        if verification == "red-green":
            valid = _red_green(runs)
        else:
            valid = bool(runs) and runs[-1]["status"] == verification
        checks.append((f"실행한 Node 테스트 결과 확인 ({verification})", valid))
    return checks
