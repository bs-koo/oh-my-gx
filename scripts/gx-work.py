#!/usr/bin/env python3
"""gx-work의 진행 중 작업 확인(route)과 작업 취소(cancel). 입력을 읽고 stdout JSON만 반환한다.

오류는 모두 stdout JSON({"error": ...})과 exit 2다. route는 파일을 쓰지 않고, cancel만 state.md·decisions.md를 쓴다.
"""

import argparse
import datetime
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


INTENTS = ("implement", "resume")
ENDPOINTS = ("verify", "commit", "pr")
DEFAULT_ENDPOINT = "verify"
# v3 계획 전용 실행이 남긴 읽기 전용 종료점. 저장된 state.md에서만 받아들이고 요청 값으로는 받지 않는다.
SAVED_ENDPOINTS = ("understand", "plan") + ENDPOINTS
# .dev/.active 첫 줄 해석은 .claude/hooks/capture_decision.py와 같다.
ACTIVE_SLUG = re.compile(r"[A-Za-z0-9._-]+")
SEMVER = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
# 기존 기록을 두고 새 범위로 시작하는 방법. 별개 작업(scope-review-required)과 구버전 기록(migration-required) 안내가 같이 쓴다.
NEW_SCOPE = ("기존 기록·질문·잠금은 그대로 두고 새 범위로 시작하세요. git: 미커밋 변경이 없으면 베이스 브랜치로 돌아가 "
             "새 브랜치를 만들고, 미커밋 변경이 있으면 그 변경이 따라오지 않도록 "
             "`git worktree add <경로> -b <새 브랜치> <베이스>`로 새 워크트리를 직접 만드세요. 그 위치에서 "
             "`/oh-my-gx:gx-work <새 목표>`로 "
             "새 브랜치·새 run-id로 시작합니다. SVN: 새 목표를 `--slug <새 slug>`로 시작합니다. 이 검사는 그 slug의 "
             "기록에만 적용되고 gx-tdd가 `.dev/.active`를 새 slug로 바꿉니다.")
LEGACY_NOTE = " 같은 브랜치·slug에서 전환을 다시 요청하면 같은 판정으로 돌아옵니다. 구버전 PRD·AC·커밋은 근거 문서로만 연결합니다."
SCOPE_REVIEW = ("요청 목표가 진행 중 작업의 목표와 다릅니다. 같은 기능의 후속 요청이면 이 브랜치에서 묻지 않고 이어갑니다. "
                "다른 기능이면 " + NEW_SCOPE)
# state.md는 모델이 쓴다. pipeline 줄이 빠지면 훅·검증도 그 작업을 찾지 못하므로 구버전으로 다루되 고칠 방법을 알린다.
MISSING_PIPELINE = ("state.md 첫 상태 블록에 `pipeline` 줄이 없어 어떤 실행인지 정할 수 없습니다. 이 브랜치의 gx-tdd "
                    "작업이면 `pipeline: gx-tdd` 줄을 넣고 다시 요청하세요(훅과 검증도 이 줄로 작업을 찾습니다).")

# 무인 반복(Ralph) 실행을 명시한 요청만 막는다. 토큰 뒤에 부정·질문·관리·이관 표현이 오면 실행 요청으로 보지 않는다.
RALPH_RUN = re.compile(r"(?<![\w-])(?:--ralph|/?(?:oh-my-gx:)?gx-ralph(?:-iterate)?)(?![\w-])"
                       r"|랄프로|ralph로|무인\s*루프로|(?:^|(?<=랄프)|(?<=ralph)|(?<=무인))\s*루프\s*돌려", re.I)
NOT_RUN = re.compile(r"^\W*(?:에서|부터)|지\s*(?:말|않)|없이|빼|제외|[하했돌쓰썼리]던|제거|삭제|폐지|설명|수정|정리|지워|지우"
                     r"|없애|알려|확인|조회|찾|검색|검토|분석|보여|읽|뭐|무엇|왜|어떻게|어디|언제|무슨|어떤|옵션|문구|파일")


class InputError(ValueError):
    """사용자에게 그대로 보여줄 입력·상태 오류."""


class JsonArgumentParser(argparse.ArgumentParser):
    """인자 오류도 stdout JSON(exit 2)으로 돌려주도록 예외로 바꾼다."""

    def error(self, message):
        raise InputError(f"인자 오류: {message}. 사용법: {' '.join(self.format_usage().split())}")


def text(value):
    return isinstance(value, str) and bool(value.strip())


def shown(value):
    rendered = repr(value) if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return rendered if len(rendered) <= 120 else rendered[:117] + "..."


def field_error(field, value, expected, where=""):
    location = f" ({where})" if where else ""
    return InputError(f"{field} 값 {shown(value)}이(가) 올바르지 않습니다{location}. 기대: {expected}")


def read_text(path, label):
    """UTF-8(BOM 허용)만 읽는다. UTF-16 등은 추측하지 않고 다시 저장하도록 알린다."""
    data = Path(path).read_bytes()
    if data.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in data:
        raise InputError(f"{label}이(가) UTF-16 등 UTF-8이 아닌 인코딩입니다: {path}. BOM 없는 UTF-8로 다시 저장하세요")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise InputError(f"{label}을(를) UTF-8로 읽을 수 없습니다: {path} ({error.start}바이트). "
                         "BOM 없는 UTF-8로 저장하세요") from error


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InputError(f"JSON 중복 키 {key!r}")
        result[key] = value
    return result


