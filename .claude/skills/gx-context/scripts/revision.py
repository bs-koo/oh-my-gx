"""승인된 정책 개정을 새 원장 행과 후속 작업으로 연결한다."""

from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tempfile
from urllib.parse import quote


@contextmanager
def revision_lock(root):
    # 같은 체크아웃의 동시 배정만 직렬화한다. 프로세스 종료 시 OS가 잠금을 해제한다.
    digest = hashlib.sha256(os.fsencode(os.path.normcase(str(root)))).hexdigest()
    lock = Path(tempfile.gettempdir()) / ("gx-context-revision-" + digest + ".lock")
    with lock.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            if stream.tell() == 0:
                stream.write(b"0")
                stream.flush()
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def local_file(root, relative):
    path = root / relative
    if path.resolve() != path or not path.is_file() or not path.is_relative_to(root):
        raise ValueError(f"프로젝트 안의 일반 파일이 필요합니다: {relative}")
    return path


def decision_source(root, source):
    path, sep, fragment = source.partition("#")
    parts = PurePosixPath(path).parts
    if (not sep or not fragment or len(parts) < 2 or parts[0] not in (".dev", "context")
            or ".." in parts or "\\" in path or ":" in path
            or not re.fullmatch(r"[\w.-]+", fragment)):
        raise ValueError("공유 가능한 .dev 또는 context 결정 원문의 프로젝트 상대경로#절을 지정하세요.")
    actual = local_file(root, path)
    if parts[0] == ".dev":
        if len(parts) != 3 or parts[1] in {"main", "master", "develop", "trunk"} or parts[2] != "decisions.md":
            raise ValueError("공유 가능한 작업의 decisions.md 또는 context 정책 절을 사용하세요.")
        config = root / ".claude/config.json"
        if config.exists() and json.loads(local_file(root, ".claude/config.json").read_text(encoding="utf-8-sig")).get("devArtifacts") == "local":
            raise ValueError("로컬 전용 결정은 공유 context 정책 절에 승인된 결론만 반영해 연결하세요.")
    if (root / ".git").exists():
        args = ["git", "-c", f"safe.directory={root.as_posix()}", "check-ignore", "-q", "--", path]
        env = {k: v for k, v in os.environ.items() if k not in {"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"}}
        try:
            checked = subprocess.run(args, cwd=root, env=env, capture_output=True, timeout=15)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("결정 위치의 Git 공유 여부를 확인하지 못했습니다.") from exc
        if checked.returncode != 1:
            raise ValueError("Git으로 공유할 수 있는 결정 원문 경로인지 확인하세요.")
    source_text = actual.read_text(encoding="utf-8-sig")
    if not (re.search(r"""\bid=["']""" + re.escape(fragment) + """["']""", source_text)
            or any(re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-") == fragment
                   for heading in re.findall(r"^#{1,6}\s+(.+?)\s*$", source_text, re.M))):
        raise ValueError("지정한 결정 원문의 절이나 앵커를 찾지 못했습니다.")
    return actual, fragment


def decision_link(actual, fragment, relative_to, previous_id):
    link = Path(os.path.relpath(actual, relative_to)).as_posix()
    return f"[{previous_id} 개정 근거]({quote(link, safe='/')}#{quote(fragment)})"


def new_table(text, header, row):
    # 표 전체를 재출력하면 다른 팀원이 쓴 설명·공백·개행까지 바뀐다.
    lines = text.splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if line.lstrip().startswith("|")
                 and [cell.strip() for cell in line.strip().strip("|").split("|")] == header)
    end = start + 2
    while end < len(lines) and lines[end].lstrip().startswith("|"):
        end += 1
    newline = "\r\n" if "\r\n" in lines[start] else "\n"
    if not lines[end-1].endswith("\n"):
        lines[end-1] += newline
    lines.insert(end, "| " + " | ".join(row[k] for k in header) + " |" + newline)
    return "".join(lines)


