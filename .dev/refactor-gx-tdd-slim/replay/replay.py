"""claude -p로 한 저장소에서 GX 스킬을 실행하고 결과를 모은다.

사용자 설정·다른 플러그인을 끄고(--setting-sources project) 지정한 플러그인 폴더만 싣는다.
push·gh·컨테이너 삭제는 막는다. 질문으로 멈추면 "추천대로 진행해줘"로 이어가며 횟수를 센다.
"""
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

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


def _once(repo, plugin, prompt, session, timeout_s, env, log, deny=DENY):
    command = [shutil.which("claude") or "claude", "-p", "--plugin-dir", str(plugin),
               "--setting-sources", "project", "--strict-mcp-config", "--permission-mode", "auto",
               "--model", MODEL, "--output-format", "stream-json", "--verbose"]
    if session:
        command += ["--resume", session]
    if deny:
        command += ["--disallowedTools", *deny]
    process = subprocess.Popen(command, cwd=str(repo), env=env, stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    timed_out = False
    try:
        out, err = process.communicate(prompt.encode("utf-8"), timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
        out, err = process.communicate()
    with open(log, "ab") as handle:
        handle.write(out)
        if err.strip():
            handle.write(b"\n# stderr\n" + err + b"\n")
    found = {"session_id": session, "final_text": "", "output_tokens": 0, "timed_out": timed_out, "plugins": None}
    for line in out.decode("utf-8", "replace").splitlines():
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            found["session_id"] = event.get("session_id") or found["session_id"]
            found["plugins"] = [p.get("name") for p in event.get("plugins", [])]
        if event.get("type") == "result":
            found["final_text"] = event.get("result") or ""
            found["output_tokens"] = (event.get("usage") or {}).get("output_tokens", 0)
    return found


def run_session(repo, plugin, prompt, max_answers, timeout_s, env=None, session_id=None, log=None, deny=DENY):
    """prompt로 세션을 실행한다. 검증 통과가 기록될 때까지 최대 max_answers번 이어간다.

    돌려주는 값: final_text, answers, seconds, output_tokens, done, session_id, log, timed_out, plugins
    """
    repo = Path(repo)
    log = Path(log) if log else repo.parent / (repo.name + ".jsonl")
    started = time.time()
    answers = 0
    tokens = 0
    text = prompt
    session = session_id
    last = {}
    while True:
        left = timeout_s - (time.time() - started)
        if left <= 0:
            last["timed_out"] = True
            break
        last = _once(repo, plugin, text, session, left, env, log, deny)
        session = last["session_id"] or session
        tokens += last["output_tokens"]
        if last["timed_out"] or verified(repo) or answers >= max_answers or not session:
            break
        answers += 1
        text = NUDGE
    return {"final_text": last.get("final_text", ""), "answers": answers, "seconds": round(time.time() - started),
            "output_tokens": tokens, "done": verified(repo), "session_id": session, "log": str(log),
            "timed_out": bool(last.get("timed_out")), "plugins": last.get("plugins")}