def read_json(path, label):
    try:
        return json.loads(read_text(path, label), object_pairs_hook=_unique_pairs)
    except RecursionError as error:
        raise InputError(f"{label} JSON 중첩이 너무 깊습니다: {path}") from error
    except InputError as error:
        if str(error).startswith("JSON 중복 키"):
            raise InputError(f"{label}에 {error}가 있습니다: {path}. 같은 키는 한 번만 씁니다") from error
        raise
    except json.JSONDecodeError as error:
        raise InputError(f"{label} JSON 구문 오류: {path} ({error.lineno}행 {error.colno}열, {error.msg})") from error


def same_path(first, second):
    try:
        return os.path.samefile(first, second)
    except OSError:
        return os.path.normcase(str(first)) == os.path.normcase(str(second))


def retired_ralph_request(value):
    """절(그리고·하고·쉼표로 나눔)마다 실행 토큰을 찾는다. 경로·파일명의 일부이거나 같은 절에서 뒤에 NOT_RUN 표현이 오면 넘긴다."""
    if not isinstance(value, str):
        return False
    for clause in re.split(r"[;,\n]|그리고|하고\s*", value):
        for match in RALPH_RUN.finditer(clause):
            before, after = clause[:match.start()], clause[match.end():]
            if before[-1:] in ("/", "\\", ".") or after[:1] in ("/", "\\") or re.match(r"\.\w", after):
                continue
            if not NOT_RUN.search(after):
                return True
    return False


def scalar(raw):
    """YAML 한 줄 스칼라: 따옴표를 풀고 따옴표 밖의 ` #` 주석을 지운다."""
    raw = raw.strip()
    if raw.startswith('"'):
        match = re.match(r'"((?:[^"\\]|\\.)*)"', raw)
        if match:
            try:
                return json.loads(match.group(0))
            except ValueError:
                return match.group(1)
    if raw.startswith("'"):
        match = re.match(r"'((?:[^']|'')*)'", raw)
        if match:
            return match.group(1).replace("''", "'")
    return re.split(r"[ \t]#", raw, maxsplit=1)[0].strip()


STATE_KEY = re.compile(r"([a-z][a-z0-9-]*):[ \t]*(.*)$")


def _state_block(lines, fenced, declarations=None):
    """최상위 `키: 값` 줄을 읽는다. 구분선 안(fenced)이면 닫는 줄까지, 아니면 키가 아닌 첫 줄까지."""
    fields, lists, current = {}, {}, None
    for line in lines:
        stripped = line.strip()
        if stripped in ("---", "...") or (fenced and stripped.startswith("```")):
            break
        if not stripped or stripped.startswith("#"):
            continue
        if line[:1] in (" ", "\t"):
            item = re.match(r"-[ \t]*(.*)$", stripped)
            if current and item:
                lists[current].append(scalar(item.group(1)))
            else:
                current = None
            continue
        match = STATE_KEY.match(line)
        if not match:
            if fenced:
                current = None
                continue
            break
        key, raw = match.groups()
        current = None
        if declarations is not None:
            declarations.setdefault(key, []).append(scalar(raw))
        if key in fields or key in lists:
            continue
        if raw.strip():
            fields[key] = scalar(raw)
        else:
            lists[key], current = [], key
    for key, items in lists.items():
        fields[key] = "[" + ", ".join(items) + "]" if items else ""
    return fields


def state_fields(path, declarations=None):
    """state.md 첫 상태 블록의 최상위 키만 읽는다.

    앞쪽 빈 줄·`#` 제목을 건너뛰고, 여는 구분선(`---` 또는 ```yaml 펜스)이 있으면 닫는 줄까지 읽는다.
    들여쓴 하위 블록(phases·steps·execution-log)은 무시하고 같은 키가 다시 나오면 처음 값을 쓴다.
    블록 목록(flags:\\n  - --ralph)은 "[a, b]"로 합친다. 그 블록에서 `pipeline`·`status`를 못 찾으면
    (본문 뒤에 상태를 적은 형식 등) 훅처럼 파일 전체의 최상위 `키: 값` 줄을 처음 값으로 읽는다.
    """
    lines = read_text(path, "state.md").splitlines()
    index = 0
    while index < len(lines) and (not lines[index].strip() or lines[index].lstrip().startswith("#")):
        index += 1
    fenced = index < len(lines) and (lines[index].strip() == "---" or lines[index].strip().startswith("```"))
    fields = _state_block(lines[index + 1:] if fenced else lines[index:], fenced, declarations)
    if "pipeline" not in fields and "status" not in fields:
        fallback = {}
        if declarations is not None:
            declarations.clear()
        for line in lines:
            match = STATE_KEY.match(line)
            if match and match.group(2).strip():
                key, raw = match.groups()
                value = scalar(raw)
                if declarations is not None:
                    declarations.setdefault(key, []).append(value)
                fallback.setdefault(key, value)
        fields = {**fallback, **fields}
    return fields


