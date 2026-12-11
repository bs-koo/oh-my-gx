#!/usr/bin/env bash
# oh-my-gx 정합성 린트 — 스킬 전수 감사(v1.13.3)에서 도출된 불변식을 기계 검증한다.
# 사용: bash scripts/lint-consistency.sh (어디서 실행하든 저장소 루트 기준으로 동작)
#
# 검사 항목:
#  1. 버전 4중 일치 (.claude-plugin/plugin.json / marketplace.json / .codex-plugin/plugin.json / CHANGELOG) + 태그 이후 변경 시 버전 상승
#  2. 서브에이전트 도구명 Task 통일 (Agent( 호출 문법·allowed-tools Agent 선언 금지)
#  3. 구현 역할 정리 범위·리뷰 판정 블록 (implementer 정리 금지 목록, reviewer verdict 블록, 삭제한 RGR 단독 스킬·역할 잔존 금지)
#  4. verify 상태·지문 기록, 스테이징·HEAD 소비 경로와 훅 계산 규약
#  5. 디스패치 이름 ↔ agents/ 정의 대조
#  6. 셸 스크립트 CRLF 금지
#  7. 훅 스크립트 bash 문법
#  8. Skill 호출 스킬의 allowed-tools Skill 선언 (본문이 다른 스킬을 Skill로 부름)
#  9. gx-humanizer 에이전트 접두사 (bare humanizer-* 금지)
# 10. force-push deny 패턴 bare 형태 커버 (settings.json)
# 11. 제거된 Ralph 배포 자산과 레거시 실행 차단 계약
# 12. gx-work 단일 진입·배포·공통 리소스 계약
# 13. 모델 프로파일 선택 제거 확인 (config 키·gx-tdd 오버라이드·setup 질문이 남아 있지 않음)
# 14. 번들 경로 규약(하네스 중립 상대경로) + config.json 부트스트랩
# 15. context 반영 커밋 규칙 + 단일 진입점 형제 스킬 호출
# 16. force-push 훅 가드 G4
# 17. SVN .dev/.active 포인터 계약 (producer·consumer·폴백)
# 18. 엣지케이스 조사 스킬 교체 + humanizer 영어 P1 치트시트(E2/E5/E6)
# 19. 언어 중립화 projectTypes SSOT 계약
# 20. 리뷰 후속 v1.21.1 계약 (사용자 문서·경계 밖 소비 지점)
# 21. 프론트엔드 테스트 규약 계약 (셀렉터 규약 2중 동기·UI 안티패턴)
# 22. 하네스·복수 타입 검증 계약 (등록 검증·복합 타입·프론트 힌트·구축 가이드·하네스 적응 노트)
# 23. 작업 계획(.dev/plan.md) 계약 — 계획 파서 픽스처·gx-context 계획 절·의사결정 기록 훅
# 24. 리뷰 발견 단계 커버리지 계약 (커버리지 지시 존재·보고 개수 상한 금지·보안 보고 표현)
# 25. 외부 반복 실행기와 전용 CI 제거
# 26. Codex 훅 배치·실측 계약 (수동 배치 절차·미검증 항목 체크리스트)
# 27. 린트 번호 크로스레퍼런스 정합 (문서가 인용하는 [N/M]의 M이 실제 분모와 일치)

set -uo pipefail
cd "$(dirname "$0")/.."

FAIL=0
fail() { echo "  FAIL: $1"; FAIL=1; }
ok()   { echo "  ok: $1"; }

# TDD 실행 계약은 main과 명시적으로 읽는 참조만 검사한다.
# gx-work는 진입/정리만 맡으므로 별도 계약으로 검사한다.
WORK_SKILL_TEXT=$(cat .claude/skills/gx-work/SKILL.md)
# gx-tdd의 필수 실행 계약은 본문에 있고, 상세 계획은 필요할 때 읽는다.
TDD_SKILL_TEXT=$(cat .claude/skills/gx-tdd/SKILL.md)
skill_contract_text() {
  if [ "$1" = .claude/skills/gx-work/SKILL.md ]; then
    printf '%s\n' "$WORK_SKILL_TEXT"
  elif [ "$1" = .claude/skills/gx-tdd/SKILL.md ]; then
    printf '%s\n' "$TDD_SKILL_TEXT"
  elif [ "$1" = .claude/skills/gx-verify/SKILL.md ]; then
    cat "$1" .claude/skills/gx-verify/references/fingerprint.md
  elif [ "$1" = .claude/skills/gx-setup/SKILL.md ]; then
    cat "$1" .claude/skills/gx-setup/references/{project-type-registration,authentication-git,authentication-svn,google-chat}.md
  elif [ "$1" = .claude/skills/gx-humanizer/SKILL.md ]; then
    cat "$1" .claude/skills/gx-humanizer/references/{quick-ko,quick-en,strict,voice}.md
  else
    cat "$1"
  fi
}

echo "[1/27] 버전 4중 일치"
# Codex 매니페스트(.codex-plugin/plugin.json)도 같은 버전을 싣는다 — 어긋나면 Codex UI에 옛 버전이 뜬다
V_PLUGIN=$(sed -n 's/.*"version": "\([0-9.]*\)".*/\1/p' .claude-plugin/plugin.json | head -1)
V_MARKET=$(sed -n 's/.*"version": "\([0-9.]*\)".*/\1/p' .claude-plugin/marketplace.json | head -1)
V_CODEX=$(sed -n 's/.*"version": "\([0-9.]*\)".*/\1/p' .codex-plugin/plugin.json | head -1)
V_CHANGE=$(sed -n 's/^## v\([0-9.]*\).*/\1/p' CHANGELOG.md | head -1)
if [ -n "$V_PLUGIN" ] && [ "$V_PLUGIN" = "$V_MARKET" ] && [ "$V_PLUGIN" = "$V_CODEX" ] && [ "$V_PLUGIN" = "$V_CHANGE" ]; then
  ok "plugin.json = marketplace.json = codex-plugin = CHANGELOG = $V_PLUGIN"
else
  fail "버전 불일치: plugin.json=$V_PLUGIN marketplace.json=$V_MARKET codex-plugin=$V_CODEX CHANGELOG=$V_CHANGE"
