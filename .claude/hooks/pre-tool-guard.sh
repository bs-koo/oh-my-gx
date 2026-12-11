#!/usr/bin/env bash
# 워크스페이스 PreToolUse Guard — Bash·PowerShell 명령의 커밋·푸시 규칙
# 출력: permissionDecision deny(차단)·ask(확인)·allow(bypassPermissions의 검증 확인 생략 — 문맥 포함),
#       또는 아무것도 내지 않는 exit 0(일반 권한 흐름에 맡김 — 병합 마무리 커밋 등 다른 확인 생략도 여기에 해당).
#
# 판정 순서: G4 강제 푸시 → G1 보호 브랜치·G3 검증 게이트(커밋 대상 저장소마다) → G2 SVN 커밋 → 보류한 ask → bypass allow.
# Bash 명령: Python 3.10+가 있으면 scripts/gx-git-target.py가 실제로 실행되는 명령을 찾는다. 해석하지 못하면 막는다.
#   검증 게이트는 gx-commit·gx-pull-request와 같은 scripts/gx-verify-target.py check의 gate로 판정한다.
#   Python 3.10+가 없으면 글자 기반 보수 판정을 쓴다(확정하지 못한 대상과 강제 옵션처럼 보이는 글자는 막고, 변수·치환으로 쓴
#   실행 파일·하위 명령은 현재 위치의 커밋으로 검사한다).
# PowerShell 명령: bash 문법이 아니므로 해석기 없이 글자 기반 보수 판정을 쓴다. 일반 명령에는 Python을 띄우지 않는다.

set -uo pipefail
DEFERRED_REASON=""
NOTES=""

# plain cat 사용: Windows(Git Bash) 훅 spawn에서 /dev/stdin은 빈 값을 반환한다 (실측 2026-07-10)
INPUT=$(cat 2>/dev/null || echo '{}')

# json_string <jq 경로> <키>: 문자열 값을 JSON 이스케이프를 풀어 출력한다. JSON 전체 글롭 매칭은 description 등 다른 필드의
# 글자에 오탐하므로(PR 본문의 "svn"+"gx-commit"으로 G2 오발화, 실측 2026-07-13) 필요한 값만 꺼낸다.
# 1순위 jq. 2순위 awk 스캐너(jq가 없는 Git Bash): 처음 나오는 "키": "값"을 문자 단위로 걸으며 백슬래시 이스케이프를 풀고
#   이스케이프되지 않은 종료 따옴표에서 멈춘다(값이 백슬래시로 끝나도 뒤 필드를 삼키지 않는다). 여러 줄 JSON도 이어붙여 읽는다.
#   명령 문자열 안의 따옴표는 JSON에서 \"로 이스케이프되어 키 모양("키")에 맞지 않는다 — 명령 속 글자로 권한 모드·도구 이름을
#   위조할 수 없다(scripts/hook-tests.sh가 검사한다).
json_string() {
  if command -v jq >/dev/null 2>&1; then
    printf '%s' "$INPUT" | jq -r "$1 // empty" 2>/dev/null
    return
  fi
  printf '%s' "$INPUT" | awk -v key="$2" '
    function hexval(s,    i, d, v) {
      v = 0
      for (i = 1; i <= length(s); i++) {
        d = index("0123456789abcdef", tolower(substr(s, i, 1)))
        if (d == 0) return -1
        v = v * 16 + d - 1
      }
      return v
    }
    { buf = buf $0 }
    END {
      k = index(buf, "\"" key "\"")
      if (k == 0) exit
      rest = substr(buf, k + length(key) + 2)
      n = length(rest); j = 1
      while (j <= n) { c = substr(rest, j, 1); if (c == ":" || c == " " || c == "\t" || c == "\r") { j++; continue } break }
      if (substr(rest, j, 1) != "\"") exit
      j++
      out = ""
      while (j <= n) {
        c = substr(rest, j, 1)
        if (c == "\\") {
          d = substr(rest, j + 1, 1)
          if (d == "n") out = out "\n"
          else if (d == "t") out = out "\t"
          else if (d == "r") out = out "\r"
          else if (d == "b" || d == "f") out = out " "
          else if (d == "u") {
            v = hexval(substr(rest, j + 2, 4))
            out = out ((v >= 32 && v < 127) ? sprintf("%c", v) : "?")
            j += 6
            continue
          }
          else out = out d
          j += 2
          continue
        }
        if (c == "\"") break
        out = out c; j++
      }
      printf "%s", out
    }' 2>/dev/null
}

CMD=$(json_string '.tool_input.command' command)
# 추출 실패 시 전체 입력으로 판정한다(fail-closed 방향).
[ -n "$CMD" ] || CMD="$INPUT"

# 빠른 경로: git과 commit·push, 또는 svn과 commit·ci가 함께 들어 있지 않으면(ls, git status 등) Python 없이 통과한다.
# 순서와 무관하게 보고, 따옴표·역슬래시·백틱·줄 이음을 지운 소문자 글자로 본다 — git c'o'mmit, git pu\sh처럼 쪼갠 글자나
# GIT.exe도 아래 판정으로 보낸다. 실제 판정은 아래에서 한다.
NORM_RAW=${CMD//$'\\\n'/}
NORM_RAW=${NORM_RAW//[\'\"\`\\]/}
NORM=${NORM_RAW,,}
RELEVANT=0
case "$NORM" in *git*) case "$NORM" in *commit*|*push*) RELEVANT=1 ;; esac ;; esac
case "$NORM" in *svn*) case "$NORM" in *commit*|*ci*) RELEVANT=1 ;; esac ;; esac
[ "$RELEVANT" -eq 1 ] || exit 0

# 단순 push 빠른 경로: 명령 전체가 `git push` 하나이고(셸 연산자·치환·따옴표·역슬래시·+refspec 없음) 인자가 원격·refspec이나
# 강제가 될 수 없는 허용 옵션뿐이면 Python 없이 통과한다 — gx-pull-request의 `git push origin <SHA>:refs/heads/<브랜치>`,
# `git push -u origin <브랜치>`. 그 밖의 옵션(--m 같은 --mirror 약어 포함)은 아래 판정으로 보낸다.
if [[ "$CMD" =~ ^[[:blank:]]*git[[:blank:]]+push([[:blank:]]+[A-Za-z0-9_./:@^~=-]+)*[[:blank:]]*$ ]]; then
  SIMPLE_PUSH=1
  for PUSH_WORD in ${CMD#*push}; do
    case "$PUSH_WORD" in
      -u|--set-upstream|--follow-tags|--tags|--no-verify|--verify|-q|--quiet|-v|--verbose|--dry-run|-n|--porcelain|--atomic|--progress|--no-progress) ;;
      -*) SIMPLE_PUSH=0; break ;;
    esac
  done
  [ "$SIMPLE_PUSH" -eq 1 ] && exit 0
fi

