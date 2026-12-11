"""AskUserQuestion의 질문·선택지·답변을 .dev/{branch-slug}/decisions.md에 기록한다.

PostToolUse 훅이 stdin으로 넘기는 페이로드를 읽어 append한다. 판정하지 않으므로
항상 정상 종료하며, 어떤 실패도 도구 실행을 막지 않는다.

기록 위치는 질문 helper(codex-question.py --cwd <프로젝트 루트>)와 같은 프로젝트 루트의 .dev다.
Git은 rev-parse --show-toplevel(서브모듈이면 바깥 저장소), SVN은 .svn이 있는 가장 가까운 상위 폴더,
작업 사본이 아니면 그 폴더(gx-work.py의 입력 경로 규칙)이고 slug는 no-branch다. 하위 폴더에서 질문해도 같은 파일에 모인다.
기록하지 못하면(잠금 .question-lock이 남은 경우 포함) stderr와 함께 Claude가 읽는 문맥(additionalContext)으로 알린다.

기록 대상은 구조화된 확인 게이트(AskUserQuestion·request_user_input)다.
request_user_input_async는 stable id와 실제 답변을 정규화한 경우만 기록한다.
등록 ack나 id 없는 원시 async 응답은 codex-question.py answer로 처리한다.
자연어로 오간 확인은 답변이 확정된 뒤 같은 기록기에 명시적으로 전달해야 한다.
"""
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

# hooks.json·plugin.json의 PostToolUse matcher와 같은 집합이어야 한다. matcher만 넓히고
# 여기를 좁혀두면 Codex의 request_user_input이 matcher에는 걸리고 기록은 남지 않는다.
CAPTURED_TOOLS = ("AskUserQuestion", "request_user_input", "request_user_input_async")


def load_payload():
    """훅 페이로드를 읽는다.

    Windows에서 sys.stdin은 cp949로 디코드되어 한글이 서로게이트로 깨진다.
    바이너리로 읽어 UTF-8로 직접 디코드한다.
    """
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        return json.loads(raw)
    except Exception:
        return None


def git_output(cwd, *args):
    """cwd에서 실행한 git 명령의 출력(앞뒤 공백 제거). 실패하면 ''.

    소유자가 다른 저장소(dubious ownership)는 .git이 있는 그 저장소 하나만 이번 호출에서 신뢰해 다시 실행한다
    (전역 설정을 쓰지 않는다). Git이 없거나 응답하지 않아도 ''다 — SVN·비 VCS 판정으로 넘어간다.
    """
    try:
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, encoding="utf-8",
                                errors="replace", timeout=5)
        if result.returncode and "detected dubious ownership in repository" in (result.stderr or "").lower():
            resolved = Path(cwd).resolve()
            root = next((parent for parent in (resolved, *resolved.parents) if (parent / ".git").exists()), None)
            if root is not None:
                result = subprocess.run(["git", "-c", f"safe.directory={root.as_posix()}", *args], cwd=cwd,
                                        capture_output=True, encoding="utf-8", errors="replace", timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return (result.stdout or "").strip() if result.returncode == 0 else ""


def branch_slug(cwd):
    """Git 브랜치 또는 SVN 활성 작업을 반환한다. VCS가 없으면 no-branch."""
    out = git_output(cwd, "branch", "--show-current")
    if out:
        return out.replace("/", "-")
    root = Path(cwd)
    if (root / ".svn").is_dir():
        try:
            # BOM은 지운다(scripts/gx-work.py·pre-tool-guard.sh와 같은 해석).
            active = (root / ".dev/.active").read_text(encoding="utf-8-sig").splitlines()[0]
            if (re.fullmatch(r"[A-Za-z0-9._-]+", active) and active != "."
                    and ".." not in active and not active.endswith(".")):
                return active
        except (OSError, IndexError, UnicodeError):
            pass
        return "trunk"
    return "no-branch"


def session_project():
    """Claude Code가 훅에 넘기는 세션 프로젝트 폴더(CLAUDE_PROJECT_DIR). 없거나 폴더가 아니면 None."""
    value = os.environ.get("CLAUDE_PROJECT_DIR")
    try:
        project = Path(value).resolve() if value else None
    except OSError:
        return None
    return project if project is not None and project.is_dir() else None


def inside(path, root):
    return path == root or root in path.parents


def record_location(cwd):
    """결정 기록을 둘 (프로젝트 루트, 작업 slug).

    payload의 cwd(하위 폴더·서브모듈일 수 있다)가 아니라 프로젝트 루트에 기록한다 — frontend/.dev·서브모듈/.dev로 흩어지지 않게 한다.
    Git: 작업 트리 맨 위. 서브모듈이면 바깥 저장소로 올라간다(세션 프로젝트가 그 서브모듈 안이면 서브모듈이 프로젝트다).
    SVN: .svn이 있는 가장 가까운 상위 폴더, slug는 .dev/.active 규칙(없으면 trunk).
    작업 사본이 아니면 세션 프로젝트 안일 때 그 폴더, 아니면 cwd 자신이고 slug는 no-branch다(4.0.0·gx-work.py와 같다).
    """
    base = Path(cwd)
    if not base.is_dir():
        raise ValueError(f"작업 경로가 디렉터리가 아닙니다: {cwd}")
    resolved = base.resolve()
    project = session_project()
    top = git_output(str(base), "rev-parse", "--show-toplevel")
    if top:
        root = Path(top).resolve()
        for _ in range(8):  # 서브모듈 안의 서브모듈까지
            if project is not None and inside(project, root):
                break
            outer = git_output(str(root), "rev-parse", "--show-superproject-working-tree")
            if not outer:
                break
            root = Path(outer).resolve()
    else:
        root = next((parent for parent in (resolved, *resolved.parents) if (parent / ".svn").is_dir()), None)
        if root is None:
            root = project if project is not None and inside(resolved, project) else resolved
    return root, branch_slug(str(root))


def report_failure(message, block):
    """기록 실패를 알린다. 도구 실행은 막지 않으므로 종료 코드는 그대로 0이다.

    stderr는 사용자 화면(상세 모드)에만 남으므로, Claude가 읽는 문맥(PostToolUse additionalContext)에도 같은 내용을 낸다.
    Windows 콘솔 인코딩(cp949 등)이 못 쓰는 글자로 실패하지 않게 stderr는 UTF-8 바이트로, JSON은 ASCII 이스케이프로 쓴다.
    """
    sys.stderr.buffer.write(f"의사결정 기록 저장 실패: {message}\n".encode("utf-8", errors="replace"))
    sys.stderr.flush()
    context = (f"결정 기록(decisions.md)을 남기지 못했습니다: {message} "
               "잠금 파일(.question-lock)이 남아 있으면 진행 중인 질문 기록이 없는지 확인한 뒤 지우고, "
               "아래 결정을 해당 작업의 decisions.md에 옮겨 적으세요.\n" + block[:2000])
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}},
                     ensure_ascii=True))