fi
# 최근 버전 태그 이후 배포 동작 경로가 바뀌었는데 버전이 그 태그와 같으면, 이미 설치한 사용자는
# 같은 버전으로 보여 업데이트를 받지 못한다(v3.0.0 태그 뒤 #102가 버전 없이 머지된 이력, 2026-11-09).
# CI는 태그를 받아야 판정할 수 있다(lint.yml fetch-depth: 0). 태그가 없으면 판정하지 않고 알린다.
# 릴리스 태그 접두사. 모노레포로 옮긴 사본은 '<플러그인>--v'를 쓴다(그쪽 scripts/release.sh).
RELEASE_TAG_PREFIX='v'
LAST_TAG=$(git describe --tags --abbrev=0 --match "${RELEASE_TAG_PREFIX}[0-9]*" 2>/dev/null || true)
if [ -z "$LAST_TAG" ]; then
  ok "버전 태그를 찾지 못해 태그 이후 변경 검사를 건너뜀 (얕은 클론·태그 미수신)"
elif ! printf '%s\n%s\n' "${LAST_TAG#"$RELEASE_TAG_PREFIX"}" "$V_PLUGIN" | sort -V -C 2>/dev/null; then
  fail "버전 $V_PLUGIN이 최근 태그 $LAST_TAG보다 낮다. 태그 이후 버전으로 올린다"
elif [ "${RELEASE_TAG_PREFIX}$V_PLUGIN" != "$LAST_TAG" ]; then
  ok "버전 $V_PLUGIN은 최근 태그 $LAST_TAG 이후의 새 버전"
else
  # 매니페스트(훅 배선 포함)도 설치본 동작이다. eval·배포되지 않는 개발 도구 스크립트는 제외한다.
  # stderr는 따로 받는다 — autocrlf 줄끝 경고가 변경 목록에 섞이면 오탐이 된다. 실패는 종료 코드로만 판정한다.
  DRIFT_ERR=$(mktemp)
  if DRIFT=$(git diff --name-only "$LAST_TAG" -- .claude/skills .claude/hooks .claude/config.json agents hooks.json scripts \
      .claude-plugin .codex-plugin \
      ':(exclude).claude/skills/*/evals/*' ':(exclude)scripts/lint-consistency.sh' ':(exclude)scripts/hook-tests.sh' \
      ':(exclude)scripts/sync-codex-resources.py' ':(exclude)scripts/codex-probe-hook.sh' 2>"$DRIFT_ERR"); then
    :
  else
    fail "태그 $LAST_TAG 대비 변경 확인(git diff) 실패: $(head -3 "$DRIFT_ERR")"
    DRIFT=""
  fi
  rm -f "$DRIFT_ERR"
  if [ -n "$DRIFT" ]; then
    fail "태그 $LAST_TAG 이후 배포 경로가 바뀌었는데 버전이 그대로($V_PLUGIN)다. 버전과 CHANGELOG를 올린다:"
    printf '%s\n' "$DRIFT" | head -10 | sed 's/^/         /'
  else
    ok "태그 $LAST_TAG 이후 배포 경로 변경 없음"
  fi
fi

echo "[2/27] 서브에이전트 도구명 통일 (Task)"
if grep -rn 'Agent(subagent_type' .claude/skills >/dev/null 2>&1; then
  fail "Agent(subagent_type 호출 문법 잔존: $(grep -rl 'Agent(subagent_type' .claude/skills | tr '\n' ' ')"
else
  ok "Agent( 호출 문법 없음"
fi
if grep -rnE '^[[:space:]]*- Agent[[:space:]]*$' .claude/skills >/dev/null 2>&1; then
  fail "allowed-tools에 Agent 선언 잔존: $(grep -rlE '^[[:space:]]*- Agent[[:space:]]*$' .claude/skills | tr '\n' ' ')"
else
  ok "allowed-tools Agent 선언 없음"
fi

echo "[3/27] 구현 역할 정리 범위·리뷰 판정 블록"
# REFACTOR 금지 목록은 구현 역할(implementer) 한 곳에 둔다. 단독 RGR 스킬과 전용 역할은 v4.1.0에서 삭제했다.
for item in "동작 변경" "새 기능 추가" "에러 핸들링" "성능 최적화" "인터페이스 시그니처 변경"; do
  grep -q "$item" agents/implementer.md || fail "정리 금지 항목 '$item' 누락: agents/implementer.md"
done
grep -q "프로젝트 루트" agents/red-writer.md || fail "프로젝트 루트 전달 누락: agents/red-writer.md"
grep -q "프로젝트 루트" agents/implementer.md || fail "프로젝트 루트 전달 누락: agents/implementer.md"
grep -q "spec_verdict" agents/reviewer.md \
  || fail "spec_verdict 블록 정의(producer) 누락: agents/reviewer.md"
grep -q "quality_verdict" agents/reviewer.md \
  || fail "quality_verdict 블록 정의(producer) 누락: agents/reviewer.md"
for d in gx-red gx-green gx-refactor; do
  [ ! -e ".claude/skills/$d" ] || fail "삭제한 단독 RGR 스킬 잔존: .claude/skills/$d"
done
for a in coder qa-manager hacker simplifier product-owner test-architect green-coder refactor-coder; do
  [ ! -e "agents/$a.md" ] || fail "삭제한 역할 정의 잔존: agents/$a.md"
done
[ "$FAIL" -eq 0 ] && ok "정리 금지 목록, 프로젝트 루트 전달, reviewer verdict 블록, 삭제한 RGR 스킬·역할 부재"

echo "[4/27] verify 게이트 판별식 키 존재"
for f in .claude/rules/skill-routing.md .claude/rules/git-workflow.md .claude/skills/gx-tdd/SKILL.md; do
  grep -q "pipeline: gx-tdd" "$f" || fail "판별식 키(pipeline: gx-tdd) 누락: $f"
  grep -q "verify-status" "$f"   || fail "판별식 키(verify-status) 누락: $f"
done
# 훅이 지원하는 현재·과거 GX 서명을 확인한다. 실제 허용·차단 판정은 hook-tests.sh에서 실행한다.
for pipeline in gx-tdd gx-dev gx-ralph; do
  grep -qF "$pipeline" <(sed '/^[[:space:]]*#/d' .claude/hooks/pre-tool-guard.sh) \
    || fail "훅의 GX 파이프라인 식별 누락: $pipeline"