TOOL_NAME=$(json_string '.tool_name' tool_name)
# payload cwd와 권한 모드는 쓰는 경로에서만 읽는다(값 하나마다 추출 프로세스를 띄운다).
PAYLOAD_CWD=""
PAYLOAD_CWD_READ=0
read_payload_cwd() {
  [ "$PAYLOAD_CWD_READ" -eq 1 ] && return
  PAYLOAD_CWD=$(json_string '.cwd' cwd)
  PAYLOAD_CWD_READ=1
}
# Claude Code 권한 모드. bypassPermissions에서는 G3(verify 미통과 커밋 확인)를 묻지 않고 allow + 경고 문맥으로 바꾼다
# — 훅의 ask는 bypass 모드에서도 확인 창을 띄워, 사용자가 고른 "묻지 않기"를 깨뜨린다. G1·G2·G4·레거시 차단은 그대로다.
# auto·dontAsk 등 다른 모드는 ask를 유지한다(dontAsk는 확인이 필요한 호출을 거부하므로 사실상 차단).
# Codex 어댑터는 이 필드를 지우고 GX_HOOK_HARNESS=codex를 넘긴다 — 아래 G3 완화(bypass·병합 커밋)를 모두 끄고 차단 정책을 유지한다.
PERMISSION_MODE=""
PERMISSION_MODE_READ=0
read_permission_mode() {
  [ "$PERMISSION_MODE_READ" -eq 1 ] && return
  PERMISSION_MODE=$(json_string '.permission_mode' permission_mode)
  PERMISSION_MODE_READ=1
}

# JSON 문자열 값으로 쓴다 — 제어문자를 지우고 역슬래시·큰따옴표를 이스케이프한다(브랜치 이름·경로·helper 오류가 섞여도 JSON이 깨지지 않게).
json_text() {
  printf '%s' "$1" | tr -d '\000-\037' | sed 's/\\/\\\\/g; s/"/\\"/g'
}

# respond <permissionDecision> <사유>: 판정을 출력하고 끝낸다.
respond() {
  printf '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "%s", "permissionDecisionReason": "%s"}}\n' \
    "$1" "$(json_text "$2")"
  exit 0
}

# 훅 폴더(scripts/는 ../../). 훅은 실행 위치를 바꾸지 않으므로 상대 경로여도 된다 — dirname·서브셸을 띄우지 않는다.
# Windows 경로(D:\…\pre-tool-guard.sh — Codex 어댑터·Python에서 실행할 때)의 역슬래시도 경로 구분자로 본다.
HOOK_SOURCE=${BASH_SOURCE[0]//\\//}
case "$HOOK_SOURCE" in */*) HOOK_ROOT=${HOOK_SOURCE%/*} ;; *) HOOK_ROOT=. ;; esac
# Windows(Git Bash)에서는 python을 먼저 쓴다 — python3가 Microsoft Store 별칭이면 기동에만 수 초가 걸린다(실측 2026-12-10).
case "${OSTYPE:-}" in msys*|cygwin*|win*) PYTHON_CANDIDATES="python python3" ;; *) PYTHON_CANDIDATES="python3 python" ;; esac
TARGET_PYTHON=""
PYTHON_PICKED=0
# pick_python: Python 3.10+를 고른다. 검증 helper가 필요할 때만 부른다(Bash 판정은 해석기 실행이 버전 확인을 겸한다).
pick_python() {
  if [ "$PYTHON_PICKED" -eq 1 ]; then [ -n "$TARGET_PYTHON" ]; return; fi
  PYTHON_PICKED=1
  for candidate in $PYTHON_CANDIDATES; do
    if "$candidate" -c 'import sys; raise SystemExit(sys.version_info < (3, 10))' </dev/null >/dev/null 2>&1; then
      TARGET_PYTHON=$candidate
      return 0
    fi
  done
  return 1
}

# 코드 지문 계산(Python이 없을 때의 폴백) — verify 통과 시점의 코드와 지금 커밋하려는 코드가 같은지 대조하는 값.
# HEAD 커밋 + 워킹트리 전체의 트리 해시를 이어붙여 미커밋 수정·신규 파일까지 포착한다.
#
# 임시 인덱스(GIT_INDEX_FILE)에 전체를 add한 뒤 write-tree 하는 이유:
#   `git diff HEAD` 방식은 **신규 파일이 스테이징되면 값이 바뀐다**(untracked는 diff에
#   안 잡히지만 add 후에는 잡힌다). RGR은 테스트·구현 파일을 새로 만드는 것이 기본이라,
#   verify(스테이징 전) → git add -A → commit 순서에서 지문이 어긋나 게이트가 오발동한다.
#   트리 해시는 스테이징 여부와 무관해 이 문제가 없다. 실제 인덱스는 건드리지 않는다.
# `.dev/`는 인덱스에서 제거해 제외한다: state.md·diff.txt 등 파이프라인 산출물은 코드가
#   아니며, 포함하면 상태를 기록할 때마다 지문이 스스로 무효화된다. gitignore에 의존하지
#   않고 명시 제거하므로 ignore 누락 저장소에서도 동일하게 동작한다.
# Python이 있으면 이 함수 대신 scripts/gx-verify-target.py(codex-fingerprint.py)가 같은 규약으로 계산한다 — 추적 중인 무시 파일까지
#   현재 인덱스에서 읽어 gx-verify가 기록한 값과 일치한다.
compute_fingerprint() {
  FP_REPO="${1:-.}"
  FP_HEAD=$(git -C "$FP_REPO" rev-parse --short HEAD 2>/dev/null || echo "nohead")
  # mktemp가 만든 빈 파일은 git이 "index file smaller than expected"로 거부한다 — 경로만 쓴다
  FP_IDX="${TMPDIR:-/tmp}/.gxfp.$$"
  rm -f "$FP_IDX"
  FP_TREE=""
  if GIT_INDEX_FILE="$FP_IDX" git -C "$FP_REPO" add -A >/dev/null 2>&1; then
    GIT_INDEX_FILE="$FP_IDX" git -C "$FP_REPO" rm -r --cached -q --ignore-unmatch .dev >/dev/null 2>&1
    FP_TREE=$(GIT_INDEX_FILE="$FP_IDX" git -C "$FP_REPO" write-tree 2>/dev/null || echo "")
  fi
  rm -f "$FP_IDX"
  [ -n "$FP_TREE" ] || FP_TREE="notree"
  printf '%s:%s' "$FP_HEAD" "$(printf '%s' "$FP_TREE" | cut -c1-12)"
}

# 상태 파일을 UTF-8 BOM을 지우고 읽는다 — 편집기가 붙인 BOM이 첫 키(pipeline:)를 가려 게이트가 꺼지지 않게 한다
# (helper의 utf-8-sig 읽기, scripts/gx-work.py·capture_decision.py와 같은 해석).
load_state() {
  STATE_TEXT=$(cat "$1" 2>/dev/null) || STATE_TEXT=""
  STATE_TEXT=${STATE_TEXT#$'\xEF\xBB\xBF'}
}
state_lines() { printf '%s\n' "$STATE_TEXT"; }
state_values() {
  state_lines | sed -n "s/^$1:[[:blank:]]*//p" | sed -E 's/[[:blank:]]+#.*$//; s/[[:space:]]+$//; s/^"(.*)"$/\1/; s/^'\''(.*)'\''$/\1/'
}