def answer_rows(payload: dict) -> list[tuple[str, dict, list[str], str | None]]:
    """질문 본문 키와 Codex 질문 id 키를 같은 답변 행으로 정규화한다."""
    questions = (payload.get("tool_input") or {}).get("questions") or []
    if payload.get("tool_name") == "request_user_input_async":
        # 원시 async 입력은 title/options만 가진다. 등록 반환값을 사용자 선택으로
        # 해석하지 않고 pending을 복원해 id 기반으로 정규화한 실제 답변만 받는다.
        response = payload.get("tool_response")
        if not isinstance(response, dict) or not questions:
            return []
        if any(not isinstance(q, dict) or not q.get("id") or not q.get("question")
               for q in questions):
            return []
        answers = response.get("answers")
        if not isinstance(answers, dict) or set(answers) != {q["id"] for q in questions}:
            return []
        for answer in answers.values():
            if not isinstance(answer, dict) or set(answer) != {"answers"}:
                return []
            values = answer["answers"]
            if (not isinstance(values, list) or not values
                    or any(not isinstance(v, str) or not v.strip() for v in values)):
                return []
    by_key = {}
    for question in questions:
        for key in (question.get("id"), question.get("question")):
            if key:
                by_key[key] = question

    response = payload.get("tool_response") or {}
    notes = response.get("annotations") or {}
    rows = []
    for key, answer in (response.get("answers") or {}).items():
        meta = by_key.get(key, {})
        values = answer.get("answers", []) if isinstance(answer, dict) else answer
        if not isinstance(values, list):
            values = [values]
        values = [str(value) for value in values if value is not None]
        values = [value for value in values if value.strip()]
        if values:
            note = (notes.get(key) or {}).get("notes")
            rows.append((meta.get("question", key), meta, values, note))
    return rows