def owns_state(branch, recorded, list_branches):
    """슬래시를 대시로 만든 기존 폴더에서 다른 브랜치의 결정을 재사용하지 않는다."""
    if recorded:
        return recorded == branch
    slug = branch.replace("/", "-")
    return "-" not in slug or not any(name != branch and name.replace("/", "-") == slug
                                      for name in list_branches())


def load_settings(root):
    config = root / ".claude" / "config.json"
    try:
        settings = json.loads(read_text(config, "config.json")) if config.is_file() else {}
    except (OSError, ValueError):
        settings = {}
    return settings if isinstance(settings, dict) else {}


def detect_projects(root, types):
    """verify가 쓰는 scripts/gx-test-plan.py discover를 그대로 불러 같은 기준으로 프로젝트 타입을 감지한다."""
    spec = importlib.util.spec_from_file_location("gx_work_test_plan", Path(__file__).with_name("gx-test-plan.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.discover(root, types)


def setup_issue(root):
    """새 실행 전 설정 상태: config 파일 존재·JSON 객체 여부와 프로젝트 타입 감지
    (gx-test-plan.py discover: 이름 패턴은 파일 이름, `/`가 든 패턴은 저장소 상대경로로 비교).
    문제 없으면 None, 있으면 (판정 코드, 설명)."""
    config = root / ".claude" / "config.json"
    if not config.is_file():
        return "config-missing", ".claude/config.json이 없습니다"
    try:
        settings = json.loads(read_text(config, "config.json"))
    except (OSError, ValueError):
        settings = None
    if not isinstance(settings, dict):
        return "config-invalid", ".claude/config.json이 손상되었습니다(JSON 객체가 아님)"
    types = settings.get("projectTypes")
    detail = "projectTypes가 비어 있음"
    if isinstance(types, dict) and types:
        try:
            detect_projects(root, types)
            return None
        except (OSError, ValueError, TypeError, AttributeError) as error:
            detail = str(error) or type(error).__name__
    return "project-type-unregistered", f"이 프로젝트에 맞는 projectTypes(detect 감지 파일)가 등록되어 있지 않습니다({detail})"


def workflow_defaults(settings):
    """config workflowDefaults.stopAt이 허용값이면 route defaults로 싣고, 허용값이 아니면 notices로 알린다.

    workflowDefaults의 다른 키(mode·modelProfile·executionMethod)와 최상위 modelProfile은 읽지 않는다.
    """
    defaults, notices = {}, []
    configured = settings.get("workflowDefaults", {})
    if not isinstance(configured, dict):
        notices.append(f"config workflowDefaults {shown(configured)}은(는) 객체가 아니라 무시합니다")
        configured = {}
    value = configured.get("stopAt")
    if value in ENDPOINTS:
        defaults["stop-at"] = value
    elif value not in (None, ""):
        notices.append(f"config workflowDefaults.stopAt 값 {shown(value)}은(는) 허용값({'|'.join(ENDPOINTS)})이 "
                       "아니라 무시합니다")
    return defaults, notices


def plugin_version(directory):
    try:
        data = json.loads((directory / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    version = data.get("version") if isinstance(data, dict) else None
    match = SEMVER.fullmatch(version) if isinstance(version, str) else None
    return tuple(int(part) for part in match.groups()) if match else None


def update_notices(plugin_root=None):
    """플러그인 캐시(<상위>/<semver>/)에서 로드된 판보다 높은 판이 형제 디렉토리로 설치돼 있으면 안내한다.

    로드된 루트 이름이 semver가 아니면(개발 체크아웃 등 캐시 형식이 아님) 조용히 넘어간다.
    """
    root = Path(plugin_root) if plugin_root is not None else Path(__file__).resolve().parents[1]
    try:
        current = plugin_version(root)
        if current is None or not SEMVER.fullmatch(root.name):
            return []
        newest = current
        for sibling in root.parent.iterdir():
            if sibling.name != root.name and SEMVER.fullmatch(sibling.name) and sibling.is_dir():
                version = plugin_version(sibling)
                newest = max(newest, version) if version else newest
    except OSError:
        return []
    if newest == current:
        return []
    return [f"새 판 {'.'.join(map(str, newest))}가 설치되어 있습니다. Claude Code는 /reload-plugins, Codex는 새 세션으로 "
            f"다시 시작하세요(현재 로드된 판 {'.'.join(map(str, current))})"]


def git(root, safe_directory, *args):
    """git을 실행한다. 소유권 예외는 확인된 프로젝트 경로 하나에만 명령별 -c로 준다."""
    command = ["git"] + (["-c", f"safe.directory={safe_directory}"] if safe_directory else []) + list(args)
    # 'not a git repository' 판별이 번역 메시지에 흔들리지 않도록 메시지 언어를 고정한다.
    environment = {**os.environ, "LC_ALL": "C", "LANGUAGE": "C"}
    return subprocess.run(command, cwd=root, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=environment)


def git_failure(result, action):
    detail = (result.stderr or result.stdout or "").strip().splitlines()
    first = detail[0] if detail else f"exit {result.returncode}"
    return InputError(f"git {action} 실패: {first}. 상태 없음으로 추측하지 않고 멈춥니다. Codex 샌드박스의 소유권 "
                      "불일치(dubious ownership)라면 확인된 프로젝트 경로로 --git-safe-directory <프로젝트 루트>를 지정하세요")


def svn_root(start):
    """가장 가까운 .svn 작업 사본 루트. svn 명령이 되면 wc-root를 우선한다."""
    marker = next((parent for parent in (start, *start.parents) if (parent / ".svn").is_dir()), None)
    if marker is None:
        return None
    try:
        result = subprocess.run(["svn", "info", "--non-interactive", "--show-item", "wc-root"], cwd=start,
                                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        if result.returncode == 0 and result.stdout.strip():
            return Path(result.stdout.strip()).resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    return marker


def project_layout(project_root, git_safe_directory=None):
    """gx-tdd와 같은 규칙으로 루트·VCS를 정한다: config vcs > git toplevel > SVN wc-root > 입력 경로."""
    requested = Path(project_root).resolve()
    if not requested.is_dir():
        raise field_error("project-root", str(project_root), "존재하는 프로젝트 디렉터리")
    safe = None
    if git_safe_directory is not None:
        if not same_path(Path(git_safe_directory).resolve(), requested):
            raise field_error("git-safe-directory", str(git_safe_directory),
                              f"확인된 project-root와 같은 경로({requested})")
        safe = requested.as_posix()
    layout = {"requested": requested, "root": requested, "vcs": None, "safe": safe}
    if load_settings(requested).get("vcs") == "svn":
        return {**layout, "root": svn_root(requested) or requested, "vcs": "svn"}
    try:
        result = git(requested, safe, "rev-parse", "--show-toplevel")
    except FileNotFoundError:
        result = None
    if result is not None and result.returncode == 0 and result.stdout.strip():
        return {**layout, "root": Path(result.stdout.strip()).resolve(), "vcs": "git"}
    if result is not None and "not a git repository" not in (result.stderr or "").lower():
        raise git_failure(result, "저장소 확인(rev-parse --show-toplevel)")
    root = svn_root(requested)
    return {**layout, "root": root, "vcs": "svn"} if root is not None else layout


def active_pointer(root):
    """capture_decision.py와 같게 첫 줄만 slug로 본다. 비었으면 None, 안전하지 않으면 trunk."""
    path = root / ".dev" / ".active"
    if not path.is_file():
        return None
    lines = read_text(path, ".dev/.active").splitlines()
    first = lines[0] if lines else ""
    if not first.strip():
        return None
    if ACTIVE_SLUG.fullmatch(first) and first != "." and ".." not in first and not first.endswith("."):
        return first
    return "trunk"


def safe_slug(value):
    return isinstance(value, str) and bool(ACTIVE_SLUG.fullmatch(value)) and value != "." \
        and ".." not in value and not value.endswith(".")


def active_state(layout, slug=None):
    """현재 state를 읽고, SVN 활성 포인터가 없고 후보가 여럿이면 선택만 요청한다.

    SVN에서 slug를 명시하면 .dev/.active와 후보 탐색을 쓰지 않고 그 slug의 기록만 검사한다.
    """
    root = layout["root"]
    if not (root / ".dev").resolve().is_relative_to(root):
        raise InputError("작업 디렉터리(.dev)가 프로젝트 밖을 가리킵니다")
    if slug is not None and layout["vcs"] != "svn":
        raise InputError("--slug는 SVN 작업 사본에서만 씁니다. git은 현재 브랜치가 작업 디렉터리를 정합니다")
    if layout["vcs"] == "svn":
        slug = slug or active_pointer(root)
        if not slug:
            candidates = []
            for path in sorted((root / ".dev").glob("*/state.md")):
                if not path.resolve().is_relative_to((root / ".dev").resolve()):
                    raise InputError("활성 작업 경로가 .dev 밖을 가리킵니다")
                if state_fields(path).get("status") == "in_progress":
                    candidates.append(str(path.resolve()))
            questions = []
            for path in sorted((root / ".dev").glob("*/pending-question.json")):
                if not path.resolve().is_relative_to(root):
                    raise InputError("질문 기록이 프로젝트 밖을 가리킵니다")
                questions.append(str(path.resolve()))
            locks = []
            for path in sorted((root / ".dev").glob("*/ralph.lock")):
                if not path.resolve().is_relative_to((root / ".dev").resolve()):
                    raise InputError("잠금 기록이 .dev 밖을 가리킵니다")
                locks.append(str(path.parent.resolve() / path.name))
            directories = sorted({str(Path(path).parent) for path in candidates + questions + locks})
            if len(directories) > 1:
                return {"resume-candidates": candidates, "pending-candidates": questions,
                        "lock-candidates": locks, "work-candidates": directories}, None
            if candidates:
                path = Path(candidates[0])
                return state_fields(path), str(path)
            if questions:
                return {"work-directory": str(Path(questions[0]).parent)}, None
            if locks:
                return {"work-directory": str(Path(locks[0]).parent)}, None
        slug = slug or "trunk"
    elif layout["vcs"] == "git":
        result = git(root, layout["safe"], "branch", "--show-current")
        if result.returncode != 0:
            raise git_failure(result, "현재 브랜치 확인(branch --show-current)")
        branch = result.stdout.strip()
        if not branch:
            return {"detached-head": True}, None
        slug = branch.replace("/", "-")
    else:
        return {}, None
    directory = (root / ".dev" / slug).resolve()
    if not directory.is_relative_to(root) or not directory.is_relative_to((root / ".dev").resolve()):
        raise InputError("활성 작업 경로가 .dev 밖을 가리킵니다")
    path = directory / "state.md"
    if not path.exists():
        return {"work-directory": str(directory)}, None
    if not path.resolve().is_relative_to(root):
        raise InputError("실행 상태가 프로젝트 밖을 가리킵니다")
    declarations = {}
    fields = state_fields(path, declarations)
    if layout["vcs"] == "git":
        def branches():
            result = git(root, layout["safe"], "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads")
            if result.returncode:
                raise git_failure(result, "상태 파일의 브랜치 확인")
            return result.stdout.splitlines()
        if len(declarations.get("branch", [])) > 1 or not owns_state(branch, fields.get("branch"), branches):
            raise InputError("같은 .dev 경로에 다른 브랜치의 기록이 있습니다. 원래 브랜치를 확인해 기록을 이관하세요")
    return fields, str(path)


def scope_closed(fields):
    """이전 gx-tdd는 범위가 철회돼도 작업 상태를 진행 중으로 보관했다."""
    return fields.get("scope-status") == "closed" or fields.get("current-step") == "범위 종료 확인"


def elsewhere_candidates(layout, current):
    """현재 위치에 진행 중 실행이 없을 때 다른 slug·워크트리의 진행 중 gx-tdd 실행을 읽기만 해서 찾는다.

    이 체크아웃의 .dev/*/state.md와 `git worktree list --porcelain`의 각 워크트리 .dev/*/state.md를 본다.
    같은 run이 여러 곳에 있으면 그 브랜치가 체크아웃된 워크트리의 기록을 쓴다. git 실패는 이 체크아웃만 본다.
    git은 그 브랜치가 로컬 또는 원격 추적 ref(refs/remotes, 네트워크 조회 없음)에 있을 때만 후보로 낸다.
    머지 뒤 지워진 브랜치의 기록은 이어갈 곳이 없다. ref 조회가 실패하면 이 거르기를 하지 않는다.
    """
    root, worktrees, branches = layout["root"], [], None
    if layout["vcs"] == "git":
        result = git(root, layout["safe"], "worktree", "list", "--porcelain")
        for record in result.stdout.split("\n\n") if result.returncode == 0 else ():
            lines = record.splitlines()
            path = next((line[9:] for line in lines if line.startswith("worktree ")), None)
            branch = next((line[18:] for line in lines if line.startswith("branch refs/heads/")), None)
            if path and "bare" not in lines:
                worktrees.append((Path(path).resolve(), branch))
        refs = git(root, layout["safe"], "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes")
        if refs.returncode == 0:
            branches = {ref[11:] for ref in refs.stdout.splitlines() if ref.startswith("refs/heads/")}
            branches |= {ref.split("/", 3)[3] for ref in refs.stdout.splitlines()
                         if ref.startswith("refs/remotes/") and ref.count("/") >= 3}
    if not any(same_path(path, root) for path, _ in worktrees):
        worktrees.insert(0, (root, None))
    chosen = {}
    for worktree, branch in worktrees:
        for path in sorted((worktree / ".dev").glob("*/state.md")) if worktree.is_dir() else ():
            if current is not None and same_path(path.parent, current):
                continue
            try:
                fields = state_fields(path)
            except (OSError, ValueError):
                continue
            if fields.get("pipeline") != "gx-tdd" or fields.get("status") != "in_progress" or scope_closed(fields):
                continue
            own = branch is not None and branch.replace("/", "-") == path.parent.name
            name = fields.get("branch") or (branch if own else None)
            if branches is not None and name not in branches:
                continue
            checkout =next((place for place, held in worktrees if name and held == name), None)
            candidate = {"branch": name, "slug": path.parent.name, "worktree": str(checkout) if checkout else None,
                         "state-file": str(path.resolve()), "run-id": fields.get("run-id"),
                         "work-id": fields.get("work-id"), "goal": fields.get("goal", fields.get("args")),
                         "stop-at": fields.get("stop-at"), "current-step": fields.get("current-step")}
            key = fields.get("run-id") or candidate["state-file"]
            if key not in chosen or (own and not chosen[key][0]):
                chosen[key] = (own, candidate)
    return [candidate for _, candidate in chosen.values()]


def requested_here(candidate, goal):
    """새 구현 요청이 다른 위치의 진행 중 실행과 같은 일인지: 같은 목표 문장이거나 같은 W ID를 말한다."""
    if not text(goal):
        return False
    words = re.findall(r"(?<![A-Za-z0-9_-])W[0-9]{2,}(?![A-Za-z0-9_-])", goal)
    return candidate["goal"] == goal or (candidate["work-id"] is not None and candidate["work-id"] in words)


def question_file(path, label):
    value = read_json(path, label)
    if not isinstance(value, dict):
        raise InputError(f"{label} 형식 오류: JSON 객체가 아닙니다 ({path})")
    return value


def route(project_root, intent, stop_at=None, goal="", git_safe_directory=None, slug=None):
    if intent not in INTENTS:
        raise field_error("intent", intent, "|".join(INTENTS))
    if stop_at is not None and stop_at not in ENDPOINTS:
        raise field_error("stop-at", stop_at, "|".join(ENDPOINTS))
    if slug is not None and not safe_slug(slug):
        raise field_error("slug", slug, "영문·숫자·._- 조합(., .. 포함·마침표로 끝남 불가), gx-tdd가 `.dev/.active`에 "
                                        "쓰는 SVN 작업 slug")
    layout = project_layout(project_root, git_safe_directory)
    root = layout["root"]
    state, state_file = active_state(layout, slug)
    defaults, notices = workflow_defaults(load_settings(root))
    # 새 실행의 종료점: 요청 > config workflowDefaults.stopAt > verify. 진행 중 실행은 저장된 값을 쓴다.
    endpoint = stop_at or defaults.get("stop-at") or DEFAULT_ENDPOINT
    base = {"requested-goal": goal, "requested-stop-at": stop_at, "project-root": str(root),
            "defaults": defaults, "notices": update_notices() + notices}
    if not same_path(root, layout["requested"]):
        base["requested-project-root"] = str(layout["requested"])
    if slug is not None:
        base["requested-slug"] = slug
    if state.pop("detached-head", False):
        return {**base, "detached-head": True, "action": "detached-head", "goal": goal,
                "stop-at": endpoint, "run-id": None, "state-file": None, "existing-pipeline": None,
                "reason": "브랜치가 없는 HEAD(detached)라 이어갈 작업을 정할 수 없습니다. 읽기 전용으로 보고만 하고 "
                          "체크아웃·브랜치 생성은 사용자가 정합니다."}
    directory = Path(state_file).parent if state_file else Path(state["work-directory"]) if state.get("work-directory") else None
    locked = bool(directory and (directory / "ralph.lock").exists())
    active = state.get("status") == "in_progress"
    pipeline = state.get("pipeline")
    retired_flags = bool(re.search(r"(?<![\w-])(?:--)?ralph(?![\w-])", state.get("flags", ""), re.I))
    retired = active and (pipeline == "gx-ralph" or retired_flags)
    legacy = active and not retired and pipeline != "gx-tdd"
    saved_goal = state.get("goal", state.get("args", goal))
    saved_stop = state.get("stop-at", endpoint)

    # 미응답 질문은 진행 중 gx-tdd 실행 또는 state 없는 작업의 것만 기다린다. 완료·구버전 실행의 질문은 알리기만 한다.
    pending = directory / "pending-question.json" if directory else None
    question, awaitable = {}, False
    if pending is not None and pending.exists():
        if not pending.resolve().is_relative_to(root):
            raise InputError("질문 기록이 프로젝트 밖을 가리킵니다")
        if state_file is None or (active and pipeline == "gx-tdd" and not scope_closed(state)):
            try:
                question = question_file(pending, "질문 기록(pending-question.json)")
            except InputError as error:
                raise InputError(f"{error}. 형식이 깨진 질문 기록은 실제 사용자 결정이 있을 때 codex-question.py discard "
                                 f"--dev-dir {pending.parent.relative_to(root).as_posix()} --reason \"<근거>\"로 "
                                 "원문을 보관한 뒤 해제할 수 있습니다") from error
            awaitable = True
            base.update({"pending-question-file": str(pending),
                         "pending-goal": question.get("goal") or (state.get("goal") if state_file else None),
                         "pending-run-id": question.get("run_id") or (state.get("run-id") if state_file else None),
                         "pending-phase": question.get("phase"),
                         "pending-question-set-id": question.get("question_set_id")})
            saved = question.get("partial_answers")
            if isinstance(saved, dict) and isinstance(question.get("questions"), list):
                base["pending-answered-ids"] = list(saved)
                base["pending-remaining-ids"] = [item["id"] for item in question["questions"]
                                                 if isinstance(item, dict) and isinstance(item.get("id"), str)
                                                 and item["id"] not in saved]
        else:
            base["stale-pending-file"] = str(pending)

    if locked or retired or retired_ralph_request(goal):
        action = "loop-active" if locked else "migration-required" if retired else "unsupported-request"
        reason = {
            "loop-active": "ralph.lock이 있어 새 실행을 시작하지 않습니다. 잠금·프로세스는 건드리지 않습니다. "
                           "러너 종료를 사용자가 확인한 뒤 " + NEW_SCOPE + LEGACY_NOTE,
            "migration-required": "Ralph 지원이 중단되어 이 브랜치의 진행 중 무인 반복 실행은 자동 재개하지 않습니다. "
                                  + NEW_SCOPE + LEGACY_NOTE,
            "unsupported-request": "Ralph(무인 반복) 실행은 지원이 중단되었습니다. 다른 실행으로 대체하지 않습니다. "
                                   "일반 TDD로 진행하려면 무인 반복 표현 없이 다시 요청하세요.",
        }[action]
        return {**base, "action": action, "reason": reason,
                "goal": saved_goal if active else goal, "stop-at": saved_stop if active else endpoint,
                "run-id": state.get("run-id") if active else None, "state-file": state_file,
                "existing-pipeline": pipeline}
    if legacy:
        cause = (f"진행 중 실행의 파이프라인({pipeline})이 gx-tdd가 아니라 자동 재개하지 않습니다. " if pipeline
                 else MISSING_PIPELINE + " 구버전 기록이면 ")
        return {**base, "action": "migration-required", "reason": cause + NEW_SCOPE + LEGACY_NOTE,
                "goal": saved_goal, "stop-at": saved_stop, "run-id": state.get("run-id"), "state-file": state_file,
                "existing-pipeline": pipeline}
    if awaitable:
        return {**base, "action": "awaiting-decision", "state-file": state_file,
                "run-id": state.get("run-id"), "goal": state.get("goal", goal), "stop-at": saved_stop,
                "existing-pipeline": pipeline}
    if active and scope_closed(state):
        return {**base, "action": "scope-closed", "state-file": state_file,
                "run-id": state.get("run-id"), "goal": saved_goal, "stop-at": saved_stop,
                "existing-pipeline": pipeline,
                "reason": "사용자가 종료한 작업 범위입니다. 새 목표가 확정되면 별도 작업으로 시작하세요."}
    if active and "stop-at" in state and state["stop-at"] not in SAVED_ENDPOINTS:
        raise field_error("stop-at", state["stop-at"], "|".join(SAVED_ENDPOINTS), f"state.md {state_file}")
    if state.get("resume-candidates") or state.get("work-candidates"):
        return {
            **base, "action": "resume-selection-required", "goal": goal, "stop-at": None,
            "run-id": None, "state-file": None, "candidate-state-files": state["resume-candidates"],
            "candidate-pending-files": state.get("pending-candidates", []),
            "candidate-lock-files": state.get("lock-candidates", []),
            "candidate-work-directories": state.get("work-candidates", []),
            "existing-pipeline": None,
        }
    # 여기부터 현재 위치에 이어갈 실행이 없으면 새 실행(implement) 또는 no-active-run이다.
    if not active and layout["vcs"] in ("git", "svn") and slug is None:
        # 재개 요청은 다른 브랜치·워크트리의 진행 중 실행을 모두, 새 구현은 같은 목표·W ID인 것만 보여준다.
        found = [item for item in elsewhere_candidates(layout, directory)
                 if intent == "resume" or requested_here(item, goal)]
        if found:
            return {**base, "action": "resume-elsewhere", "goal": goal, "stop-at": None,
                    "run-id": None, "state-file": state_file, "existing-pipeline": pipeline,
                    "elsewhere-candidates": found}
    setup = setup_issue(root) if not active and intent == "implement" else None
    if setup and setup[0] == "config-invalid":
        return {**base, "action": "setup-required", "goal": goal, "stop-at": endpoint, "run-id": None,
                "state-file": state_file, "existing-pipeline": pipeline, "setup-reason": setup[0],
                "reason": f"{setup[1]}. 설정 파일을 고친 뒤 다시 하세요."}
    if setup:
        # 설정 파일이 없거나 타입이 감지되지 않아도 진행한다. 필요한 설정은 쓰는 스킬이 그 시점에 채운다.
        base["setup-reason"] = setup[0]
        base["notices"].append(f"{setup[1]}. 테스트 명령은 프로젝트 CLAUDE.md·빌드 파일에서 찾아 진행하고, "
                               "필요한 설정은 쓰는 시점에 채웁니다.")
    action, endpoint_change = "resume" if active else ("no-active-run" if intent == "resume" else "implement"), False
    # 목표가 다르면 종료점보다 범위 검토가 먼저다. 같은 실행의 종료점 변경은 결정으로 알리고 넓히지 않는다.
    if active and intent == "implement" and goal and goal != state.get("goal", state.get("args", "")):
        action = "scope-review-required"
    elif active and stop_at and state.get("stop-at") and stop_at != state["stop-at"]:
        endpoint_change = True
    result = {
        **base,
        "action": action,
        "goal": saved_goal if active else goal,
        "stop-at": saved_stop if active else endpoint,
        "run-id": state.get("run-id") if active else None,
        "state-file": state_file,
        "existing-pipeline": pipeline,
    }
    if action == "scope-review-required":
        result["reason"] = SCOPE_REVIEW
    if endpoint_change:
        result["stop-at-change-required"] = True
    return result


def cancel(project_root, reason, run_id=None, git_safe_directory=None, slug=None):
    """현재 위치의 진행 중 gx-tdd 실행 state를 status: cancelled로 바꾸고 같은 디렉터리 decisions.md에 취소 근거를
    덧붙인다. 다른 줄·파일(질문·보고서, decisions.md의 기존 내용)은 그대로 둔다. 구버전(gx-tdd 외·Ralph) 기록은 바꾸지 않는다.

    주의: 사용자가 작업 취소를 실제로 답했을 때만 부른다. 추천·무응답·시간 경과·헤드리스 판단으로 부르지 않는다.
    reason에는 그 실제 응답 근거를 넣는다(helper는 응답 사건의 진위를 증명하지 않는다). 호출 조건은 gx-work 문서가 정한다.
    """
    if not text(reason):
        raise InputError("reason(작업 취소를 고른 실제 사용자 응답 근거)이 필요합니다")
    if slug is not None and not safe_slug(slug):
        raise field_error("slug", slug, "영문·숫자·._- 조합, gx-tdd가 `.dev/.active`에 쓰는 SVN 작업 slug")
    layout = project_layout(project_root, git_safe_directory)
    state, state_file = active_state(layout, slug)
    if state.get("detached-head"):
        raise InputError("브랜치가 없는 HEAD(detached)라 취소할 실행을 정할 수 없습니다")
    if state.get("resume-candidates") or state.get("work-candidates"):
        raise InputError("진행 중 실행 후보가 여럿입니다. 취소할 작업의 slug를 --slug로 지정하세요")
    if state_file is None or state.get("status") != "in_progress":
        raise InputError(f"취소할 진행 중 실행이 없습니다(state {state_file or '없음'}, status "
                         f"{state.get('status') or '없음'}). 진행 중(in_progress)인 실행만 취소합니다")
    # route의 구버전 판정(pipeline·flags의 Ralph 흔적)과 같은 규칙이다. 구버전 기록은 고치지 않고 새 범위로 빠져나온다.
    if state.get("pipeline") != "gx-tdd" or re.search(r"(?<![\w-])(?:--)?ralph(?![\w-])", state.get("flags", ""), re.I):
        raise InputError(f"gx-tdd 실행만 취소합니다(pipeline {state.get('pipeline') or '없음'}, flags "
                         f"{state.get('flags') or '없음'}). 구버전 기록은 바꾸지 않고 그대로 둡니다"
                         + ("" if state.get("pipeline") else ". " + MISSING_PIPELINE))
    if run_id is not None and state.get("run-id") != run_id:
        raise InputError(f"run-id {run_id!r}이(가) 현재 실행의 run-id {state.get('run-id')!r}와 다릅니다. 취소하지 않습니다")
    path = Path(state_file)
    if (path.parent / "ralph.lock").exists():
        raise InputError("ralph.lock이 있어 state를 바꾸지 않습니다. 잠금·러너는 사용자가 먼저 정리합니다")
    raw = path.read_bytes()
    lines = read_text(path, "state.md").splitlines(keepends=True)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    for index, line in enumerate(lines):
        match = STATE_KEY.match(line.rstrip("\r\n"))
        if match and match.group(1) == "status":
            # state_fields가 읽는 첫 최상위 status 줄만 바꾸고 취소 시각·근거를 바로 뒤에 덧붙인다.
            if scalar(match.group(2)) != "in_progress":
                raise InputError(f"state.md의 첫 status 줄이 in_progress가 아닙니다: {path}. 손으로 확인하세요")
            ending = line[len(line.rstrip("\r\n")):] or "\n"
            lines[index:index + 1] = ["status: cancelled" + ending, f"cancelled-at: {now}" + ending,
                                      "cancel-source: " + json.dumps(reason, ensure_ascii=False) + ending]
            break
    else:
        raise InputError(f"state.md에서 최상위 status 줄을 찾지 못했습니다: {path}")
    content = ("﻿" if raw.startswith(b"\xef\xbb\xbf") else "") + "".join(lines)
    # 취소 근거를 state보다 먼저 남긴다(pipeline-state cancelled 수명주기). 헤더는 질문 helper의 decisions.md와 같다.
    decisions = path.parent / "decisions.md"
    note = (f"\n## {datetime.datetime.now().strftime('%Y-%m-%d %H:%M')} · 작업 취소\n\n"
            f"**결정.** 작업 취소 (run-id {state.get('run-id') or '없음'})\n\n"
            f"**근거.** {reason}\n")
    with open(decisions, "a", encoding="utf-8", newline="\n") as stream:
        stream.write(note if decisions.stat().st_size else "# 의사결정 기록\n\n확인 질문과 선택을 기록한다.\n" + note)
    descriptor, temporary = tempfile.mkstemp(prefix=".state-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as stream:
            stream.write(content)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    return {"status": "cancelled", "previous-status": "in_progress", "state-file": str(path),
            "run-id": state.get("run-id"), "goal": state.get("goal", state.get("args")),
            "pipeline": state.get("pipeline"), "cancelled-at": now,
            "reason": reason, "reason-provenance": "caller_supplied; user_event_not_verified",
            "decisions-file": str(decisions)}


def build_parser():
    parser = JsonArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    routing = commands.add_parser("route")
    routing.add_argument("--project-root", required=True)
    routing.add_argument("--intent", choices=INTENTS, required=True)
    routing.add_argument("--stop-at", choices=ENDPOINTS)
    routing.add_argument("--goal", default="")
    routing.add_argument("--git-safe-directory")
    routing.add_argument("--slug")
    # 실제 사용자 취소 응답이 있을 때만 쓴다(cancel 함수 주석).
    stop = commands.add_parser("cancel")
    stop.add_argument("--project-root", required=True)
    stop.add_argument("--reason", required=True)
    stop.add_argument("--run-id")
    stop.add_argument("--git-safe-directory")
    stop.add_argument("--slug")
    return parser


def main(argv=None):
    try:
        args = build_parser().parse_args(argv)
        if args.command == "route":
            result = route(args.project_root, args.intent, args.stop_at, args.goal, args.git_safe_directory, args.slug)
        else:
            result = cancel(args.project_root, args.reason, args.run_id, args.git_safe_directory, args.slug)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as error:
        print(json.dumps({"error": str(error) or type(error).__name__}, ensure_ascii=False))
        return 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raise SystemExit(main())