# 공통 판별(Python이 없을 때의 폴백과 SVN 안내): TDD 검증 대기 또는 제거된 Ralph 실행 상태인가 (0 = 커밋 중단)
# 판별식은 skill-routing.md·gx-commit·gx-pull-request와 동일: pipeline 키 + status: in_progress
# + (verify-status ≠ passed 또는 verify-fingerprint 불일치)
STALE_FP=0
RETIRED_PIPELINE=0
FP_DUPLICATE=0
verify_gate_open() {
  STATE_FILE="$1"
  GATE_REPO="${2:-.}"
  STALE_FP=0
  RETIRED_PIPELINE=0
  SCOPE_CLOSED=0
  MIGRATION_REQUIRED=0
  FP_DUPLICATE=0
  # 잠금만 남은 실행도 새 커밋으로 진행시키지 않는다. 상태 파일 부재·완료 여부와 독립이다.
  if [ -e "${STATE_FILE%/*}/ralph.lock" ]; then
    RETIRED_PIPELINE=1
    return 0
  fi
  [ -f "$STATE_FILE" ] || return 1
  load_state "$STATE_FILE"
  PIPELINES=$(state_values pipeline)
  STATUSES=$(state_values status)
  PIPELINE_COUNT=$(state_lines | grep -cE '^pipeline:' || true)
  STATUS_COUNT=$(state_lines | grep -cE '^status:' || true)
  LEGACY_PHASE=0
  if ! printf '%s\n' "$PIPELINES" | grep -qxE 'gx-tdd|gx-dev|gx-ralph'; then
    PHASE=$(state_lines | sed -n 's/^phase:[[:space:]]*//p' | tr -d " \t\r\"'")
    if [ "$PIPELINE_COUNT" -eq 0 ] && printf '%s\n' "$PHASE" |
         grep -qxE 'setup|requirements|design|implement|review|complete'; then
      LEGACY_PHASE=1
    else
      return 1
    fi
  fi
  if [ "$PIPELINE_COUNT" -gt 1 ] || [ "$STATUS_COUNT" -gt 1 ] ||
     ! printf '%s\n' "$STATUSES" | grep -qxE 'in_progress|completed|cancelled'; then
    MIGRATION_REQUIRED=1
    return 0
  fi
  if [ "${3:-git}" = git ] && [ -n "${CURRENT_BRANCH:-}" ]; then
    OWNER=$(state_values branch)
    if [ -n "$OWNER" ] && [ "$OWNER" != "$CURRENT_BRANCH" ]; then
      MIGRATION_REQUIRED=1
      return 0
    fi
    if [ -z "$OWNER" ] && [[ "${CURRENT_BRANCH//\//-}" == *-* ]]; then
      while IFS= read -r other; do
        if [ "$other" != "$CURRENT_BRANCH" ] && [ "${other//\//-}" = "${CURRENT_BRANCH//\//-}" ]; then
          MIGRATION_REQUIRED=1
          return 0
        fi
      done < <(git -C "$GATE_REPO" for-each-ref '--format=%(refname:lstrip=2)' refs/heads)
    fi
  fi
  if { [ "$PIPELINES" = gx-dev ] || [ "$LEGACY_PHASE" -eq 1 ]; } &&
     [ "$STATUSES" = in_progress ]; then
    MIGRATION_REQUIRED=1
    return 0
  fi
  printf '%s\n' "$PIPELINES" | grep -qxE 'gx-tdd|gx-ralph' || return 1
  if state_lines | grep -qE '^[[:space:]]*(scope-status:[[:space:]]*"?closed"?|current-step:[[:space:]]*"?범위 종료 확인"?)[[:space:]]*$'; then
    SCOPE_CLOSED=1
    return 0
  fi
  if [ "$STATUSES" != in_progress ] && ! { [ "${3:-git}" = svn ] && [ "$STATUSES" = completed ]; }; then
    return 1
  fi
  # 제거된 실행기의 passed 표시는 새 커밋 권한이 아니다. 기록을 보존한 뒤 명시적으로 전환한다.
  if [ "$PIPELINES" = gx-ralph ] ||
     state_lines | grep -qiE '^flags:.*ralph|^[[:space:]]*-+[[:space:]]+--ralph([[:space:]]|$)'; then
    RETIRED_PIPELINE=1
    return 0
  fi
  # verify-status만은 줄 시작 앵커(들여쓰기 허용)를 쓴다 — execution-log의 자유 텍스트
  # `result: "... verify-status: passed ..."`가 부분 문자열로 매칭되면 게이트가 조용히 꺼진다.
  if state_lines | grep -qE '^[[:space:]]*verify-status:[[:space:]]*passed'; then
    if [ "${3:-git}" = svn ]; then
      RECORDED=$(state_values verify-fingerprint)
      CURRENT_FP=""
      if [[ "$RECORDED" =~ ^svn-sha256:[0-9a-f]{64}$ ]] && pick_python; then
        CURRENT_FP=$("$TARGET_PYTHON" "$HOOK_ROOT/../../scripts/gx-svn-fingerprint.py" --cwd "$GATE_REPO" 2>/dev/null) || CURRENT_FP=""
        [ "$CURRENT_FP" = "$RECORDED" ] && return 1
      fi
      STALE_FP=1
      return 0
    fi
    # 기록 양식이 `verify-fingerprint: ""`라 실제 세션은 값을 따옴표로 감싼다 — 따옴표·공백·CR을 벗긴 값으로 대조한다.
    # 키가 여러 번 나오면(빈 양식 줄 + 실제 기록) 비어 있지 않은 마지막 값을 쓰고, 서로 다른 값이 있으면 사유에 알린다.
    FP_VALUES=$(state_lines | sed -n 's/^[[:space:]]*verify-fingerprint:[[:space:]]*//p' | tr -d " \t\r\"'" | grep -v '^$')
    RECORDED=$(printf '%s\n' "$FP_VALUES" | tail -1)
    [ "$(printf '%s\n' "$FP_VALUES" | sort -u | grep -c .)" -gt 1 ] && FP_DUPLICATE=1
    # 인덱스 커밋은 Python helper 없이 스테이징 내용을 검증 기록과 대조할 수 없다 — 재검증을 묻는다.
    if [ "${TARGET_KIND:-worktree}" = index ]; then
      CURRENT_FP="스테이징 대상"
      STALE_FP=1
      return 0
    fi
    # 지문이 없는(빈 값 포함) 구 세션은 기존 판정을 유지한다 (하위 호환 — passed면 게이트 닫힘)
    [ -n "$RECORDED" ] || return 1
    if state_lines | grep -qE '^[[:space:]]*verify-target:[[:space:]]*"?index"?[[:space:]]*$'; then
      CURRENT_FP="스테이징 전용 검증"
      STALE_FP=1
      return 0
    fi
    # 대조는 트리 성분(콜론 뒤)만 — HEAD 성분은 기록·추적용이다. verify 통과 후
    # phase-complete가 커밋하면 HEAD는 전진하지만 트리가 같으면 검증된 코드가 그대로
    # 커밋된 것이므로 일치로 판정한다 (커밋 → PR 정상 경로의 상시 오경고 방지).
    CURRENT_FP=$(compute_fingerprint "$GATE_REPO")
    # write-tree 실패값(notree)끼리는 "같다"고 볼 수 없다 — 양쪽 계산이 모두 실패한 경우
    # 코드 동일성이 입증되지 않으므로 보수적으로 게이트를 연다.
    [ "${CURRENT_FP##*:}" != "notree" ] && [ "${RECORDED##*:}" = "${CURRENT_FP##*:}" ] && return 1
    STALE_FP=1   # passed 표식은 있으나 코드가 그 이후 변경됨 (스테일 passed)
    return 0
  fi
  return 0
}