def render(payload):
    """페이로드를 마크다운 블록으로 만든다. 답변이 없으면 빈 문자열."""
    rows = answer_rows(payload)
    if not rows:
        return ""

    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

    out = []
    for question, meta, values, note in rows:
        out.append(f"\n## {stamp} · {meta.get('header', '결정')}\n\n")
        out.append(f"**Q.** {question}\n\n")
        if meta.get("id"):
            out.append(f"**ID.** {meta['id']}\n\n")
        options = meta.get("options") or []
        if options:
            out.append("선택지:\n\n")
            matched = set()
            for opt in options:
                chosen = opt.get("label") in values
                if chosen:
                    matched.add(opt.get("label"))
                out.append(f"{'**→**' if chosen else '-'} {opt.get('label')} — {opt.get('description', '')}\n")
            for value in values:
                if value not in matched:
                    out.append(f"**→** (직접 입력) {value}\n")
            out.append("\n")
        out.append(f"**A.** {', '.join(values)}\n")
        if note:
            out.append(f"\n메모: {note}\n")
    return "".join(out)


def question_helper_owns_capture(cwd, payload, slug=None):
    """helper가 관리하는 질문은 훅에서 중복 append하지 않는다.

    helper의 실제 answer 호출이 기록/해제를 담당한다. 현재 Git 브랜치 또는
    SVN 활성 작업의 pending/완료 영수증만 검사한다. 다른 작업의 동명 질문은
    현재 기록을 억제하지 않는다. pending이 없는 기존 경로는 이전대로 기록한다.
    """
    questions = (payload.get("tool_input") or {}).get("questions") or []
    identifiers = {q.get("id") for q in questions if isinstance(q, dict) and q.get("id")}
    bodies = {q.get("question") for q in questions if isinstance(q, dict) and q.get("question")}
    dev = Path(cwd) / ".dev"
    try:
        if dev.is_symlink() or not dev.is_dir():
            return False
        for directory in (dev / (slug or branch_slug(cwd)),):
            if directory.is_symlink() or not directory.is_dir():
                continue
            for name in ("pending-question.json", "answered-question.json"):
                path = directory / name
                if path.is_symlink() or not path.is_file():
                    continue
                try:
                    state = json.loads(path.read_text(encoding="utf-8"))
                    registered = state if name == "pending-question.json" else state["question"]
                    managed = registered["questions"]
                    if not any(isinstance(q, dict) and q.get("question") in bodies
                               and (not identifiers or q.get("id") in identifiers) for q in managed):
                        continue
                    if name == "pending-question.json":
                        return True
                    # 완료 영수증은 같은 질문처럼 보이는 새로운 독립 이벤트를
                    # 제거하지 않는다. 명시적으로 같은 UUID에 귀속된 재전달만 억제한다.
                    if payload.get("question_set_id") != registered.get("question_set_id"):
                        continue
                    rows = answer_rows(payload)
                    normalized = {"answers": {meta["id"]: {"answers": values, **({"note": note} if note else {})}
                                               for _, meta, values, note in rows if meta.get("id")}}
                    fingerprint = hashlib.sha256(json.dumps(
                        normalized, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
                    marker = f"<!-- gx-question:{registered.get('question_set_id')}:{fingerprint} -->"
                    decisions = directory / "decisions.md"
                    if (fingerprint == state.get("answer_digest") and not decisions.is_symlink()
                            and marker in decisions.read_text(encoding="utf-8")):
                        return True
                except (OSError, ValueError, KeyError, TypeError):
                    continue
    except OSError:
        return False
    return False


def main():
    payload = load_payload()
    if not payload or payload.get("tool_name") not in CAPTURED_TOOLS:
        return 0

    cwd = payload.get("cwd") or os.getcwd()
    block = render(payload)
    if not block:
        return 0

    try:
        root, slug = record_location(cwd)
        # 독립 구조화 질문과 등록된 답의 인계가 같은 원문을 동시에 수정할 수 있다.
        helper_path = Path(__file__).resolve().parents[2] / "scripts/codex-question.py"
        spec = importlib.util.spec_from_file_location("gx_question_writer", helper_path)
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        directory = helper.workspace(str(root), ".dev/" + slug)
        with helper.locked(directory, wait_seconds=2):
            if question_helper_owns_capture(str(root), payload, slug):
                return 0
            path = directory / "decisions.md"
            header = "" if path.exists() else helper.HEADER
            with path.open("a", encoding="utf-8", newline="\n") as stream:
                stream.write(header + block)
    except FileExistsError as exc:
        # helper.locked가 대기 시간 안에 잠금을 얻지 못했다 — 다른 기록이 진행 중이거나 비정상 종료로 잠금이 남았다.
        report_failure(f"잠금 파일이 남아 있어 기록하지 못했습니다({exc.filename or '.question-lock'}).", block)
    except Exception as exc:
        report_failure(str(exc), block)
    return 0


if __name__ == "__main__":
    sys.exit(main())