done
grep -q "verify-status" .claude/hooks/pre-tool-guard.sh \
  || fail "판별식 키(verify-status) 누락: pre-tool-guard.sh"
# 커밋·PR은 상태 파일을 재해석하지 않고 정확한 Git 대상을 공통 도우미에 넘긴다.
# gx-commit은 도우미의 commit 액션이 index 대상 판정을 함께 한다.
grep -qF '"action":"commit"' .claude/skills/gx-commit/SKILL.md || fail "gx-commit 커밋 액션 누락"
grep -qF "check --target head" .claude/skills/gx-pull-request/SKILL.md || fail "gx-pull-request 검증 대상 누락: head"
for skill in gx-commit gx-pull-request; do
  grep -qF "gx-verify/references/targets.md" ".claude/skills/$skill/SKILL.md" || fail "$skill 검증 절차 링크 누락"
done
for f in .claude/rules/skill-routing.md .claude/skills/gx-tdd/SKILL.md .claude/skills/gx-verify/SKILL.md scripts/gx-verify-target.py; do
  grep -q "verify-fingerprint" "$f" || fail "verify 지문 계약 누락: $f"
done
grep -q "compute_fingerprint" .claude/hooks/pre-tool-guard.sh \
  || fail "훅 지문 계산 함수(compute_fingerprint) 누락: pre-tool-guard.sh"
# 지문 계산 규약이 훅·gx-verify·회귀 테스트에서 동일해야 한다
# (임시 인덱스 트리 해시 + .dev 인덱스 제거 — git diff HEAD 방식은 신규 파일 스테이징 시 값이 바뀐다)
for f in .claude/hooks/pre-tool-guard.sh .claude/skills/gx-verify/SKILL.md scripts/hook-tests.sh; do
  grep -qF 'GIT_INDEX_FILE' <(skill_contract_text "$f") || fail "지문 계산의 임시 인덱스 규약 누락: $f"
  grep -qF 'rm -r --cached -q --ignore-unmatch .dev' <(skill_contract_text "$f") || fail "지문 계산의 .dev 제외 규약 누락: $f"
  grep -qF 'write-tree' <(skill_contract_text "$f") || fail "지문 계산의 트리 해시 규약 누락: $f"
done
[ "$FAIL" -eq 0 ] && ok "상태 기록·훅·커밋 인덱스·PR HEAD의 지문 계약 확인"

echo "[5/27] 디스패치 이름 ↔ agents/ 대조"
BUILTIN="Explore general-purpose"
NAMES=$(grep -rhoE 'subagent_type="[^"]+"' .claude/skills 2>/dev/null | sed 's/subagent_type="//; s/"$//' | sort -u)
for n in $NAMES; do
  case "$n" in *'<'*|*'{'*) continue ;; esac  # 플레이스홀더 예시는 건너뜀
  base=${n#oh-my-gx:}
  case " $BUILTIN " in *" $base "*) continue ;; esac
  [ -f "agents/$base.md" ] || fail "agents/$base.md 없음 (디스패치 이름: $n)"
done
ok "디스패치 이름 전수 확인"

echo "[6/27] 셸 스크립트 CRLF 금지"
# 이식성 주의: grep -P는 macOS(BSD grep)에서 미지원이고, $'\r' 인자는 Git Bash(MSYS2)에서
# 변환되어 빈 패턴이 되므로 모든 줄에 매칭(오탐)된다. tr|cmp 비교는 세 환경 모두에서 동작한다.
CRLF=""
while IFS= read -r f; do
  if ! tr -d '\r' < "$f" | cmp -s - "$f"; then
    CRLF="$CRLF $f"
  fi
done < <(find .claude scripts -name '*.sh' -type f 2>/dev/null)
if [ -z "$CRLF" ]; then
  ok "CRLF 없음"
else
  fail "CRLF 포함 스크립트:$CRLF"
fi

echo "[7/27] 훅 스크립트 문법"
if bash -n .claude/hooks/pre-tool-guard.sh 2>/dev/null; then
  ok "bash -n 통과"
else
  fail "pre-tool-guard.sh 문법 오류"
fi

