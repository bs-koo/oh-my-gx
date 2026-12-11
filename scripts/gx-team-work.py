#!/usr/bin/env python3
"""Git 작업표와 공통 작업 브랜치를 변경하지 않고 확인한다."""

import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess


PLUGIN_ROOT = Path(__file__).resolve().parents[1]
PLAN_PATH = ".dev/plan.md"
OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")


def load_helper(name, relative_path):
    spec = importlib.util.spec_from_file_location(name, PLUGIN_ROOT / relative_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(root, *args):
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never")
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        env.pop(key, None)
    try:
        result = subprocess.run(
            ["git", "-c", f"safe.directory={root.as_posix()}", *args], cwd=root, env=env,
            capture_output=True, timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 128, ""
    return result.returncode, result.stdout.decode("utf-8", errors="replace")


def remote_claim(root, branch):
    ref = f"refs/heads/{branch}"
    status, output = git(root, "ls-remote", "--exit-code", "--heads", "origin", ref)
    if status == 2 and not output:
        return {"status": "absent"}
    fields = output.strip().split("\t")
    if status == 0 and len(fields) == 2 and fields[1] == ref and OID.fullmatch(fields[0]):
        return {"status": "present", "oid": fields[0]}
    return {"status": "unknown"}


def remote_base(root, base, branch):
    if base is None:
        status, output = git(root, "ls-remote", "--symref", "origin", "HEAD")
        name = re.search(r"^ref: refs/heads/([^\t\r\n]+)\tHEAD\r?$", output, re.M)
        if status or not name:
            return {"status": "unknown"}
        base = name[1]
    if base == branch or base.startswith("-") or git(root, "check-ref-format", f"refs/heads/{base}")[0]:
        raise ValueError("공통 작업 브랜치와 구별되는 실제 기준 브랜치 이름을 지정하세요.")
    tip = remote_claim(root, base)
    if tip["status"] != "present":
        return {"status": "unknown", "branch": base}
    oid = tip["oid"]
    status, _ = git(root, "merge-base", "--is-ancestor", oid, "HEAD")
    result = {"branch": base, "oid": oid}
    if status:
        return {**result, "status": "sync-required"}
    status, text = git(root, "show", f"{oid}:{PLAN_PATH}")
    return {**result, "status": "current", "plan": text} if not status else {**result, "status": "plan-unavailable"}


def plan_is_dirty(root):
    status, result = git(root, "status", "--porcelain=v1", "-z", "--", PLAN_PATH)
    if status:
        raise ValueError("계획표의 Git 상태를 확인하지 못했습니다.")
    return bool(result)


def read_plan(root):
    path = root / PLAN_PATH
    if path.resolve() != path or path.is_symlink():
        raise ValueError("계획표가 작업 트리의 일반 파일인지 확인하세요.")
    with path.open(encoding="utf-8", newline="") as stream:
        return stream.read()


def plan_rows(text, work_id):
    plan = load_helper("gx_team_plan", ".claude/skills/gx-context/scripts/plan.py")
    rows = plan.parse_table(text, plan.HEADER)
    errors = plan.check(rows)
    if errors:
        raise ValueError("; ".join(errors))
    selected = next((row for row in rows if row["ID"] == work_id), None)
    if selected is None:
        raise ValueError(f"계획표에 {work_id}이(가) 없습니다.")
    predecessors = {item.strip() for item in re.split("[,·]", selected["의존"])}
    incomplete = [row["ID"] for row in rows if row["ID"] in predecessors and row["상태"] != "완료"]
    return selected, incomplete


def selected_row_only(before, after, work_id):
    """Git의 계획표와 작업본 사이에 선택한 기존 W 행만 바뀌었는지 확인한다."""
    old, _ = plan_rows(before, work_id)
    new, _ = plan_rows(after, work_id)
    if old == new or any(old[key] != new[key] for key in old if key not in ("작업 위치", "상태")):
        return False
    row = re.compile(r"^\s*\|\s*" + re.escape(work_id) + r"\s*\|")
    before_lines, after_lines = before.splitlines(), after.splitlines()
    before_positions = [index for index, line in enumerate(before_lines) if row.match(line)]
    after_positions = [index for index, line in enumerate(after_lines) if row.match(line)]
    if len(before_positions) != 1 or before_positions != after_positions:
        return False
    position = before_positions[0]
    return before_lines[:position] == after_lines[:position] and before_lines[position + 1:] == after_lines[position + 1:]


def current_branch(root):
    """현재 브랜치 이름. detached HEAD이거나 확인하지 못하면 None.

    --short는 같은 이름의 태그가 있으면 heads/<브랜치>를 돌려줘 실행 기록(.dev/<브랜치>)과 소유 판정을 놓친다 —
    전체 이름에서 refs/heads/를 뗀다. 첫 커밋 전이면 rev-parse가 HEAD를 풀지 못하므로 symbolic-ref로 읽는다.
    """
    status, ref = git(root, "rev-parse", "--symbolic-full-name", "HEAD")
    if status:
        status, ref = git(root, "symbolic-ref", "-q", "HEAD")
    ref = ref.strip()
    return ref[len("refs/heads/"):] if not status and ref.startswith("refs/heads/") else None


def existing_run(root, current, work_id, run_id):
    if not current or not run_id:
        return {}
    path = root / ".dev" / current.replace("/", "-") / "state.md"
    if path.resolve() != path or not path.is_file():
        return {}
    routing = load_helper("gx_team_routing", "scripts/gx-work.py")
    fields = routing.state_fields(path)
    if (fields.get("pipeline"), fields.get("branch"), fields.get("work-id"), fields.get("run-id")) != (
        "gx-tdd", current, work_id, run_id,
    ):
        return {}
    return fields


def next_action(row, predecessors, execution_status, owner, remote, dirty):
    if execution_status == "cancelled":
        return "cancelled"
    if predecessors or row["상태"] == "폐기":
        return "blocked"
    if remote == "present" and owner != "same-run":
        return "assignment-unconfirmed"
    if execution_status in {"in_progress", "completed"}:
        return "resume-shared" if owner == "same-run" else "resume-local"
    if row["상태"] != "대기" or row["작업 위치"] != "-":
        return "assignment-unconfirmed"
    if dirty:
        return "plan-dirty"
    if remote == "unknown":
        return "remote-unconfirmed"
    return "start" if remote == "absent" else "start-local"


def ownership(root, branch, current, remote, work_id, run_id, claim_commit):
    if remote["status"] != "present":
        return "unconfirmed"
    if branch != current or not run_id or not claim_commit or not OID.fullmatch(claim_commit):
        return "other-or-unconfirmed"
    status, body = git(root, "show", "-s", "--format=%B", claim_commit)
    marker = f"GX-Work-Run: {work_id} {run_id}"
    if status or marker not in body.splitlines():
        return "other-or-unconfirmed"
    for target in ("HEAD", remote["oid"]):
        status, _ = git(root, "merge-base", "--is-ancestor", claim_commit, target)
        if status:
            return "other-or-unconfirmed"
    return "same-run"


def inspect(root, work_id, branch=None, run_id=None, claim_commit=None, check_change=False, base=None):
    root = root.resolve(strict=True)
    status, top = git(root, "rev-parse", "--show-toplevel")
    if status or Path(top.strip()).resolve() != root:
        raise ValueError("소비 Git 저장소의 확인된 최상위 경로를 넘기세요.")
    if not re.fullmatch(r"W[0-9]{2,}", work_id):
        raise ValueError("작업 ID는 W와 두 자리 이상 숫자로 작성하세요.")
    if run_id is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{2,79}", run_id):
        raise ValueError("run-id 형식이 잘못되었습니다.")
    current = current_branch(root)
    remote = {"status": "not-requested"}
    if branch is not None:
        status, _ = git(root, "check-ref-format", f"refs/heads/{branch}")
        if status or branch.startswith("-") or branch in {"main", "master", "develop", "trunk"}:
            raise ValueError("확인할 공통 작업 브랜치 이름이 잘못되었습니다.")
        remote = remote_claim(root, branch)
    after = read_plan(root)
    row, incomplete = plan_rows(after, work_id)
    state = existing_run(root, current, work_id, run_id)
    if claim_commit is not None and claim_commit != state.get("claim-commit"):
        raise ValueError("착수 커밋이 현재 실행의 기록과 다릅니다.")
    owner = ownership(root, branch, current, remote, work_id, run_id, state.get("claim-commit"))
    dirty = plan_is_dirty(root)
    action = next_action(row, incomplete, state.get("status"), owner, remote["status"], dirty)
    shared_base = {"status": "not-requested"}
    if base and not branch:
        raise ValueError("--base는 공통 작업 브랜치를 지정한 조회에만 사용할 수 있습니다.")
    if branch:
        shared_base = remote_base(root, base, branch)
        if shared_base["status"] == "current":
            try:
                shared_row, shared_incomplete = plan_rows(shared_base.pop("plan"), work_id)
            except ValueError:
                shared_base["status"] = "plan-unavailable"
            else:
                shared_base.update({"row": shared_row, "incomplete-predecessors": shared_incomplete})
                if shared_row["상태"] == "폐기" or shared_incomplete:
                    shared_base["status"] = "blocked"
                elif shared_row["상태"] != "대기" or shared_row["작업 위치"] != "-":
                    shared_base["status"] = "assigned-or-completed"
                elif any(shared_row[key] != row[key] for key in row if key not in ("상태", "작업 위치")):
                    shared_base["status"] = "scope-changed"
        if shared_base["status"] != "current" and action not in ("cancelled", "blocked", "resume-shared"):
            action = "base-" + shared_base["status"]
    result = {
        "work-id": work_id, "row": row, "incomplete-predecessors": incomplete,
        "current-branch": current, "coordination-branch": branch, "remote": remote,
        "ownership": owner, "plan-dirty": dirty,
        "base": shared_base, "action": action,
    }
    if check_change:
        status, before = git(root, "show", "HEAD:" + PLAN_PATH)
        result["selected-row-only"] = status == 0 and selected_row_only(before, after, work_id)
        previous = plan_rows(before, work_id)[0] if result["selected-row-only"] else {}
        status, _ = git(root, "diff", "--cached", "--quiet", "--", PLAN_PATH)
        result["plan-index-clean"] = status == 0
        result["claim-ready"] = (result["selected-row-only"] and result["plan-index-clean"]
                                 and remote["status"] == "absent" and shared_base["status"] == "current"
                                 and previous.get("상태") == "대기" and previous.get("작업 위치") == "-"
                                 and not incomplete and row["상태"] == "진행" and row["작업 위치"] == branch)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inspect"])
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--work-id", required=True)
    parser.add_argument("--branch")
    parser.add_argument("--base", help="공통 작업을 병합할 origin 브랜치 (기본값은 원격 HEAD)")
    parser.add_argument("--run-id")
    parser.add_argument("--claim-commit")
    parser.add_argument("--check-change", action="store_true")
    args = parser.parse_args()
    try:
        result = inspect(args.project_root, args.work_id, args.branch,
                         args.run_id, args.claim_commit, args.check_change, args.base)
    except (OSError, ValueError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=True))
        return 2
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