# helper_gate <저장소 루트> <index|worktree>: scripts/gx-verify-target.py check의 gate·tree·fingerprint를 읽는다.
# gx-commit·gx-pull-request가 읽는 것과 같은 판정이다. 출력은 한 줄 JSON이고 문자열 값 안의 큰따옴표는 이스케이프되므로
# `"gate": "` 모양은 실제 키에서만 나온다.
helper_gate() {
  GATE=""; GATE_TREE=""; GATE_FP=""; GATE_ERROR=""
  local out
  if out=$("$TARGET_PYTHON" "$HOOK_ROOT/../../scripts/gx-verify-target.py" --cwd "$1" check --target "$2" 2>&1); then
    GATE=$(printf '%s\n' "$out" | sed -n 's/.*"gate": "\([a-z-]*\)".*/\1/p' | tail -1)
    GATE_TREE=$(printf '%s\n' "$out" | sed -n 's/.*"tree": "\([0-9a-f]*\)".*/\1/p' | tail -1)
    GATE_FP=$(printf '%s\n' "$out" | sed -n 's/.*"fingerprint": "\([0-9a-f]*:[0-9a-f]*\)".*/\1/p' | tail -1)
  fi
  [ -n "$GATE" ] || GATE_ERROR=$(printf '%s\n' "$out" | grep -v '^[[:space:]]*$' | tail -1)
}

# required 판정의 사유 문구. 판정은 helper가 했고, 여기서는 상태 파일을 보여 줄 값만 읽는다.
required_reason() {
  load_state "$GATE_FILE"
  case "$TARGET_KIND" in
    index) KIND_LABEL="index — 스테이징한 내용" ;;
    both) KIND_LABEL="index와 worktree — 커밋 앞의 일부 add로 섞인 내용" ;;
    *) KIND_LABEL="worktree — 작업 트리 전체" ;;
  esac
  if state_lines | grep -qE '^[[:space:]]*verify-status:[[:space:]]*"?passed'; then
    RECORDED=$(state_lines | sed -n 's/^[[:space:]]*verify-fingerprint:[[:space:]]*//p' | tr -d " \t\r\"'" | grep -v '^$' | tail -1)
    REASON="검증(verify) 통과 기록이 이번 커밋 대상과 맞지 않습니다(대상 ${KIND_LABEL}, 기록 ${RECORDED:-없음}, 현재 ${GATE_FP:-확인 불가}). gx-verify를 다시 통과시킨 뒤 커밋하세요 (${GATE_LABEL})."
    [ "$(state_lines | grep -c '^verify-fingerprint:')" -gt 1 ] &&
      REASON="$REASON 상태 파일에 verify-fingerprint가 여러 번 있어 통과 기록으로 볼 수 없습니다."
  else
    REASON="검증(verify)을 아직 통과하지 않았습니다 (${GATE_LABEL}). gx-verify를 통과시킨 뒤 커밋하는 것을 권장합니다."
  fi
  printf '%s' "$REASON"
}

RETIRED_REASON="Ralph 지원이 중단된 실행 기록입니다"
RETIRED_ACTION="기존 기록과 잠금을 보존하고 실행 종료를 확인한 뒤 명시적으로 TDD 전환 범위를 정하세요."

# detached HEAD(리베이스·bisect 중): 브랜치의 작업 기록을 찾을 수 없다(helper도 detached로 중단하고 gx-commit도 커밋하지 않는다).
# 진행 중인 GX 작업 기록(잠금 또는 진행 중 상태)이 있을 때만 막는다 — 작업 기록이 없거나 끝난 저장소의 리베이스까지 막지 않는다.
# 훅의 detached 판정은 이 함수 하나다: Python 유무와 무관하게 helper를 부르기 전에 여기서 끝낸다(helper의 detached 판정은 쓰지 않는다).
# 막으면 GATE_DECISION·GATE_REASON을 정하고 0.
detached_gate() {
  RETIRED_PIPELINE=0
  GATE_LABEL=""
  for lock in "$GIT_ROOT"/.dev/*/ralph.lock; do
    [ -e "$lock" ] || continue
    GATE_LABEL="${lock#"$GIT_ROOT"/}"
    RETIRED_PIPELINE=1
    break
  done
  if [ -z "$GATE_LABEL" ]; then
    for f in "$GIT_ROOT"/.dev/*/state.md; do
      [ -f "$f" ] || continue
      load_state "$f"
      [ "$(state_values status)" = in_progress ] || continue
      if state_values pipeline | grep -qxE 'gx-tdd|gx-dev|gx-ralph' ||
         state_values phase | grep -qxE 'setup|requirements|design|implement|review|complete'; then
        GATE_LABEL="${f#"$GIT_ROOT"/}"
        break
      fi
    done
  fi
  [ -n "$GATE_LABEL" ] || return 1
  GATE_DECISION=deny
  if [ "$RETIRED_PIPELINE" -eq 1 ]; then
    GATE_REASON="$RETIRED_REASON (${GATE_LABEL}, detached HEAD). $RETIRED_ACTION"
  else
    GATE_REASON="detached HEAD에서는 진행 중인 작업 기록(${GATE_LABEL})과 커밋을 연결할 수 없습니다. 작업 브랜치로 전환한 뒤 커밋하세요."
  fi
  return 0
}

# switched_gate: 같은 명령에서 전환한 브랜치(SWITCHED)의 작업 기록. helper는 현재 브랜치만 보므로 기록이 있으면 묻는다.
switched_gate() {
  local slug=${SWITCHED//\//-}
  if [ -e "$GIT_ROOT/.dev/$slug/ralph.lock" ]; then
    GATE_DECISION=deny
    GATE_REASON="$RETIRED_REASON (.dev/${slug}/ralph.lock). $RETIRED_ACTION"
    return 0
  fi
  [ -f "$GIT_ROOT/.dev/$slug/state.md" ] || return 1
  GATE_DECISION=ask
  GATE_REASON="같은 명령에서 전환한 브랜치(${SWITCHED})에 작업 기록(.dev/${slug}/state.md)이 있어 검증 상태와 대조할 수 없습니다. 브랜치를 먼저 전환한 뒤 커밋하세요."
  return 0
}

# Python 경로의 G3. 게이트가 있으면 GATE_DECISION·GATE_REASON을 정하고 0, 없으면(통과) 1.
python_gate() {
  case "$TARGET_KIND" in
    both)
      # 커밋 앞의 일부 add: 인덱스와 작업 트리가 모두 검증 기록과 같아야 섞인 결과도 같다.
      helper_gate "$GIT_ROOT" index
      [ "$GATE" = passed ] && helper_gate "$GIT_ROOT" worktree ;;
    unknown)
      # 커밋 앞의 rm·reset·checkout 등은 트리를 바꿀 수 있다 — 통과 기록이 있어도 대조할 수 없다.
      helper_gate "$GIT_ROOT" index
      [ "$GATE" = passed ] && GATE=unknown ;;
    *) helper_gate "$GIT_ROOT" "$TARGET_KIND" ;;
  esac
  GATE_DECISION=deny
  case "$GATE" in
    # helper도 훅처럼 브랜치 전체 이름(refs/heads/…)으로 작업 기록을 찾는다 — 같은 이름의 태그가 있어도 같은 기록을 본다.
    passed|untracked|cancelled) return 1 ;;
    retired) GATE_REASON="$RETIRED_REASON (${GATE_LABEL}). $RETIRED_ACTION" ;;
    closed) GATE_REASON="범위가 종료된 작업입니다 (${GATE_LABEL}). 새 범위를 승인받기 전에는 이어서 커밋할 수 없습니다." ;;
    migration-required) GATE_REASON="이전 개발 작업 기록입니다 (${GATE_LABEL}). 재개 범위를 정한 뒤 전환하세요." ;;
    commit-mismatch) GATE_REASON="준비한 범위 밖의 커밋이 이력에 있습니다 (${GATE_LABEL}). 해당 커밋을 확인한 뒤 진행하세요." ;;
    required) GATE_DECISION=ask; GATE_REASON=$(required_reason) ;;
    unknown)
      GATE_DECISION=ask
      GATE_REASON="같은 명령에서 커밋 앞의 git 명령(rm·reset·checkout·stash 등)이 커밋할 트리를 바꿀 수 있어 검증 기록과 대조할 수 없습니다 (${GATE_LABEL}). 그 명령을 먼저 실행한 뒤 커밋하세요."
      ;;
    *)
      GATE_DECISION=ask
      GATE_REASON="검증 상태를 확인하지 못했습니다(${GATE_ERROR:-알 수 없는 판정 $GATE}). gx-verify로 상태를 확인한 뒤 커밋하세요 (${GATE_LABEL})."
      ;;
  esac
  return 0
}