def append_if_current(path, original, updated):
    if original == updated:
        return
    if original is None:
        path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".gx-revision-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(updated)
        if original is None:
            # 다른 쓰기 주체가 계획을 먼저 만들었으면 덮어쓰지 않는다.
            os.link(temporary, path)
            return
        os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
        if path.is_symlink() or path.read_bytes() != original:
            raise ValueError(f"작업 중 {path.name}이 변경됐습니다. 현재 파일에서 개정을 다시 확인하세요.")
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def propose(plan, args):
    root = args.project_root.resolve(strict=True)
    if not args.domain or not re.fullmatch(r"[^/\\:\r\n|]+", args.domain) or args.domain in (".", ".."):
        raise ValueError("원장이 있는 도메인 이름을 지정하세요.")
    kind = re.fullmatch(r"(N?FR)-[0-9]+", args.revision_of)
    if not kind or any(not s or not s.strip() or s.strip() == "-" or "\n" in s or "\r" in s
                       for s in (args.text, args.ac, args.decision)):
        raise ValueError("완료된 FR/NFR ID, 승인 문장, 관찰할 AC, 결정 근거가 필요합니다.")
    goal, ac = [s.strip().replace("|", "&#124;") for s in (args.text, args.ac)]
    ledger = local_file(root, Path("context") / args.domain / "status.md")
    schedule = root / ".dev/plan.md"
    if schedule.resolve() != schedule:
        raise ValueError("공유 계획표는 프로젝트 안의 일반 파일이어야 합니다.")
    source, anchor = decision_source(root, args.decision)
    ledger_link = decision_link(source, anchor, ledger.parent, args.revision_of)
    work_link = decision_link(source, anchor, schedule.parent, args.revision_of)
    with revision_lock(root) if args.apply else nullcontext():
        ledger_bytes = ledger.read_bytes()
        plan_bytes = schedule.read_bytes() if schedule.exists() else None
        def encoding(data):
            return "utf-8-sig" if data and data.startswith(b"\xef\xbb\xbf") else "utf-8"
        ledger_text = ledger_bytes.decode(encoding(ledger_bytes))
        plan_text = (plan_bytes.decode(encoding(plan_bytes)) if plan_bytes is not None else
                     "# 작업 계획\n\n| " + " | ".join(plan.HEADER) + " |\n|" + "---|" * len(plan.HEADER) + "\n")
        ledger_rows = plan.parse_table(ledger_text, plan.LEDGER_HEADER)
        work_rows = plan.parse_table(plan_text, plan.HEADER, allow_empty=True)
        ids = {r["ID"]: r for r in ledger_rows}
        if len(ids) != len(ledger_rows) or plan.check(work_rows):
            raise ValueError("중복되거나 잘못된 원장·작업 ID를 먼저 해결하세요.")
        if ids.get(args.revision_of, {}).get("상태") != "✅":
            raise ValueError("해당 도메인의 완료된 원장 행만 개정할 수 있습니다.")
        previous = [r for r in ledger_rows if r["요구사항"].endswith(" " + ledger_link)]
        tasks = [r for r in work_rows if r["도메인"] == args.domain and r["작업"].endswith(" " + work_link)]
        if len(previous) > 1 or len(tasks) > 1:
            raise ValueError("같은 결정에 원장이나 후속 작업이 중복 연결돼 있습니다.")
        if previous:
            new_id = previous[0]["ID"]
        elif tasks:
            new_id = tasks[0]["요구사항"]
            if new_id in ids or not re.fullmatch(kind[1] + "-[0-9]+", new_id):
                raise ValueError("기존 후속 W가 가리킨 FR 번호를 재사용할 수 없습니다.")
        else:
            reserved = set(ids) | set(args.reserve_id)
            if any(not re.fullmatch(r"N?FR-[0-9]+", i) for i in reserved):
                raise ValueError("원장이나 추가 예약 ID 형식이 잘못되었습니다.")
            number = max(int(i.split("-")[1]) for i in reserved if i.startswith(kind[1] + "-")) + 1
            new_id = f"{kind[1]}-{number}"
        req = {"ID": new_id, "요구사항": f"{goal} {ledger_link}", "AC": ac, "상태": "⬜", "PR": "-"}
        if previous and any(previous[0][key] != req[key] for key in ("요구사항", "AC")):
            raise ValueError("이 결정에 이미 연결된 기대 동작이 다릅니다. 새 개정 근거를 확인하세요.")
        next_w = max((int(r["ID"][1:]) for r in work_rows), default=0) + 1
        work = {"ID": f"W{next_w:02}", "작업": f"{goal} {work_link}", "도메인": args.domain,
                "요구사항": new_id, "의존": "-", "작업 위치": "-", "상태": "대기"}
        if tasks and (tasks[0]["작업"] != work["작업"] or tasks[0]["요구사항"] != new_id):
            raise ValueError("같은 결정에 연결된 후속 W의 범위가 다릅니다.")
        domains = {path.parent.name for path in (root / "context").glob("*/status.md")}
        other = [r["ID"] for r in work_rows if (not tasks or r["ID"] != tasks[0]["ID"])
                 and r["상태"] != "폐기" and (args.domain, new_id) in plan.requirement_refs(r, domains)]
        if other:
            raise ValueError(f"{new_id}가 다른 작업에도 배정되어 있습니다: {', '.join(other)}")
        if args.apply:
            if not previous:
                updated = new_table(ledger_text, plan.LEDGER_HEADER, req)
                append_if_current(ledger, ledger_bytes, updated.encode(encoding(ledger_bytes)))
            if not tasks:
                updated = new_table(plan_text, plan.HEADER, work)
                append_if_current(schedule, plan_bytes, updated.encode(encoding(plan_bytes)))
        return {"requirement": previous[0] if previous else req, "work": tasks[0] if tasks else work,
                "existing-requirement": bool(previous), "existing-work": bool(tasks), "applied": args.apply}
