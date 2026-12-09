"""Codex 질문을 등록하고 실제 답변 기록 전까지 phase 진행을 차단한다.

이 helper는 정규화된 입력을 검증한다. 앱 팝업, 질문 도구의 용도 제한,
실제 사용자 이벤트 여부는 증명하지 않으므로 호출자가 현재 스키마와 응답을 확인한다.
모든 명령은 --cwd PROJECT --dev-dir .dev/SLUG를 받고 register/answer는
--input UTF8_JSON_FILE, discard는 --reason "실제 사용자 결정 근거"를 받는다.
status의 exit 2는 미응답 또는 상태 오류, discard의 exit 2는 폐기할 질문 없음·잠금·입력 오류다.
"""

import argparse
import base64
from contextlib import contextmanager
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import uuid


PENDING = "pending-question.json"
RECEIPT = "answered-question.json"
DISCARDED = "discarded-question-{stamp}.json"
HEADER = "# 의사결정 기록\n\n확인 질문과 선택을 기록한다.\n"
# gx-work run-id 형식(I3)과 같다.
RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{2,79}")
# gx-work 진입 질문 분할(한 호출 3문항 제한): 둘째 세트(모드·프로파일)는 같은 run의 진입 답이 '진행'일 때만 묻는다.
ENTRY_ID, ENTRY_PROCEED = "gx_work_tdd_entry", "gx-tdd로 진행"
FOLLOWUP_IDS = {"gx_work_mode", "gx_work_model_profile"}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def atomic_text(path, text):
    """임시 파일과 replace로 기존 파일을 완전한 내용으로만 교체한다."""
    descriptor, temporary = tempfile.mkstemp(prefix=".question-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def atomic_json(path, value):
    atomic_text(path, json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def workspace(cwd, dev_dir):
    root = Path(cwd).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("cwd가 디렉터리가 아닙니다.")
    relative = Path(dev_dir)
    segment = relative.parts[1] if len(relative.parts) == 2 else ""
    if (relative.is_absolute() or len(relative.parts) != 2
            or relative.parts[0] != ".dev" or not segment
            or segment in (".", "..") or segment.endswith((".", " "))
            or any(ord(char) < 32 or ord(char) == 127 or char in '<>:"/\\|?*' for char in segment)
            or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?", segment, re.IGNORECASE)):
        raise ValueError("dev-dir는 .dev/<안전한 작업 slug> 형식이어야 합니다.")
    target = (root / relative).resolve()
    if not target.is_relative_to(root):
        raise ValueError("dev-dir가 프로젝트 외부를 가리킵니다.")
    # 기존 파일 symlink를 통해 외부를 읽거나 수정하지 않는다.
    for name in (PENDING, RECEIPT, "decisions.md", ".question-lock"):
        path = target / name
        if path.is_symlink() or not path.resolve().is_relative_to(target):
            raise ValueError("질문 상태 파일은 외부 경로를 가리킬 수 없습니다.")
    return target


@contextmanager
def locked(directory, wait_seconds=0):
    """동시 호출은 보류한다. 비정상 종료 후 lock은 확인 후 수동 복구한다."""
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / ".question-lock"
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.05)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(str(os.getpid()))
        yield
    finally:
        lock.unlink()


def nonempty(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(label + "은 빈 문자열일 수 없습니다.")
    return value


def questions_input(value):
    if not isinstance(value, dict):
        raise ValueError("질문 입력은 객체여야 합니다.")
    phase = nonempty(value.get("phase"), "phase")
    questions = value.get("questions")
    if not isinstance(questions, list) or not 1 <= len(questions) <= 3:
        raise ValueError("질문은 1~3개여야 합니다.")
    result, identifiers = [], set()
    for question in questions:
        if not isinstance(question, dict):
            raise ValueError("각 질문은 객체여야 합니다.")
        identifier = question.get("id")
        if (not isinstance(identifier, str)
                or not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", identifier)
                or identifier in identifiers):
            raise ValueError("질문 id는 중복 없는 snake_case여야 합니다.")
        identifiers.add(identifier)
        header = nonempty(question.get("header"), "header")
        if len(header) > 12:
            raise ValueError("header는 12자 이하여야 합니다.")
        body = nonempty(question.get("question"), "question")
        options = question.get("options")
        if not isinstance(options, list) or not 2 <= len(options) <= 3:
            raise ValueError("각 질문의 선택지는 2~3개여야 합니다.")
        normalized, labels = [], set()
        for option in options:
            if not isinstance(option, dict):
                raise ValueError("선택지는 label/description 객체여야 합니다.")
            label = nonempty(option.get("label"), "label")
            if label in labels:
                raise ValueError("선택지 label은 중복될 수 없습니다.")
            labels.add(label)
            normalized.append({"label": label,
                               "description": nonempty(option.get("description"), "description")})
        result.append({"id": identifier, "header": header, "question": body,
                       "options": normalized})
    # 선택 문맥: 질문을 만든 작업의 목표·run-id. route가 새 요청과 대조하는 데 쓴다.
    context = {}
    if "goal" in value:
        context["goal"] = nonempty(value["goal"], "goal")
    if "run_id" in value:
        if not isinstance(value["run_id"], str) or not RUN_ID.fullmatch(value["run_id"]):
            raise ValueError(f"run_id 값 {value['run_id']!r}이(가) 형식에 맞지 않습니다. "
                             "기대: [A-Za-z0-9][A-Za-z0-9._-]{2,79}")
        context["run_id"] = value["run_id"]
    return {"phase": phase, "questions": result, **context}


def pending_input(value):
    normalized = questions_input(value)
    identifier = value.get("question_set_id")
    if value.get("version") != 1 or not isinstance(identifier, str):
        raise ValueError("pending 질문 버전 또는 식별자가 유효하지 않습니다.")
    try:
        uuid.UUID(identifier)
    except ValueError as exc:
        raise ValueError("pending 질문 식별자가 유효하지 않습니다.") from exc
    pending = {"version": 1, "question_set_id": identifier, **normalized}
    if "partial_answers" in value:
        pending["partial_answers"] = answer_values(value["partial_answers"], normalized["questions"])
    return pending


def view(pending, status="pending"):
    saved = pending.get("partial_answers", {})
    questions = [q for q in pending["questions"] if q["id"] not in saved]
    visible = []
    for question in questions:
        visible.append(f"{question['header']}: {question['question']}")
        visible.extend(f"- {option['label']} — {option['description']}"
                       for option in question["options"])
    return {**pending, "questions": questions, "status": status,
            "sync_payload": {"questions": questions},
            "async_payload": {"questions": [
                {"title": question["question"], "options": [
                    option['label'] for option in question["options"]]} for question in questions]},
            "visible_question": "\n".join(visible),
            "limitations": "실제 도구 스키마·용도와 사용자 응답 여부는 호출자가 확인합니다."}


def previous_receipt(directory):
    try:
        receipt = read_json(directory / RECEIPT) if (directory / RECEIPT).is_file() else {}
    except (OSError, ValueError):
        return {}
    return receipt if isinstance(receipt, dict) else {}


def run_answers(receipt, run_id):
    """같은 run_id 영수증에 누적된 답(run_answers, 없으면 answers). run이 다르면 빈 객체."""
    question = receipt.get("question")
    if not run_id or not isinstance(question, dict) or question.get("run_id") != run_id:
        return {}
    for key in ("run_answers", "answers"):
        if isinstance(receipt.get(key), dict):
            return receipt[key]
    return {}


def register(directory, value):
    normalized = questions_input(value)
    path = directory / PENDING
    if path.exists():
        pending = pending_input(read_json(path))
        if {key: pending[key] for key in ("phase", "questions", "goal", "run_id") if key in pending} != normalized:
            raise ValueError("미응답 질문을 다른 질문·phase·작업(goal/run_id)으로 덮어쓸 수 없습니다.")
    else:
        identifiers = {question["id"] for question in normalized["questions"]}
        if identifiers & FOLLOWUP_IDS and ENTRY_ID not in identifiers:
            entry = run_answers(previous_receipt(directory), normalized.get("run_id")).get(ENTRY_ID)
            chosen = entry.get("answers") if isinstance(entry, dict) else None
            if not (isinstance(chosen, list) and chosen and isinstance(chosen[0], str)
                    and re.sub(r"\s*\(Recommended\)\s*$", "", chosen[0]).strip() == ENTRY_PROCEED):
                raise ValueError("모드·프로파일 질문(둘째 세트)은 같은 dev-dir에 같은 run_id의 진입 질문 답이 "
                                 f"'{ENTRY_PROCEED}'로 기록된 뒤에만 등록합니다. 진입 답이 다른 선택이면 묻지 않습니다.")
        pending = {"version": 1, "question_set_id": str(uuid.uuid4()), **normalized}
        atomic_json(path, pending)
    return view(pending)


def normalize_answers(value, questions, question_set_id):
    # 실제 응답이 도착한 ID만 저장한다. 등록 ack와 기본값은 답변이 아니다.
    if isinstance(value, dict) and value.get("tool_name") == "AskUserQuestion":
        # Claude의 키는 Codex 질문 ID가 아닌 실제 표시한 질문 본문이다.
        request, result = value.get("tool_input"), value.get("tool_response")
        asked = request.get("questions") if isinstance(request, dict) else None
        native = result.get("answers") if isinstance(result, dict) else None
        if not isinstance(asked, list) or not isinstance(native, dict) or not native:
            raise ValueError("Claude의 실제 질문과 답변이 필요합니다.")
        answers = {}
        for body, selection in native.items():
            matched = [q for q in questions if q["question"] == body]
            shown = [q for q in asked if isinstance(q, dict) and q.get("question") == body]
            if len(matched) != 1 or len(shown) != 1:
                raise ValueError("Claude에서 표시한 질문을 등록된 ID 하나와 대조할 수 없습니다.")
            identifier = matched[0]["id"]
            if shown[0].get("id", identifier) != identifier or shown[0].get("options") != matched[0]["options"]:
                raise ValueError("Claude에서 표시한 ID 또는 선택지가 등록한 질문과 다릅니다.")
            answers[identifier] = {"answers": selection if isinstance(selection, list) else [selection]}
            annotations = result.get("annotations")
            notes = annotations.get(body) if isinstance(annotations, dict) else None
            if isinstance(notes, dict) and notes.get("notes"):
                answers[identifier]["note"] = nonempty(notes["notes"], "답변 메모")
        value = {"answers": answers, "question_set_id": value.get("question_set_id")}
    if not isinstance(value, dict) or set(value) != {"answers", "question_set_id"}:
        raise ValueError("실제 응답을 question_set_id와 answers 객체로 정규화해야 합니다.")
    if value["question_set_id"] != question_set_id:
        raise ValueError("이 질문세트의 question_set_id를 실제 답변과 함께 전달해야 합니다.")
    return {"answers": answer_values(value["answers"], questions)}


def answer_values(answers, questions):
    if not isinstance(answers, dict) or not answers or not answers.keys() <= {q["id"] for q in questions}:
        raise ValueError("현재 질문 세트에 속한 id와 실제 답변이 필요합니다.")
    normalized = {}
    for key, answer in answers.items():
        if not isinstance(answer, dict) or set(answer) not in ({"answers"}, {"answers", "note"}):
            raise ValueError("각 답변은 answers 문자열 목록이어야 합니다.")
        values = answer["answers"]
        if not isinstance(values, list) or not values:
            raise ValueError("빈 답변은 질문을 해제하지 않습니다.")
        normalized[key] = {"answers": [nonempty(item, "답변") for item in values]}
        if "note" in answer:
            normalized[key]["note"] = nonempty(answer["note"], "답변 메모")
    return normalized


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def transferable_block(run_id, token, body):
    body = f'<a id="gx-question-{token}"></a>\n' + body
    checksum = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return f"<!-- gx-design:{run_id}:{token}:{checksum} -->\n{body}<!-- /gx-design:{token} -->\n"


def recorded_block(source, run_id, token):
    start = re.compile(r"^<!-- gx-design:" + re.escape(f"{run_id}:{token}:") + r"([0-9a-f]{64}) -->\n", re.M)
    matches = list(start.finditer(source))
    if len(matches) != 1:
        raise ValueError(f"같은 run의 확정 결정 기록을 하나로 확인할 수 없습니다: {token}")
    match = matches[0]
    ending = f"<!-- /gx-design:{token} -->\n"
    stop = source.find(ending, match.end())
    if stop < 0 or hashlib.sha256(source[match.end():stop].encode("utf-8")).hexdigest() != match.group(1):
        raise ValueError(f"확정 후 내용이 달라진 결정 기록입니다: {token}")
    return source[match.start():stop + len(ending)]


def handoff(root, source, value):
    """이 실행에서 공유하도록 선택한 완결 질문 세트만 실제 작업 브랜치에 기록한다."""
    if not isinstance(value, dict) or set(value) != {"run_id", "branch", "question_set_ids"}:
        raise ValueError("handoff에 run_id, branch, question_set_ids가 필요합니다.")
    branch = nonempty(value["branch"], "branch")
    run_id = nonempty(value["run_id"], "run_id")
    tokens = value["question_set_ids"]
    if not RUN_ID.fullmatch(run_id) or not isinstance(tokens, list) or not tokens:
        raise ValueError("유효한 실행 ID와 공유할 질문 식별자 목록이 필요합니다.")
    for token in tokens:
        if not isinstance(token, str) or str(uuid.UUID(token)) != token:
            raise ValueError("질문 식별자는 등록된 UUID여야 합니다.")
    if len(set(tokens)) != len(tokens):
        raise ValueError("중복 질문 식별자입니다.")
    protected = {"main", "master", "develop"}
    if source.name not in protected or branch in protected:
        raise ValueError("보호 브랜치의 결정을 현재 작업 브랜치로만 인계할 수 있습니다.")
    git = ["git", "-c", f"safe.directory={root.as_posix()}"]
    actual = subprocess.run([*git, "symbolic-ref", "--quiet", "HEAD"], cwd=root,
                            capture_output=True, encoding="utf-8", timeout=10)
    project = subprocess.run([*git, "rev-parse", "--show-toplevel"], cwd=root,
                             capture_output=True, encoding="utf-8", timeout=10)
    if (actual.returncode or project.returncode or actual.stdout.strip() != "refs/heads/" + branch
            or Path(project.stdout.strip()).resolve() != root):
        raise ValueError("프로젝트 루트와 현재 Git 작업 브랜치를 확인하세요.")
    destination = workspace(root, ".dev/" + branch.replace("/", "-"))
    if destination != root / ".dev" / branch.replace("/", "-") or source != root / ".dev" / source.name:
        raise ValueError("결정 인계 작업 디렉터리가 링크를 가리킵니다.")
    if (source / PENDING).exists() and pending_input(read_json(source / PENDING)).get("run_id") == run_id:
        raise ValueError("이 실행에 아직 미응답 질문이 있습니다.")
    original = (source / "decisions.md").read_text(encoding="utf-8")
    blocks = [recorded_block(original, run_id, token) for token in tokens]
    path = destination / "decisions.md"
    with locked(destination):
        state = destination / "state.md"
        if state.is_symlink():
            raise ValueError("작업 기록이 링크를 가리킵니다.")
        if state.exists():
            header = state.read_text(encoding="utf-8-sig")
            for key, expected in (("branch", branch), ("run-id", run_id)):
                fields = re.findall(r"^" + key + r":[ \t]*(.*)$", header, re.M)
                if fields and [re.split(r"\s+#", v.strip(), 1)[0].strip().strip('\"\'') for v in fields] != [expected]:
                    raise ValueError("대상 작업 기록의 브랜치 또는 실행 ID가 다릅니다.")
        text = path.read_text(encoding="utf-8") if path.exists() else HEADER
        branch_header = "<!-- gx-design-branch:" + json.dumps(branch, ensure_ascii=True) + " -->"
        owners = re.findall(r"^<!-- gx-design-branch:.* -->$", text, re.M)
        if owners and owners != [branch_header]:
            raise ValueError("결정 파일이 다른 작업 브랜치에 속합니다.")
        additions = [] if owners else [branch_header + "\n"]
        for token, block in zip(tokens, blocks):
            if f"<!-- gx-question:{token}:" in text:
                if recorded_block(text, run_id, token) != block:
                    raise ValueError(f"작업 브랜치 결정이 원본과 다릅니다: {token}")
            else:
                additions.append(block)
        if additions:
            atomic_text(path, text + "\n" + "\n".join(additions))
    return {"status": "handed-off", "run_id": run_id,
            "decision_refs": [f"{path.relative_to(root).as_posix()}#gx-question-{token}" for token in tokens]}


def render_decision(pending, response):
    path = Path(__file__).resolve().parents[1] / ".claude/hooks/capture_decision.py"
    spec = importlib.util.spec_from_file_location("gx_question_capture", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    annotations = {key: {"notes": value["note"]} for key, value in response["answers"].items() if "note" in value}
    return module.render({"tool_input": {"questions": pending["questions"]},
                          "tool_response": {**response, "annotations": annotations}})


def answer(directory, value):
    path = directory / PENDING
    if not path.exists():
        receipt = read_json(directory / RECEIPT)
        pending = pending_input(receipt["question"])
        response = normalize_answers(value, pending["questions"], pending["question_set_id"])
        # 이전 영수증에 choices가 없으면 예전처럼 전체 답변의 지문만 대조한다.
        completed = receipt.get("answers", response["answers"])
        if not isinstance(completed, dict):
            raise ValueError("완료 영수증에 기록된 답을 확인할 수 없습니다.")
        marker = f"<!-- gx-question:{pending['question_set_id']}:{digest({'answers': completed})} -->"
        if (any(completed.get(key) != val for key, val in response["answers"].items())
                or receipt.get("answer_digest") != digest({"answers": completed})
                or marker not in (directory / "decisions.md").read_text(encoding="utf-8")):
            raise ValueError("완료된 질문의 답변과 다른 재시도입니다.")
        return {"status": "answered", "phase": pending["phase"], "repeated": True}
    pending = pending_input(read_json(path))
    response = normalize_answers(value, pending["questions"], pending["question_set_id"])
    saved = pending.get("partial_answers", {})
    if any(key in saved and saved[key] != val for key, val in response["answers"].items()):
        raise ValueError("이전에 기록한 부분 답변과 다릅니다. 변경은 사용자와 확인하고 새 질문으로 기록하세요.")
    merged = {**saved, **response["answers"]}
    if len(merged) < len(pending["questions"]):
        pending["partial_answers"] = merged
        if saved != merged:
            atomic_json(path, pending)
        return view(pending)
    response = {"answers": {q["id"]: merged[q["id"]] for q in pending["questions"]}}
    pending.pop("partial_answers", None)
    answer_digest = digest(response)
    prefix = f"<!-- gx-question:{pending['question_set_id']}:"
    marker = prefix + answer_digest + " -->"
    decisions = directory / "decisions.md"
    text = decisions.read_text(encoding="utf-8") if decisions.exists() else HEADER
    if prefix in text and marker not in text:
        raise ValueError("이미 기록한 답변과 다릅니다. pending 상태를 먼저 복구하세요.")
    repeated = marker in text
    if not repeated:
        block = marker + "\n" + render_decision(pending, response)
        if pending.get("run_id"):
            block = transferable_block(pending["run_id"], pending["question_set_id"], block)
        atomic_text(decisions, text + "\n" + block)
    # 선택값을 함께 남겨 gx-work route가 진입 답변이 '진행'이었는지 확인할 수 있게 한다.
    receipt = {"question": pending, "answer_digest": answer_digest, "answers": response["answers"]}
    if pending.get("run_id"):
        # 같은 run의 앞 세트 답(분할 진입 질문)을 이어 싣는다. 영수증이 마지막 세트로 바뀌어도 진입 답이 남는다.
        before = previous_receipt(directory)
        carried = run_answers(before, pending["run_id"])
        earlier = before.get("earlier_question_set_ids") if carried else None
        earlier = [item for item in earlier if isinstance(item, str)] if isinstance(earlier, list) else []
        if carried and before["question"].get("question_set_id") not in (pending["question_set_id"], *earlier):
            earlier.append(before["question"]["question_set_id"])
        receipt["run_answers"] = {**carried, **response["answers"]}
        if earlier:
            receipt["earlier_question_set_ids"] = earlier
    atomic_json(directory / RECEIPT, receipt)
    path.unlink()
    return {"status": "answered", "phase": pending["phase"], "repeated": repeated,
            "answer_provenance": "caller_normalized; user_event_not_verified"}


def discard(directory, reason):
    """실제 사용자 결정으로 미응답 질문을 보관 파일로 옮기고 결정 기록을 남긴다.

    순서는 보관 → 기록 → pending 해제다. 중간 실패 뒤 재시도하면 같은 질문의
    보관 파일과 기록을 재사용해 중복을 만들지 않는다. 형식이 깨진 pending은 원문 바이트를
    base64로 그대로 보관하고 원문 SHA-256으로 식별한다.
    """
    raw = (directory / PENDING).read_bytes()
    try:
        pending = pending_input(json.loads(raw.decode("utf-8-sig")))
    except (ValueError, KeyError, TypeError):
        pending = None
    raw_digest = hashlib.sha256(raw).hexdigest()
    identifier = pending["question_set_id"] if pending else None
    archive = None
    for candidate in sorted(directory.glob(DISCARDED.format(stamp="*"))):
        try:
            stored = read_json(candidate)
            if (stored["question"]["question_set_id"] == identifier if pending
                    else stored.get("raw-sha256") == raw_digest):
                archive = candidate
                break
        except (OSError, ValueError, KeyError, TypeError):
            continue
    now = datetime.datetime.now(datetime.timezone.utc)
    if archive is None:
        archive = directory / DISCARDED.format(stamp=now.strftime("%Y%m%dT%H%M%S%fZ"))
        stored = {"question": pending, "reason": reason, "discarded-at": now.isoformat(timespec="seconds")}
        if pending is None:
            stored.update({"malformed": True, "raw-sha256": raw_digest,
                           "raw-base64": base64.b64encode(raw).decode("ascii")})
        atomic_json(archive, stored)
    marker = f"<!-- gx-question-discarded:{identifier or 'raw-sha256:' + raw_digest} -->"
    decisions = directory / "decisions.md"
    text = decisions.read_text(encoding="utf-8") if decisions.exists() else HEADER
    if marker not in text:
        # 답변 marker(gx-question:<id>:<digest>)·Q/A 표기를 쓰지 않아 답변 기록으로 오인되지 않는다.
        lines = [f"\n{marker}\n", f"\n## {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} · 질문 폐기\n\n"]
        if pending:
            lines.append(f"**phase.** {pending['phase']}\n\n")
            lines.extend(f"**폐기한 질문.** {question['header']}: {question['question']} (ID {question['id']})\n"
                         for question in pending["questions"])
        else:
            lines.append(f"**폐기한 질문.** 형식이 깨진 {PENDING} (원문 SHA-256 {raw_digest}, 보관 {archive.name})\n")
        lines.append(f"\n**사유.** {reason}\n")
        atomic_text(decisions, text + "".join(lines))
    (directory / PENDING).unlink()
    return {"status": "discarded", "phase": pending["phase"] if pending else None, "question_set_id": identifier,
            "archive": archive.name, "malformed": pending is None,
            "reason_provenance": "caller_supplied; user_event_not_verified"}


def run(command, cwd, dev_dir, value=None, reason=None):
    directory = workspace(cwd, dev_dir)
    if command == "handoff" and (not directory.is_dir() or directory != Path(cwd).resolve() / dev_dir):
        raise ValueError("같은 프로젝트 안의 원래 질문 기록 디렉터리가 필요합니다.")
    if command in ("status", "discard"):
        if (directory / ".question-lock").exists():
            raise ValueError("질문 상태 변경 중입니다. 잠금이 남았다면 작업 상태를 확인하세요.")
    if command == "status":
        path = directory / PENDING
        if not path.exists():
            return {"status": "clear"}, 0
        return view(pending_input(read_json(path))), 2
    if command == "discard":
        reason = nonempty(reason, "reason(실제 사용자 결정 근거)")
        if not (directory / PENDING).exists():
            raise ValueError("폐기할 미응답 질문이 없습니다.")
        with locked(directory):
            return discard(directory, reason), 0
    with locked(directory):
        if command == "register":
            return register(directory, value), 0
        if command == "handoff":
            return handoff(Path(cwd).resolve(strict=True), directory, value), 0
        result = answer(directory, value)
        return result, (2 if result["status"] == "pending" else 0)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("register", "answer", "status", "discard", "handoff"))
    parser.add_argument("--cwd", required=True)
    parser.add_argument("--dev-dir", required=True)
    parser.add_argument("--input", type=Path)
    parser.add_argument("--reason")
    args = parser.parse_args()
    try:
        needs_input = args.command in ("register", "answer", "handoff")
        if needs_input and args.input is None:
            raise ValueError("register/answer/handoff는 --input JSON 파일이 필요합니다.")
        if args.command == "discard" and args.reason is None:
            raise ValueError("discard는 --reason에 실제 사용자 결정 근거가 필요합니다.")
        value = read_json(args.input) if needs_input else None
        result, code = run(args.command, args.cwd, args.dev_dir, value, args.reason)
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        result, code = {"status": "blocked", "error": str(exc)}, 2
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