# Python이 없을 때의 G3(이전 bash 판정). 게이트가 열렸으면 GATE_DECISION·GATE_REASON을 정하고 0, 닫혔으면 1.
# 섞인(both)·알 수 없는(unknown) 대상은 스테이징 내용을 대조할 수 없으므로 index처럼 통과 기록이 있어도 묻는다.
legacy_gate() {
  case "$TARGET_KIND" in both|unknown) TARGET_KIND=index ;; esac
  verify_gate_open "$GATE_FILE" "$GIT_ROOT" || return 1
  GATE_DECISION="ask"
  if [ "$MIGRATION_REQUIRED" -eq 1 ]; then
    GATE_DECISION="deny"
    GATE_REASON="이전 개발 작업 기록입니다 (${GATE_LABEL}). 재개 범위를 정한 뒤 전환하세요."
  elif [ "$SCOPE_CLOSED" -eq 1 ]; then
    GATE_DECISION="deny"
    GATE_REASON="범위가 종료된 작업입니다 (${GATE_LABEL}). 새 범위를 승인받기 전에는 이어서 커밋할 수 없습니다."
  elif [ "$RETIRED_PIPELINE" -eq 1 ]; then
    GATE_DECISION="deny"
    GATE_REASON="$RETIRED_REASON (${GATE_LABEL}). $RETIRED_ACTION"
  elif [ "$STALE_FP" -eq 1 ]; then
    GATE_REASON="검증(verify) 뒤 코드가 바뀌었습니다(기록 ${RECORDED}, 현재 ${CURRENT_FP}). gx-verify를 다시 통과시킨 뒤 커밋하세요 (${GATE_LABEL})."
    [ "$FP_DUPLICATE" -eq 1 ] && GATE_REASON="$GATE_REASON 상태 파일에 서로 다른 verify-fingerprint가 여러 번 있어 마지막 값으로 비교했습니다."
  else
    GATE_REASON="검증(verify)을 아직 통과하지 않았습니다 (${GATE_LABEL}). gx-verify를 통과시킨 뒤 커밋하는 것을 권장합니다."
  fi
  return 0
}