echo "[8/27] Skill 호출 스킬의 Skill 선언"
# 본문이 다른 스킬을 Skill("oh-my-gx:…")로 부르면 allowed-tools에 Skill이 있어야 한다(목록형·배열형 모두).
for f in .claude/skills/*/SKILL.md; do
  grep -q 'Skill("oh-my-gx:' "$f" || continue
  # pipefail에서 grep -q가 조기 종료하면 awk의 SIGPIPE(141)를 누락으로 오판한다.
  awk '/^allowed-tools:/,/^---$/' "$f" | grep -E '(^[[:space:]]*-[[:space:]]*Skill[[:space:]]*$|"Skill"|[[ ,]Skill[],])' >/dev/null \
    || fail "allowed-tools에 Skill 미선언 (본문이 Skill 호출): $f"
done
[ "$FAIL" -eq 0 ] && ok "Skill 호출 스킬의 선언 확인"

echo "[9/27] gx-humanizer 에이전트 접두사"
if grep -qF '`humanizer-' .claude/skills/gx-humanizer/SKILL.md 2>/dev/null; then
  fail "gx-humanizer에 접두사 없는 에이전트 이름 잔존 (→ oh-my-gx:humanizer-*)"
else
  ok "humanizer 디스패치 접두사 정상"
fi

echo "[10/27] force-push deny 패턴 (bare 형태 커버)"
grep -qF 'Bash(*git push*--force*)' .claude/settings.json \
  || fail "settings.json deny에 'Bash(*git push*--force*)' 패턴 누락"
grep -qF 'Bash(*git push* -f)' .claude/settings.json \
  || fail "settings.json deny에 'Bash(*git push* -f)' (말단 -f) 패턴 누락"
grep -qF 'Bash(*git push* -f *)' .claude/settings.json \
  || fail "settings.json deny에 'Bash(*git push* -f *)' (중간 -f) 패턴 누락"
[ "$FAIL" -eq 0 ] && ok "deny 패턴 bare 형태 커버 확인"

echo "[11/27] 제거된 Ralph 배포 자산·레거시 차단 계약"
for removed in .claude/skills/gx-ralph .claude/skills/gx-ralph-iterate scripts/gx-ralph.sh scripts/test-gx-ralph.sh; do
  [ ! -e "$removed" ] || fail "제거된 Ralph 실행 자산 잔존: $removed"
done
for contract in unsupported-request migration-required loop-active; do
  grep -qF "$contract" scripts/gx-work.py || fail "제거된 실행 경계($contract) 누락: gx-work.py"
done
grep -qF 'RETIRED_PIPELINE' .claude/hooks/pre-tool-guard.sh || fail "레거시 Ralph 커밋 차단 누락"
[ "$FAIL" -eq 0 ] && ok "실행 자산 제거·새 요청/레거시/잠금 차단 확인"

echo "[12/27] gx-work 단일 진입·배포·공통 리소스 계약"
GXWORK=.claude/skills/gx-work/SKILL.md
[ -f "$GXWORK" ] || fail "gx-work 진입점 없음"
[ ! -d .claude/skills/gx-dev ] || fail "제거된 gx-dev 스킬 디렉토리 잔존"
for manifest in .claude-plugin/plugin.json .codex-plugin/plugin.json; do
  grep -q '"skills": "./.claude/skills/"' "$manifest" || fail "정본 스킬 디렉토리 배포 등록 누락: $manifest"
  grep -q '.claude/skills/gx-dev' "$manifest" && fail "gx-dev 배포 등록 잔존: $manifest"
done
for resource in codex-runtime.md codex-roles/index.json; do
  [ -f ".claude/skills/gx-work/references/$resource" ] || fail "gx-work 공통 리소스 없음: $resource"
done
grep -q 'oh-my-gx:gx-tdd' "$GXWORK" || fail "gx-work TDD 인계 누락"
grep -q 'Phase 실행 루프' "$GXWORK" && fail "gx-work에 두 번째 구현 루프 생성됨"
[ "$FAIL" -eq 0 ] && ok "gx-work 배포·공통 리소스·TDD 인계 확인"

echo "[13/27] 모델 프로파일 선택 제거 확인"
# v4.0.0에서 표준/에코 선택을 없앴다. 설정 키·디스패치 오버라이드·setup 질문이 되살아나면 실패한다.
grep -q '"modelProfile"' .claude/config.json && fail "config.json에 modelProfile 키가 남아 있음"
grep -qE 'model: "sonnet"|modelProfile' .claude/skills/gx-tdd/SKILL.md && fail "gx-tdd에 모델 프로파일 규칙이 남아 있음"
grep -qF 'label: "에코"' <(skill_contract_text .claude/skills/gx-setup/SKILL.md) && fail "gx-setup에 모델 프로파일 질문이 남아 있음"
[ "$FAIL" -eq 0 ] && ok "config 키·gx-tdd 규칙·setup 질문 없음 확인"

echo "[14/27] 번들 경로 규약(상대경로) + config 부트스트랩"
# 하네스 중립 규약: 번들 파일은 그 지시가 적힌 파일 기준 상대경로로 읽는다.
# ${CLAUDE_PLUGIN_ROOT} 기반 절대경로 조립은 Codex 설치 구조에서 깨진다 —
# Codex 스킬 루트에는 .claude/skills/ 중간 경로가 없고 변수 설정도 보장되지 않는다.
# (.claude/rules/harness-codex.md "동작하지 않는 것" 참조)
if grep -rn 'CLAUDE_PLUGIN_ROOT' .claude/skills >/dev/null 2>&1; then
  fail "설치 위치 의존 경로 잔존 — 상대경로로 전환할 것: $(grep -rl 'CLAUDE_PLUGIN_ROOT' .claude/skills | tr '\n' ' ')"
fi
if grep -rn '프로젝트 루트>/\.claude/skills' .claude/skills >/dev/null 2>&1; then
  fail "레거시 경로 표기('<프로젝트 루트>/.claude/skills') 잔존: $(grep -rl '프로젝트 루트>/\.claude/skills' .claude/skills | tr '\n' ' ')"
fi
for f in .claude/skills/gx-lens/SKILL.md; do
  grep -q '상대경로' "$f" || fail "번들 경로 규약(상대경로) 설명 누락: $f"
done
grep -qF 'Read("references/config.template.json")' <(skill_contract_text .claude/skills/gx-setup/SKILL.md) \
  || fail "gx-setup config.json 번들 템플릿 생성 단계 누락"
# 상대경로가 실제 파일을 가리키는지 (오타·파일 이동 방어 — 절대경로 조립을 버린 대가로 필수)
while IFS=: read -r f ref; do
  [ -z "$ref" ] && continue
  case "$ref" in *[\{\<\$\*]*|.claude/*|/*) continue ;; esac
  d=$(dirname "$f")
  case "$f" in
    .claude/skills/gx-context/modes/*.md) d=.claude/skills/gx-context ;;
  esac
  [ -f "$d/$ref" ] || fail "번들 참조 대상 없음: ${f#.claude/skills/} → Read($ref)"
done < <(grep -rHoE 'Read\(["`]?[A-Za-z0-9_./-]+\.(md|json)["`]?\)' .claude/skills --include='*.md' 2>/dev/null \
         | grep -v 'skill-creator' \
         | sed -E 's/:Read\(["`]?/:/; s/["`]?\)$//')
[ "$FAIL" -eq 0 ] && ok "상대경로 규약·참조 실존·config 부트스트랩 확인"

echo "[15/27] context 반영 커밋 규칙 + 진입점 형제 스킬 호출"
grep -q "다른 스킬의 프로세스를 실행할 때 아래 경로에서 Read한다" .claude/skills/gx-work/SKILL.md && fail "레거시 형제 스킬 호출 지시 잔존"
# 라우팅 규칙에서 사라진 직접 커밋 예외("context 변경사항 자동 커밋")를 다시 적지 않는다.
grep -q "context 변경사항 자동 커밋" .claude/rules/skill-routing.md \
  && fail "skill-routing에 제거된 context 직접 커밋 예외 잔존"
[ "$FAIL" -eq 0 ] && ok "context 반영 커밋 규칙·라우팅 + 레거시 Read 제거 확인"

echo "[16/27] force-push 훅 가드 G4"
grep -q "force-push 차단" .claude/hooks/pre-tool-guard.sh || fail "훅 force-push 가드(G4) 주석 누락"
grep -qF 'FORCE_TOKEN_RE' .claude/hooks/pre-tool-guard.sh || fail "훅 force-push 글자 판정 누락"
grep -qF "'force-push '" scripts/gx-git-target.py || fail "스캐너 force-push 판정 누락"
[ "$FAIL" -eq 0 ] && ok "force-push 훅 가드 확인"

echo "[17/27] SVN .dev/.active 포인터 계약"
grep -qF '.dev/.active' .claude/skills/gx-tdd/SKILL.md || fail "svn .dev/.active producer 누락: gx-tdd/SKILL.md"
for f in .claude/hooks/pre-tool-guard.sh .claude/rules/skill-routing.md .claude/rules/git-workflow.md .claude/skills/gx-verify/SKILL.md; do
  grep -qF '.dev/.active' "$f" || fail "svn .dev/.active consumer 누락: $f"
done
grep -q 'ACTIVE_SLUG' .claude/hooks/pre-tool-guard.sh || fail "훅 ACTIVE_SLUG 해석 누락"
# gx-work route helper도 SVN 활성 작업을 .dev/.active로 읽는다 — 해석이 훅·capture와 어긋나면 잠금 검사를 놓친다.
grep -qF '".active"' scripts/gx-work.py || fail "svn .dev/.active consumer 누락: scripts/gx-work.py"
[ "$FAIL" -eq 0 ] && ok "SVN .dev/.active producer·consumer·폴백 확인"

echo "[18/27] 엣지케이스 조사 스킬 교체 + humanizer P1 커버리지"
grep -qxF 'name: gx-edge-cases' .claude/skills/gx-edge-cases/SKILL.md \
  || fail "gx-edge-cases 스킬 진입점 누락"
[ ! -e .claude/skills/gx-cross-review/SKILL.md ] || fail "종료된 gx-cross-review 진입점 잔존"
for code in E2 E5 E6; do
  awk '/### 영어 즉시 수정/{p=1} /### 영어 맥락 판단/{p=0} p' <(skill_contract_text .claude/skills/gx-humanizer/SKILL.md) \
    | grep "^| $code " >/dev/null || fail "humanizer 영어 P1 치트시트에 $code 누락"
done
[ "$FAIL" -eq 0 ] && ok "gx-edge-cases 진입점과 humanizer P1(E2/E5/E6) 확인"

echo "[19/27] 언어 중립화(projectTypes SSOT) 계약 정합"
# --- PR1: config 신규 필드 + gx-verify 일반화 + 카탈로그 + gx-setup 등록 단계 ---
grep -q '"warningPattern"' .claude/config.json && fail "읽는 곳 없는 warningPattern이 템플릿에 남아 있음"
grep -q '"artifacts"' .claude/config.json || fail "config 템플릿에 artifacts 필드 누락"
CATALOG=.claude/skills/gx-setup/references/project-type-hints.md
[ -f "$CATALOG" ] || fail "힌트 카탈로그 없음: $CATALOG"
grep -q 'java-spring' "$CATALOG" || fail "카탈로그-템플릿 정합: 기본 타입(java-spring) 행 부재"
grep -q 'SSOT가 아니다' "$CATALOG" || fail "카탈로그 SSOT 아님 명시 문구 부재"
grep -q '프로젝트 타입 등록' <(skill_contract_text .claude/skills/gx-setup/SKILL.md) || fail "gx-setup 프로젝트 타입 등록 단계 누락"
grep -q 'java 계열' <(skill_contract_text .claude/skills/gx-setup/SKILL.md) || fail "gx-setup JDK 조건화 누락"
# --- PR2: allowed-tools ---
for f in .claude/skills/gx-tdd/SKILL.md; do
  grep -qF 'Bash(make *)' "$f" || fail "allowed-tools 대표 도구(make) 누락: $f"
  grep -qF 'Bash(ceedling *)' "$f" || fail "allowed-tools 대표 도구(ceedling) 누락: $f"
done
[ "$FAIL" -eq 0 ] && ok "projectTypes SSOT 코어 필드·카탈로그·등록 단계·JDK 조건화·allowed-tools 확인"

echo "[20/27] 리뷰 후속(v1.21.1) 계약 정합"
grep -qE '언어 중립|모든 언어' _config.yml || fail "_config.yml description 언어 중립 미반영"
# I3: 저장소 자신의 .dev 공유 계약 준수
grep -qE '^\.dev/?$' .gitignore && fail "저장소 .gitignore에 .dev 잔존 (자기 계약 위반)"
# I4: gx-commit 아티팩트 가드의 projectTypes.artifacts 소비
grep -q 'projectTypes.*artifacts' .claude/skills/gx-commit/SKILL.md || fail "gx-commit이 projectTypes.artifacts 미참조"
# C1: 지문 대조 트리 성분 특례 (훅 + 문서 3곳 동기)
grep -q '트리 성분' .claude/hooks/pre-tool-guard.sh || fail "훅 지문 대조 트리 성분 특례 누락"
grep -q '트리 성분' .claude/rules/skill-routing.md || fail "지문 트리 성분 대조 문구 누락: .claude/rules/skill-routing.md"
[ "$FAIL" -eq 0 ] && ok "guide/Pages 문서·.gitignore·gx-commit·지문 트리 대조 확인"

echo "[21/27] 프론트엔드 테스트 규약 계약"
FE_REF=.claude/skills/gx-tdd/references/frontend-testing.md
[ -f "$FE_REF" ] || fail "프론트 테스트 규약 참조 파일 누락: $FE_REF"
# 셀렉터 규약 2중 동기 (red-writer 자기완결성 ↔ gx-tdd 프론트 테스트 규약)
for f in agents/red-writer.md "$FE_REF"; do
  grep -q 'data-testid' "$f" || fail "UI 셀렉터 규약 누락 (2중 동기 대상): $f"
  grep -q '스타일 값' "$f" || fail "스타일 assert 금지 문구 누락 (2중 동기 대상): $f"
done
# UI 안티패턴 (기존 5종은 모의 중심 — UI 결합 패턴이 별도로 있어야 red-writer가 판정 가능)
grep -q 'Anti-Pattern 6' .claude/skills/gx-tdd/references/testing-anti-patterns.md   || fail "UI 안티패턴 섹션 누락: testing-anti-patterns.md"
[ "$FAIL" -eq 0 ] && ok "참조 파일·셀렉터 2중 동기·UI 안티패턴 확인"
echo "[22/27] 하네스·복수 타입 검증 계약"
GXSETUP=.claude/skills/gx-setup/SKILL.md
CATALOG2=.claude/skills/gx-setup/references/project-type-hints.md
# G1: 등록한 명령을 실제 실행해 하네스 상태를 확인 (기존 등록 유지 경로 포함)
grep -q '하네스 확인' <(skill_contract_text "$GXSETUP") || fail "gx-setup 하네스 확인 단계 누락 (등록 명령 미실행)"
grep -q '기존 등록 유지' <(skill_contract_text "$GXSETUP") || fail "gx-setup 기존 등록 경로에도 하네스 확인 적용 누락"
# G2: 모노레포 복합 타입 선택지 (주 타입 하나만 고르면 나머지 레이어가 영구 미검증)
grep -q '복합 타입' <(skill_contract_text "$GXSETUP") || fail "gx-setup 복합 타입(모노레포) 선택지 누락"
grep -q '복합 타입' "$CATALOG2" || fail "힌트 카탈로그 복합 타입 안내 누락"
# G3: 프론트 테스트 러너 힌트 (node의 npm test 기본값은 프론트에서 대개 부재)
grep -q 'vitest' "$CATALOG2" || fail "힌트 카탈로그 프론트 러너(vitest) 행 누락"
# G8: 구축 가이드에 JS/TS 항목 (가장 흔한 하네스 부재 스택)
grep -q 'vitest' docs/test-harness-guide.md || fail "test-harness-guide.md JS/TS(vitest) 섹션 누락"
# G10: 하네스 적응 노트 커버리지 — 스킬이 실제로 쓰는 도구의 대응이 그 스킬 안에 적혀 있는가.
# 설치 사용자에게 닿는 것은 스킬 디렉토리뿐이다 (.claude/rules/harness-codex.md는 이 저장소에서만 실린다).
# 노트가 없으면 Codex에서 Task·AskUserQuestion·Skill 호출이 조용히 아무것도 하지 않고 게이트가 증발한다.
for d in .claude/skills/gx-*/; do
  sname=$(basename "$d")
  NOTES=$(grep -rl '하네스 적응' "$d" 2>/dev/null)
  if [ -z "$NOTES" ]; then
    # 목표형으로 줄인 스킬은 노트 대신 SKILL.md 한 줄로 공통 실행 규약(codex-runtime.md)을 가리킨다.
    case "$sname" in
      gx-work) slim_ref='references/codex-runtime.md' ;;
      gx-tdd|gx-verify|gx-commit|gx-pull-request) slim_ref='../gx-work/references/codex-runtime.md' ;;
      *) fail "하네스 적응 노트 누락: $sname"; continue ;;
    esac
    grep -qF "$slim_ref" "$d/SKILL.md" || fail "공통 실행 규약 포인터 누락(노트 대체): $sname"
    continue
  fi
  # 노트가 SKILL.md 밖에 있으면 SKILL.md가 그 파일을 가리켜야 한다 (읽히지 않으면 없는 것과 같다)
  if ! printf '%s
