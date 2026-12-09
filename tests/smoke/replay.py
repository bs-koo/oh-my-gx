"""claude -p로 한 저장소에서 GX 스킬을 실행하고 결과를 모은다.

사용자 설정·다른 플러그인을 끄고(--setting-sources project) 지정한 플러그인 폴더만 싣는다.
push·gh·컨테이너 삭제는 막는다. 질문 도구 요청과 선택적인 재촉 횟수는 따로 센다.
"""
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from smoke_evidence import approval_requested, claude_evidence, json_events

MODEL = "claude-opus-5-5"
DENY = ["Bash(git push:*)", "Bash(gh:*)", "Bash(docker rm:*)", "Bash(docker compose down:*)"]
NUDGE = "추천대로 진행해줘"
PASSED = re.compile(r"^\s*verify-status:\s*passed", re.M)


def verified(repo):
    """저장소의 state.md 중 검증 통과가 기록된 것이 있는가."""
    for state in Path(repo).glob(".dev/*/state.md"):
        if PASSED.search(state.read_text(encoding="utf-8", errors="replace")):
            return True
    return False


def communicate(process, prompt, timeout_s):
    try:
        out, err = process.communicate(prompt.encode("utf-8"), timeout=timeout_s)
        return out, err, False
    except subprocess.TimeoutExpired:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)],
                           capture_output=True, timeout=10, check=False)
        if process.poll() is None:
            process.kill()
        out, err = process.communicate()
        return out, err, True


def _once(repo, plugin, prompt, session, timeout_s, env, log, deny=DENY):
    command = [shutil.which("claude") or "claude", "-p", "--plugin-dir", str(plugin),
               "--setting-sources", "project", "--strict-mcp-config", "--permission-mode", "auto",
               "--model", MODEL, "--output-format", "stream-json", "--verbose"]
    if session:
        command += ["--resume", session]
    if deny:
        command += ["--disallowedTools", *deny]
    try:
        with subprocess.Popen(command, cwd=str(repo), env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process:
            out, err, timed_out = communicate(process, prompt, timeout_s)
            exit_code = process.returncode
    except OSError as exc:
        out, err, timed_out, exit_code = b"", str(exc).encode("utf-8"), False, None
    with open(log, "ab") as handle:
        handle.write(out)
        if err.strip():
            handle.write(b"\n# stderr\n" + err + b"\n")
    return {**claude_evidence(json_events(out.decode("utf-8", "replace")), plugin, prompt),
            "timed_out": timed_out, "exit": exit_code}


def run_session(repo, plugin, prompt, max_nudges, timeout_s, env=None, session_id=None, log=None, deny=DENY):
    """검증이 끝나기 전에 턴이 멈추면 최대 max_nudges회 재촉하고, 승인 요청에는 답하지 않는다."""
    repo = Path(repo)
    log = Path(log) if log else repo.parent / (repo.name + ".jsonl")
    log.touch(exist_ok=False)
    started = time.monotonic()
    nudges = 0
    tokens = 0
    text = prompt
    session = session_id
    last = {**claude_evidence([], plugin, prompt), "exit": None, "timed_out": False}
    skills, reads, tests = set(), [], []
    questions = 0
    while True:
        left = timeout_s - (time.monotonic() - started)
        if left <= 0:
            last["timed_out"] = True
            break
        last = _once(repo, plugin, text, session, left, env, log, deny)
        session = last["session_id"] or session
        tokens += last["output_tokens"]
        skills.update(last["skills"])
        reads.extend(last["reads"])
        tests.extend(last["test_runs"])
        questions += last["question_tool_requests"]
        if (last["timed_out"] or not last["completed"] or last["exit"] != 0 or verified(repo)
                or nudges >= max_nudges or not session or approval_requested(last)):
            break
        nudges += 1
        text = NUDGE
    return {**last, "nudges": nudges, "seconds": round(time.monotonic() - started), "output_tokens": tokens,
            "done": verified(repo), "session_id": session, "log": str(log), "skills": sorted(skills),
            "reads": reads, "test_runs": tests, "question_tool_requests": questions}