# commit_gate: 커밋 대상 저장소 하나의 G3. 게이트가 있으면 GATE_DECISION·GATE_REASON을 정하고 0, 없으면 1.
commit_gate() {
  if [ -z "$CURRENT_BRANCH" ]; then
    detached_gate
    return
  fi
  if [ -n "$SWITCHED" ] && [ "$SWITCHED" != "$CURRENT_BRANCH" ]; then
    switched_gate && return 0
    # 전환이 확실하면(&&) 커밋은 전환한 브랜치에 들어간다 — 현재 브랜치의 기록은 보지 않는다.
    [ "$SWITCH_CERTAIN" -eq 1 ] && return 1
  fi
  BRANCH_SLUG=${CURRENT_BRANCH//\//-}
  GATE_FILE="$GIT_ROOT/.dev/$BRANCH_SLUG/state.md"
  GATE_LABEL=".dev/${BRANCH_SLUG}/state.md"
  # 작업 기록이 없으면 helper도 untracked다 — Python을 띄우지 않는다.
  [ -f "$GATE_FILE" ] || [ -e "${GATE_FILE%/*}/ralph.lock" ] || return 1
  if pick_python; then
    python_gate
  else
    legacy_gate
  fi
}

FORCE_REASON="강제 푸시(git push --force / --force-with-lease / --mirror / -f / +refspec)는 금지됩니다. 저장소 히스토리를 손상시킬 수 있습니다. 꼭 필요하면 사용자가 터미널에서 직접 실행해주세요."
# 글자 기반 판정에서 강제 푸시로 보는 옵션: --force 계열·약어, --mirror 계열·약어(--m은 push에서 --mirror뿐이다),
# -f가 든 짧은 옵션 묶음, +refspec
FORCE_TOKEN_RE='(^|[[:space:]])(--force[[:alnum:]=-]*|--f|--fo|--for|--forc|--mirror|--m|--mi|--mir|--mirr|--mirro|-[[:alnum:]]*f[[:alnum:]]*|\+[^[:space:]]+)([[:space:]]|$)'
GIT_WORD_RE='(^|[^[:alnum:]_./-])git(\.exe)?[[:space:]]'
GIT_COMMIT_RE="${GIT_WORD_RE}"'([^;&|]*[[:space:]])?commit([[:space:]]|$)'
GIT_PUSH_RE="${GIT_WORD_RE}"'([^;&|]*[[:space:]])?push([[:space:]]|$)'
SVN_COMMIT_RE='(^|[^[:alnum:]_./-])svn(\.exe)?[[:space:]](.*[[:space:]])?(commit|ci)([[:space:]]|$)'
COMMIT_WORD_RE='(^|[^[:alnum:]_-])commit([^[:alnum:]_-]|$)'
# 변수·치환이 실행 파일 자리에 있고 바로 뒤가 commit 단어인 경우($G commit, $(echo git) commit)
DYNAMIC_EXEC_RE='(\$[{]?[[:alnum:]_]+[}]?|\))[[:space:]]+commit([[:space:]]|$)'
# Python 없는 판정에서 대상을 확정할 수 없는 위치 변경(소문자로 본다 — env -C는 env -c로 보인다)
LEGACY_LOCATION_RE='--git-dir|--work-tree|git_dir=|git_work_tree=|--chdir|(^|[[:space:]])env[[:space:]]+(-[^[:space:]]+[[:space:]]+)*-c'
POPD_RE='(^|[;&|({[:space:]])popd([[:space:]]|$)'
PS_LOCATION_RE='(^|[^[:alnum:]_-])(cd|chdir|sl|set-location|push-location|pushd|popd|pop-location)([[:space:]]|$)|--git-dir|--work-tree|git_dir|git_work_tree'

# PowerShell 명령의 글자 기반 판정. 따옴표·백틱을 지우고 ; | && || 줄바꿈으로 나눈 조각마다 git·svn 호출을 찾는다.
# PowerShell은 -Force 매개변수를 흔히 쓰므로 강제 옵션은 git push 조각 안에서만 본다.
ps_scan() {
  PS_FORCE=0; PS_SVN=0; PS_COMMIT=0; PS_LOCATION=0; PS_SWITCH=0; PS_CHANGE=0; PS_ALL=0
  local text seg low rest
  text=${CMD//\`$'\r\n'/ }
  text=${text//\`$'\n'/ }
  text=${text//[\"\'\`]/}
  text=${text//&&/$'\n'}; text=${text//||/$'\n'}; text=${text//;/$'\n'}; text=${text//|/$'\n'}
  while IFS= read -r seg; do
    low=${seg,,}
    if [[ "$low" =~ $PS_LOCATION_RE ]] || [[ "$seg" =~ (^|[[:space:]])-C([[:space:]]|$) ]]; then
      PS_LOCATION=1
    fi
    [[ "$low" =~ $SVN_COMMIT_RE ]] && PS_SVN=1
    [[ "$low" =~ $GIT_WORD_RE ]] || continue
    if [[ "$low" =~ ${GIT_WORD_RE}(.*[[:space:]])?push([[:space:]]|$) ]]; then
      rest=${seg#*[Pp][Uu][Ss][Hh]}
      [[ " $rest " =~ $FORCE_TOKEN_RE ]] && PS_FORCE=1
    fi
    if [[ "$low" =~ ${GIT_WORD_RE}(.*[[:space:]])?commit([[:space:]]|$) ]]; then
      PS_COMMIT=1
      [[ "$seg" =~ (^|[[:space:]])(-[[:alnum:]]*a[[:alnum:]]*|--all)([[:space:]]|$) ]] && PS_ALL=1
    elif [ "$PS_COMMIT" -eq 0 ]; then
      if [[ "$low" =~ ${GIT_WORD_RE}(.*[[:space:]])?(checkout|switch|symbolic-ref)([[:space:]]|$) ]] ||
         [[ "$low" =~ ${GIT_WORD_RE}(.*[[:space:]])?branch[[:space:]](.*[[:space:]])?(-m|--move)([[:space:]]|$) ]]; then
        PS_SWITCH=1
      fi
      [[ "$low" =~ ${GIT_WORD_RE}(.*[[:space:]])?(add|stage|rm|mv|restore|reset|stash|apply|am|merge|pull|cherry-pick|revert|rebase|clean|update-index|read-tree)([[:space:]]|$) ]] && PS_CHANGE=1
    fi
  done <<< "$text"
}

# legacy_targets: Python 3.10+가 없을 때 커밋 대상 줄을 만든다. 현재 위치와 글자 그대로의 cd·pushd·git -C 대상을 검사한다.
# 대상을 확정할 수 없으면(변수·치환, 없는 폴더, --git-dir·env -C 등) 막는다 — 그 위치가 보호 브랜치일 수 있다.
legacy_targets() {
  TARGET_LINES=""
  # 실행 파일·하위 명령을 변수·치환으로 쓴 커밋($(echo git) commit, $G commit, git $S)도 현재 위치의 커밋으로 검사한다.
  if ! [[ "$NORM" =~ $GIT_COMMIT_RE ]]; then
    [[ "$NORM" =~ $COMMIT_WORD_RE ]] || return 0
    [[ "$NORM" =~ $DYNAMIC_EXEC_RE ]] || [[ "$NORM" =~ ${GIT_WORD_RE}([^;&|]*[[:space:]])?\$ ]] || return 0
  fi
  # gx-commit은 메시지 파일을 경로·-a 없이 한 명령으로 넘긴다 — 그 형태만 인덱스 커밋으로 본다.
  local kind=worktree target dir
  if [[ "$CMD" =~ ^[[:blank:]]*git[[:blank:]]+commit[[:blank:]]+-F[[:blank:]]+(.+)$ ]]; then
    local message=${BASH_REMATCH[1]}
    if [[ "$message" != *$'\n'* && "$message" != *$'\r'* ]] &&
       [[ "$message" =~ ^[a-zA-Z0-9._:/-]+[[:blank:]]*$ || "$message" =~ ^\'[^\']+\'[[:blank:]]*$ || "$message" =~ ^\"[^\"\$\`\\]+\"[[:blank:]]*$ ]]; then
      kind=index
    fi
  fi
  if [[ "$NORM" =~ $LEGACY_LOCATION_RE ]]; then
    respond deny "Python 3.10 이상이 없어 Git 저장소 위치를 바꾸는 커밋의 대상을 확정할 수 없습니다. Python 3.10 이상을 설치하거나 저장소 위치에서 커밋만 따로 실행하세요."
  fi
  read_payload_cwd
  TARGET_LINES="probe $kind - ${PAYLOAD_CWD:-.}"
  [ -d "${PAYLOAD_CWD:-.}" ] || TARGET_LINES="probe $kind - ."
  while IFS= read -r target; do
    [ -n "$target" ] || continue
    dir=$(printf '%s' "$target" | sed -E 's/^[;&|({[:space:]]*(cd|pushd|git(\.exe)?([[:space:]]+[^[:space:]]+)*[[:space:]]+-C)[[:space:]]*//')
    dir=${dir#\"}; dir=${dir%\"}; dir=${dir#\'}; dir=${dir%\'}
    case "$dir" in "~"|"~/"*) dir="${HOME}${dir#\~}" ;; esac
    case "$dir" in
      *'$'*|*'`'*|-|"") respond deny "Python 3.10 이상이 없어 커밋 대상 위치(${dir:-없음})를 확정할 수 없습니다. Python 3.10 이상을 설치하거나 저장소 위치에서 커밋만 따로 실행하세요." ;;
    esac
    [ -d "$dir" ] || respond deny "Python 3.10 이상이 없어 커밋 대상 위치(${dir})를 확인할 수 없습니다. 저장소 위치에서 커밋만 따로 실행하세요."
    TARGET_LINES="$TARGET_LINES"$'\n'"probe $kind - $dir"
  done <<< "$(printf '%s\n' "$CMD" | grep -oE "(^|[;&|({[:space:]])(cd|pushd)[[:space:]]+(\"[^\"]*\"|'[^']*'|[^[:space:];&|)]+)|git(\.exe)?([[:space:]]+[^[:space:]]+)*[[:space:]]+-C[[:space:]]*(\"[^\"]*\"|'[^']*'|[^[:space:];&|)]+)")"
  if [[ "$NORM" =~ $POPD_RE ]]; then
    respond deny "Python 3.10 이상이 없어 popd 뒤 커밋 대상 위치를 확정할 수 없습니다. 저장소 위치에서 커밋만 따로 실행하세요."
  fi
}

# Bash 명령: 해석기 실행이 버전 확인을 겸한다. 0(판정)·1(판정 못함 — 첫 줄이 원인)이면 그 인터프리터를 쓰고,
# 3(3.10 미만)·실행 실패·출력 없는 1(문법 오류 등 인터프리터 문제)이면 다음 후보를 본다.
SCAN=""
SCAN_RC=""
if [ "$TOOL_NAME" != PowerShell ]; then
  for candidate in $PYTHON_CANDIDATES; do
    OUT=$(printf '%s' "$INPUT" | "$candidate" "$HOOK_ROOT/../../scripts/gx-git-target.py" 2>/dev/null)
    RC=$?
    if [ "$RC" -eq 0 ] || { [ "$RC" -eq 1 ] && [ -n "$OUT" ]; }; then
      TARGET_PYTHON=$candidate
      SCAN=$OUT
      SCAN_RC=$RC
      break
    fi
  done
  PYTHON_PICKED=1
fi

# G4: force-push 차단 — 보호 정책(git push --force / -f 금지)을 훅으로도 배포해
# 소비 프로젝트가 플러그인 설치만으로 보호받게 한다(settings.json deny와 동일 취지).
# G1/G3(커밋 가드)보다 먼저 평가한다 — "git commit && git push --force" 체이닝에서
# force-push deny가 verify ask로 강등되지 않도록 강한 판정을 우선한다.
TARGET_LINES=""
SVN_COMMIT=0
if [ -n "$SCAN_RC" ]; then
  # 해석하지 못한 명령은 커밋·강제 푸시인지 알 수 없다 — 이전 글자 판정으로 떨어뜨리지 않고 막는다.
  if [ "$SCAN_RC" -ne 0 ]; then
    respond deny "Git 커밋·푸시 대상을 확정하지 못했습니다: $(printf '%s\n' "$SCAN" | head -1). 커밋할 저장소는 git -C <경로>로 명시하고, 해석하지 못한 부분은 명령을 나눠 실행하세요."
  fi
  # 실제로 실행되는 git push(rtk·git -C/-c·git.exe·래퍼·체이닝·셸 래퍼 포함)의 인자만 본다. grep·gh·echo·heredoc의 글자는 데이터다.
  case $'\n'"$SCAN" in *$'\n'force-push*) respond deny "$FORCE_REASON" ;; esac
  TARGET_LINES="$SCAN"
  case $'\n'"$SCAN" in *$'\n'svn-commit*) SVN_COMMIT=1 ;; esac
elif [ "$TOOL_NAME" = PowerShell ]; then
  ps_scan
  [ "$PS_FORCE" -eq 1 ] && respond deny "$FORCE_REASON"
  if [ "$PS_COMMIT" -eq 1 ]; then
    if [ "$PS_LOCATION" -eq 1 ] || [ "$PS_SWITCH" -eq 1 ]; then
      respond deny "PowerShell 명령은 위치·브랜치를 바꾸는 명령과 함께 쓴 git commit의 대상을 확정할 수 없습니다. 저장소 위치에서 브랜치를 먼저 정한 뒤 커밋만 따로 실행하세요."
    fi
    PS_KIND=both
    [ "$PS_ALL" -eq 1 ] && PS_KIND=worktree
    [ "$PS_CHANGE" -eq 1 ] && PS_KIND=unknown
    read_payload_cwd
    PS_DIR=${PAYLOAD_CWD:-.}
    [ -d "$PS_DIR" ] || PS_DIR=.
    TARGET_LINES="probe $PS_KIND - $PS_DIR"
  fi
  SVN_COMMIT=$PS_SVN
else
  # Python 3.10+가 없다: 글자 기반 보수 판정 — push 뒤 어디든 강제 옵션처럼 보이는 글자가 있으면 막는다(문서 속 글자도 막을 수 있다).
  if [[ "$NORM" =~ $GIT_PUSH_RE ]] && [[ " ${NORM_RAW#*push} " =~ $FORCE_TOKEN_RE ]]; then
    respond deny "$FORCE_REASON"
  fi
  legacy_targets
  [[ "$NORM" =~ $SVN_COMMIT_RE ]] && SVN_COMMIT=1
fi

# G1 + G3: git commit 가드 — 커밋 대상 저장소마다 보호 브랜치와 검증 게이트를 본다.
# 대상 줄: `commit|probe <index|worktree|both|unknown> <브랜치> <경로>` — probe는 Git 저장소가 아니면 건너뛴다.
# 브랜치: -(그대로) · :이름(&&로 이어진 전환) · ?이름(전환 또는 현재) · ?(확정 불가).
# 루프 변수로 GIT_DIR를 쓰지 않는다 — export된 GIT_DIR를 덮어쓰면 아래 git 호출이 대상 저장소를 잃는다.
while IFS=' ' read -r TARGET_TAG TARGET_KIND TARGET_BRANCH TARGET_DIR; do
  case "$TARGET_TAG" in commit|probe) ;; *) continue ;; esac
  [ -n "$TARGET_DIR" ] || continue
  # 저장소 맨 위와 현재 브랜치를 git 한 번으로 읽는다(detached면 HEAD). 브랜치는 전체 이름(refs/heads/…)에서 뗀다 —
  # symbolic-ref --short는 같은 이름의 태그가 있으면 heads/main으로 줄여 보호 브랜치 비교를 빠져나간다.
  # 첫 커밋 전(unborn) 저장소는 rev-parse가 HEAD를 풀지 못해 실패하므로 나눠 읽는다.
  if REPO_INFO=$(git -C "$TARGET_DIR" rev-parse --show-toplevel --symbolic-full-name HEAD 2>/dev/null) &&
     [[ "$REPO_INFO" == *$'\n'* ]]; then
    GIT_ROOT=${REPO_INFO%%$'\n'*}
    HEAD_REF=${REPO_INFO#*$'\n'}
  else
    GIT_ROOT=$(git -C "$TARGET_DIR" rev-parse --show-toplevel 2>/dev/null || echo "")
    if [ -z "$GIT_ROOT" ]; then
      [ "$TARGET_TAG" = probe ] && continue
      respond deny "커밋 대상 Git 저장소를 확인할 수 없습니다."
    fi
    HEAD_REF=$(git -C "$TARGET_DIR" symbolic-ref -q HEAD 2>/dev/null || echo "")
  fi
  case "$HEAD_REF" in refs/heads/?*) CURRENT_BRANCH=${HEAD_REF#refs/heads/} ;; *) CURRENT_BRANCH="" ;; esac

  # G1: 보호 브랜치(main/master/develop)에서 직접 커밋 차단. 같은 명령에서 바꾼 브랜치도 본다.
  SWITCHED=""
  SWITCH_CERTAIN=0
  case "$TARGET_BRANCH" in
    \?) respond deny "같은 명령에서 바꾼 브랜치를 확정할 수 없어 커밋할 브랜치를 판정할 수 없습니다. 브랜치 전환과 커밋을 나눠 실행하세요." ;;
    :*) SWITCHED=${TARGET_BRANCH#:}; SWITCH_CERTAIN=1; PROTECT_CHECK=$SWITCHED ;;
    \?*) SWITCHED=${TARGET_BRANCH#\?}; PROTECT_CHECK="$SWITCHED $CURRENT_BRANCH" ;;
    *) PROTECT_CHECK=$CURRENT_BRANCH ;;
  esac
  for BRANCH in $PROTECT_CHECK; do
    if [[ "$BRANCH" =~ ^(develop|main|master)$ ]]; then
      respond deny "${BRANCH} 브랜치에서는 커밋할 수 없습니다. 작업 브랜치를 먼저 생성하세요."
    fi
  done

  # G3: gx-tdd verify 게이트 — 미통과 상태의 커밋은 사용자 확인(ask)을 요구
  # deny가 아닌 ask인 이유: 스킬/라우팅 층에 문서화된 사용자 확인 경로를 보존하면서,
  # 컨텍스트 압축·라우팅 우회와 무관하게 항상 동작하는 결정론적 확인 지점을 만든다.
  # Claude Code에서 미해결 충돌이 없는 진행 중인 베이스 병합 커밋은 묻지 않는다(출력 없이 일반 권한 흐름에 맡긴다).
  # bypassPermissions면 allow + 문맥으로 바꾼다. Codex(GX_HOOK_HARNESS=codex)는 이 완화 없이 ask → deny다.
  commit_gate || continue
  # 앞 저장소의 ask로 뒤 저장소의 보호 브랜치/레거시 deny를 가리지 않는다.
  if [ "$GATE_DECISION" = "ask" ]; then
    if [ "${GX_HOOK_HARNESS:-}" != "codex" ]; then
      # 병합 완화는 미해결 충돌 경로(git ls-files -u)가 없을 때만이다. 남아 있으면 `git add -A && git commit`이
      # 충돌 표식을 그대로 커밋할 수 있어 기존 ask를 낸다. 목록을 읽지 못하면 완화하지 않는다.
      if git -C "$GIT_ROOT" rev-parse -q --verify MERGE_HEAD >/dev/null 2>&1 \
        && UNMERGED=$(git -C "$GIT_ROOT" ls-files -u 2>/dev/null) && [ -z "$UNMERGED" ]; then
        NOTES="${NOTES:+$NOTES; }$TARGET_DIR: 베이스 병합 커밋 — 병합 후 verify를 다시 통과해야 커밋·PR 게이트가 닫힌다."
        continue
      fi
      read_permission_mode
      if [ "$PERMISSION_MODE" = "bypassPermissions" ]; then
        NOTES="${NOTES:+$NOTES; }$TARGET_DIR: bypassPermissions 모드 — $GATE_REASON"
        continue
      fi
    fi
    DEFERRED_REASON="${DEFERRED_REASON:+$DEFERRED_REASON; }$TARGET_DIR: $GATE_REASON"
    continue
  fi
  respond "$GATE_DECISION" "$GATE_REASON"
done <<< "$TARGET_LINES"

# G2: SVN 직접 커밋 차단 — Claude 대신 사용자가 터미널에서 실행 (+ verify 미통과 경고)
# Python이 있으면 실제로 실행되는 svn commit/ci만 본다(grep "svn ci" 같은 문서 검색은 커밋이 아니다). PowerShell과
# Python이 없는 경우는 svn 단어 뒤 commit·ci 단어로 판정한다(보수적).
if [ "$SVN_COMMIT" -eq 1 ]; then
  SVN_REASON="SVN 프로젝트에서는 Claude가 커밋을 실행하지 않습니다. 터미널에서 svn commit을 직접 실행해주세요."
  # 작업 사본 루트: payload cwd(없으면 훅 위치)에서 가장 가까운 .svn 상위 폴더 — capture_decision.py·gx-work.py와 같은 해석이며
  # svn 명령이 없어도 같다. .svn이 없으면 그 위치를 쓴다.
  WC_ROOT=$PWD
  read_payload_cwd
  if [ -n "$PAYLOAD_CWD" ]; then
    WC_START=$PAYLOAD_CWD
    command -v cygpath >/dev/null 2>&1 && WC_START=$(cygpath -u "$PAYLOAD_CWD" 2>/dev/null || printf '%s' "$PAYLOAD_CWD")
    [ -d "$WC_START" ] && WC_ROOT=$WC_START
  fi
  WC_PROBE=${WC_ROOT%/}
  while [ -n "$WC_PROBE" ]; do
    if [ -d "$WC_PROBE/.svn" ]; then WC_ROOT=$WC_PROBE; break; fi
    [[ "$WC_PROBE" == */* ]] || break
    WC_PROBE=${WC_PROBE%/*}
  done
  # svn 활성 작업 slug: .dev/.active 포인터로 기능별 state.md를 찾는다. 첫 줄만 읽고 CR/LF와 UTF-8 BOM만 지운다.
  ACTIVE_SLUG=""
  [ -f "$WC_ROOT/.dev/.active" ] && ACTIVE_SLUG=$(head -1 "$WC_ROOT/.dev/.active" 2>/dev/null | tr -d '\r\n')
  ACTIVE_SLUG=${ACTIVE_SLUG#$'\xEF\xBB\xBF'}
  # scripts/gx-work.py·capture_decision.py와 같은 규칙: 영문·숫자·._-만, '.' 단독·'..' 포함·마침표로 끝남 불가.
  # 부재·공백·안전하지 않은 값이면 .dev/trunk로 폴백한다(레거시 세션·verify 방어 유지).
  if ! [[ "$ACTIVE_SLUG" =~ ^[A-Za-z0-9._-]+$ ]] || [ "$ACTIVE_SLUG" = . ] ||
     [[ "$ACTIVE_SLUG" == *..* ]] || [[ "$ACTIVE_SLUG" == *. ]]; then
    ACTIVE_SLUG="trunk"
  fi
  # 스테일 포인터 방어: 값이 있어도 가리키는 state.md가 없으면 trunk로 폴백한다.
  [ -f "$WC_ROOT/.dev/$ACTIVE_SLUG/state.md" ] || [ -e "$WC_ROOT/.dev/$ACTIVE_SLUG/ralph.lock" ] || ACTIVE_SLUG="trunk"
  SVN_GATE_FILE="$WC_ROOT/.dev/$ACTIVE_SLUG/state.md"
  if [ ! -f "$SVN_GATE_FILE" ] && [ ! -e "${SVN_GATE_FILE%/*}/ralph.lock" ]; then
    for lock in "$WC_ROOT"/.dev/*/ralph.lock; do
      [ -e "$lock" ] || continue
      SVN_GATE_FILE="${lock%/*}/state.md"
      break
    done
  fi
  if verify_gate_open "$SVN_GATE_FILE" "$WC_ROOT" svn; then
    if [ "$RETIRED_PIPELINE" -eq 1 ]; then
      SVN_REASON="$SVN_REASON 제거된 Ralph 실행 기록입니다. 기록을 보존하고 명시적으로 TDD 전환 범위를 정하세요."
    elif [ "$STALE_FP" -eq 1 ]; then
      SVN_REASON="$SVN_REASON 주의: verify 통과 후 코드가 변경되었을 수 있습니다 (.dev/$ACTIVE_SLUG/state.md 지문 불일치). oh-my-gx:gx-verify를 다시 통과시킨 뒤 커밋하세요."
    else
      SVN_REASON="$SVN_REASON 주의: gx-tdd verify 게이트 미통과 상태입니다 (.dev/$ACTIVE_SLUG/state.md). oh-my-gx:gx-verify 통과 후 커밋하세요."
    fi
  fi
  respond deny "$SVN_REASON"
fi
# 모든 강한 deny(Git 보호·레거시·SVN)를 평가한 다음에만 보류한 ask를 반환한다.
if [ -n "${DEFERRED_REASON:-}" ]; then
  respond ask "$DEFERRED_REASON 그대로 진행하면 이 커밋은 'verify 미통과 커밋'으로 기록해야 합니다."
fi
# 검증 확인 생략(베이스 병합 커밋·bypassPermissions). allow는 권한 확인 창 자체를 건너뛰어 같은 명령에 이어 쓴 다른 명령까지
# 승인하므로 bypassPermissions에서만 내고, Claude가 읽는 문맥(additionalContext)에 대상별 사유와 기록 의무를 남긴다.
# 그 밖의 모드는 아무것도 출력하지 않고 끝내 일반 권한 흐름(설정 규칙·확인 창)에 맡긴다.
[ -n "${NOTES:-}" ] && read_permission_mode
if [ -n "${NOTES:-}" ] && [ "$PERMISSION_MODE" = "bypassPermissions" ]; then
  NOTE="검증(verify) 확인 없이 커밋을 진행합니다. ${NOTES} 사용자에게 알리고, 병합 커밋이 아닌 verify 미통과 커밋은 gx-tdd trust-ledger·PR 본문에 'verify 미통과 커밋'으로 기록하라."
  printf '{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow", "additionalContext": "%s"}}\n' "$(json_text "$NOTE")"
fi
exit 0