' "$NOTES" | grep "$d\?SKILL.md$" >/dev/null; then
    nbase=$(basename "$(printf '%s
' "$NOTES" | head -1)")
    grep -q "$nbase" "$d/SKILL.md" || fail "하네스 노트 포인터 누락: $sname → $nbase"
  fi
  NOTE_TEXT=$(printf '%s
' "$NOTES" | xargs cat 2>/dev/null)
  if [ "$sname" = gx-work ]; then
    NOTE_TEXT="$NOTE_TEXT
$(cat .claude/skills/gx-work/references/codex-runtime.md)"
  fi
  # pipefail에서 grep -q의 조기 종료가 큰 NOTE_TEXT의 printf를 SIGPIPE로 실패시킨다.
  # 파이프 입력은 끝까지 소비하고 출력만 버려 실제 매칭 결과를 판정한다.
  if grep -rq 'AskUserQuestion' "$d"; then
    printf '%s' "$NOTE_TEXT" | grep 'request_user_input' >/dev/null || fail "노트에 질문 도구 대응 누락: $sname"
  fi
  if grep -rq 'subagent_type[=:] *"oh-my-gx' "$d" || grep -rq 'Task 도구' "$d"; then
    printf '%s' "$NOTE_TEXT" | grep 'spawn_agent' >/dev/null || fail "노트에 서브에이전트 대응 누락: $sname"
  fi
  if grep -rq 'subagent_type[=:] *"Explore"' "$d"; then
    printf '%s' "$NOTE_TEXT" | grep 'Explore' >/dev/null || fail "노트에 Explore 대응 누락: $sname"
  fi
  if grep -rq 'subagent_type[=:] *"general-purpose"' "$d"; then
    printf '%s' "$NOTE_TEXT" | grep 'general-purpose' >/dev/null || fail "노트에 general-purpose 대응 누락: $sname"
  fi
  if grep -rq 'Skill(' "$d"; then
    printf '%s' "$NOTE_TEXT" | grep 'SKILL.md' >/dev/null || fail "노트에 스킬 상호 호출 대응 누락: $sname"
  fi
  if [ "$sname" = gx-work ]; then
    runtime_ref='references/codex-runtime.md'
  else
    runtime_ref='../gx-work/references/codex-runtime.md'
  fi
  grep -qF "$runtime_ref" "$d/SKILL.md" || fail "Codex 공통 규약 참조 누락: $sname"
done
[ -f .claude/skills/gx-work/references/codex-runtime.md ] || fail "Codex 공통 실행 규약 누락"
[ "$FAIL" -eq 0 ] && ok "등록 검증·복합 타입·프론트 힌트·구축 가이드·사용자 문서·하네스 노트 커버리지 확인"
echo
echo "[23/27] 작업 계획(plan.md) 계약"
# plan.md 자체는 소비 프로젝트의 런타임 파일이라 이 저장소에 없다 — 문구 존재만 검사하고,
# 표 파싱·의존 그래프 검증은 scripts/plan-lint.py 픽스처가 담당한다.
# (gx-tdd의 --work·착수 기록 절차는 목표형 SKILL.md로 줄어 문구 검사를 두지 않는다.)
grep -q 'docs: \[plan\]' .claude/rules/skill-routing.md || fail "skill-routing 예외 목록에 plan 커밋 미등록"
CONTEXT_SKILL_TEXT=$(cat .claude/skills/gx-context/SKILL.md .claude/skills/gx-context/modes/{create,from-document,update,sync,plan}.md)
grep -q '\.dev/plan\.md' <<< "$CONTEXT_SKILL_TEXT" || fail "gx-context에 plan.md 생성 절 누락"
grep -q '예약 도메인' <<< "$CONTEXT_SKILL_TEXT" || fail "gx-context에 예약 도메인 규칙 누락"
# 소비 프로젝트의 cwd에는 scripts/가 없어 plan-lint를 실행할 수 없고, 번들 경로 규약([14/27])이
# ${CLAUDE_PLUGIN_ROOT} 조립을 금지한다 — 그래서 무결성 확인은 스킬이 직접 수행해야 한다.
# 이 항목들이 빠지면 잘못된 계획이 아무 검증 없이 의존 확인의 근거가 된다.
grep -qF '**저장 후 검증**' <<< "$CONTEXT_SKILL_TEXT" \
  || fail "gx-context 저장 후 검증 절 누락"
grep -qF '**변경 없음 판정 전에 항상**' <<< "$CONTEXT_SKILL_TEXT" \
  || fail "gx-context 변경 없음 판정 전 검증 절 누락"
for item in 'ID가 중복되지 않는다' '표에 실제로 있다' '서로 물려 순환하지 않는다' '의존하는 행이 없다'; do
  grep -qF "$item" <<< "$CONTEXT_SKILL_TEXT" \
    || fail "plan.md 무결성 확인 항목 누락: $item"
done
# 픽스처로 파서를 검증한다 — plan.md 자체는 소비 프로젝트의 런타임 파일이라 이 저장소에 없다
PYTHON=python3
if ! "$PYTHON" -V >/dev/null 2>&1; then PYTHON=python; fi
if "$PYTHON" -V >/dev/null 2>&1; then
  # twotables: 의존 근거 각주 등 표가 둘 이상이어도 첫 표만 읽어야 한다
  for good in valid twotables; do
    "$PYTHON" scripts/plan-lint.py "tests/fixtures/plan-$good.md" >/dev/null 2>&1 || fail "정상 픽스처 plan-$good.md가 plan-lint를 통과하지 못함"
  done
  for bad in cycle badref; do
    "$PYTHON" scripts/plan-lint.py "tests/fixtures/plan-$bad.md" >/dev/null 2>&1 && fail "오류 픽스처 plan-$bad.md를 검출하지 못함"
  done
else
  fail "Python 실행기를 찾지 못해 plan-lint 픽스처를 검사할 수 없음"
fi
# 의사결정 기록 훅: 스크립트 실체 + 양 하네스 매니페스트 + 머지 전략
test -f .claude/hooks/capture-decision.sh || fail "capture-decision.sh 누락"
test -f .claude/hooks/capture_decision.py || fail "capture_decision.py 누락"
grep -q 'AskUserQuestion' .claude-plugin/plugin.json || fail "Claude Code 매니페스트에 PostToolUse 미등록"
grep -q 'AskUserQuestion' hooks.json || fail "Codex hooks.json에 PostToolUse 미등록"
# matcher가 받는 도구명과 스크립트가 처리하는 도구명은 같은 집합이어야 한다 —
# matcher만 넓히면 훅은 발화하는데 기록은 남지 않는다 (Codex request_user_input 사례)
for t in AskUserQuestion request_user_input; do
  grep -q "$t" hooks.json                                 || fail "hooks.json matcher에 $t 누락"
  grep -q "\"$t\"" .claude/hooks/capture_decision.py      || fail "capture_decision.py CAPTURED_TOOLS에 $t 누락"
done
grep -q 'decisions.md merge=union' .gitattributes || fail ".gitattributes에 decisions.md union 머지 미등록"
# S6: 작업 ID는 자연어로도 진입해야 한다 (플래그 암기를 강요하지 않는다)
grep -q 'W01 시작해줘' .claude/rules/skill-routing.md || fail "skill-routing에 작업 ID 자연어 라우팅 미등록"
# S7: 재계획 시 기존 행을 보존해야 한다. 저장 절에 신규/기존 분기가 없으면
# 모델이 Write로 통째로 갈아엎어 완료·진행 중 상태가 사라진다.
grep -q '기존 파일이 있으면' <<< "$CONTEXT_SKILL_TEXT"   || fail "plan.md 저장 절에 신규/기존 분기 누락 (재계획 시 덮어쓰기 위험)"
# S8: 재계획은 "대기는 재조정" 한 줄로 끝나면 안 된다. 겹침·불필요 판정과
# 폐기 처리가 없으면 낡은 작업이 계획에 남아 의존 확인의 근거가 된다.
C_REPLAN_TEXT=$(sed -n '/^### P-6\./,/^### P-7\./p' .claude/skills/gx-context/modes/plan.md)
grep -qF '| **겹침** |' <<< "$C_REPLAN_TEXT"   || fail "재계획에 기존 작업 겹침 판정 누락"
grep -qF '| **폐기** | 요구사항이 삭제되어' <<< "$C_REPLAN_TEXT"   || fail "재계획에 불필요해진 작업 처리 누락"
grep -q '"폐기"' .claude/skills/gx-context/scripts/plan.py || fail "plan-lint 정본 허용 상태에 폐기 미등록"
# S9: 온보딩 — 계획을 만든 뒤 어떻게 쓰는지, 계획이 있는데 그냥 요청했을 때
# 무엇을 안내하는지가 없으면 사용자가 기능의 존재를 모른 채 지나간다.
grep -q '묶음 기준은 파일 경계' <<< "$CONTEXT_SKILL_TEXT"   || fail "gx-context 저장 안내에 판정 기준 설명 누락"
# 브랜치 예시는 영어로 통일한다 (--work 경로만 한글이면 명명이 갈린다)
grep -rn 'feat/[가-힣]' .claude/skills README.md >/dev/null 2>&1 \
  && fail "한글 브랜치 예시 잔존: $(grep -rl 'feat/[가-힣]' .claude/skills README.md | tr '\n' ' ')"
[ "$FAIL" -eq 0 ] && ok "작업 계획 계약 확인"

echo "[24/27] 리뷰 발견 단계 커버리지 계약"
# Sonnet 5는 "사소한 것은 생략" 류 지시를 이전 모델보다 충실히 따라 재현율이 떨어진다.
# 필터링은 오케스트레이터의 라우팅·게이트가 담당하므로 발견 단계는 커버리지가 목표다.
# 리뷰 역할은 reviewer 하나다(qa-manager는 v4.1.0에서 삭제).
for f in agents/reviewer.md; do
  [ -f "$f" ] || fail "리뷰 에이전트 정의 부재: $f"
  grep -qF '발견 단계의 목표는 커버리지다' "$f" || fail "커버리지 지시 누락: $f"
done
# 보고 억제는 개수 상한만이 아니다 — 숫자 없는 "사소하면 간결하게" 류도 같은 재현율 억제다.
# grep -r로 여러 파일을 한 번에 훑으면 대상이 하나라도 없을 때 exit 2가 되어 && fail이 건너뛰어진다
# (매칭을 찾고도 통과한다 — 실측 확인). 파일별 -q 루프로 고정한다.
# 창 폭({0,N})은 로케일에 따라 문자/바이트로 갈리므로 한글 3바이트 기준으로 넉넉히 잡는다.
for f in agents/reviewer.md agents/security-auditor.md; do
  [ -f "$f" ] || fail "리뷰 계열 에이전트 정의 부재: $f"
  grep -qE '[0-9]+ *(개|건)[^.]{0,30}(이내|이하|만)[^.]{0,20}(제한|보고|남긴|선별)' "$f" \
    && fail "보고 개수 상한 패턴 잔존: $f"
  grep -qE '사소[^.]{0,30}(간결|생략|줄인|짧게)' "$f" \
    && fail "경중 기반 보고 억제 문구 잔존: $f"
done
# 보안 항목은 "보고하지 말라"가 아니라 "탐색을 넓히지 말라"여야 한다 — 대체 문구의 존재까지 확인한다.
grep -qF '중복 지적 불필요' agents/reviewer.md \
  && fail "보안 항목을 보고하지 말라는 오독 여지가 남아 있음: agents/reviewer.md"
grep -qF 'Critical로 보고하되' agents/reviewer.md \
  || fail "보안 발견 시 보고 의무 문구 누락: agents/reviewer.md"
[ "$FAIL" -eq 0 ] && ok "커버리지 지시 + 억제 문구 부재 + 보안 보고 의무 확인"

echo "[25/27] 외부 반복 실행기와 전용 CI 제거"
[ ! -f tests/test_codex_ralph.py ] || fail "제거된 Ralph 전용 검사 잔존"
if grep -qE 'test-gx-ralph|gx-ralph[.]sh' .github/workflows/lint.yml; then
  fail "CI가 제거된 Ralph 러너를 호출함"
fi
[ "$FAIL" -eq 0 ] && ok "폐지된 러너와 CI 호출 없음"

echo "[26/27] Codex 훅 배치·실측 계약"
CODEX_MD=.claude/rules/harness-codex.md
"$PYTHON" -c 'import json; from pathlib import Path; h=json.loads(Path("hooks.json").read_text(encoding="utf-8")); assert any(x.get("matcher") == "^Bash$" for x in h["hooks"]["PreToolUse"]); assert all("commandWindows" in y for x in h["hooks"]["PreToolUse"] for y in x["hooks"])' \
  || fail "Codex hooks.json 파싱·Bash matcher·Windows 명령 계약 위반"
[ -f .claude/hooks/codex_hook.py ] || fail "Codex Python 훅 어댑터 누락"
grep -qF 'codex-runtime.md' "$CODEX_MD" || fail "Codex 문서에서 역할 매핑 링크 누락"
[ -f .claude/skills/gx-work/references/codex-roles/index.json ] || fail "Codex 역할 인덱스 누락"
[ "$FAIL" -eq 0 ] && ok "Codex 훅 JSON·어댑터·역할 매핑 링크 확인"

echo "[27/27] 린트 번호 크로스레퍼런스 정합"
# 분모가 오를 때마다 문서가 인용하는 [N/M]이 뒤처진다. 26→29 전환에서 7곳이 드리프트해
# 전용 커밋으로 고친 이력이 있고(6fc3e96), 29→30에서 또 재발했다. 기계로 고정한다.
# 대상은 살아있는 문서만 — docs/·CHANGELOG는 과거 릴리스의 역사 기록이라 그때의 분모가 맞다.
# tests/golden-scenarios.md는 릴리스마다 다시 도는 살아있는 문서라 대상에 넣는다.
LINT_TOTAL=$(grep -cE '^echo "\[[0-9]+/[0-9]+\]' scripts/lint-consistency.sh)
# --exclude-dir=worktrees: .claude/worktrees/는 별도 git 워크트리 체크아웃이 얹히는 자리라
# 그 안의 docs/superpowers/plans/ 같은 과거 계획 문서까지 .claude 재귀에 딸려 들어온다.
# docs/·CHANGELOG와 같은 역사 기록이므로 검사 대상에서 제외한다.
XREF_BAD=$(grep -rnE '\[[0-9]+/[0-9]+\]' --include=*.md --exclude-dir=worktrees --exclude-dir=codex-roles .claude README.md tests 2>/dev/null \
  | grep -vE "/${LINT_TOTAL}\]" || true)
if [ -n "$XREF_BAD" ]; then
  fail "린트 번호 크로스레퍼런스가 실제 분모(${LINT_TOTAL})와 불일치:"
  printf '%s\n' "$XREF_BAD" | sed 's/^/         /'
fi
[ "$FAIL" -eq 0 ] && ok "린트 번호 크로스레퍼런스 ${LINT_TOTAL}건 정합 확인"

if [ "$FAIL" -ne 0 ]; then
  echo "정합성 린트 실패 — 위 FAIL 항목을 수정하세요."
  exit 1
fi
echo "정합성 린트 통과"
