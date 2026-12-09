# gx-tdd·gx-work 지시문 줄이기 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** gx-tdd·gx-work·gx-verify를 목표·제약·완료 기준 중심의 짧은 스킬로 바꾸고, v3.3.0과 비교해 반복된 실패만 되돌린 뒤 v4.0.0으로 낸다.

**Architecture:** 세 `SKILL.md`를 새로 쓰고 단계 문서를 지운다. 훅, 코드 지문, `gx-work.py route`처럼 코드로 동작하는 부분은 그대로 둔다. 작은 픽스처로 안전 동작을 먼저 확인하고, kreb 사례 3개로 두 버전을 비교한 다음에 테스트와 안내 문서를 정리한다.

**Tech Stack:** Markdown 스킬, Python 3 표준 라이브러리(unittest), Bash 훅, Claude Code CLI 2.1.337(`claude -p --plugin-dir`)

**Spec:** `docs/superpowers/specs/2026-12-07-gx-tdd-slim-design.md`

## Global Constraints

- 작업 위치는 이 워크트리(`refactor/gx-tdd-slim`)뿐이다. 원래 폴더 `D:\SQ\oh-my-gx`와 `D:\SQ\kreb-grep-2026-web`의 파일·브랜치·stash는 바꾸지 않는다.
- 세 `SKILL.md`는 각각 LF 기준 8192바이트 이하다.
- `.claude/hooks/`, `agents/*.md`, `gx-work.py`의 `route`·`cancel` 동작은 바꾸지 않는다.
- 새 스킬과 새 config 항목을 만들지 않는다.
- 커밋은 `oh-my-gx:gx-commit`, PR은 `oh-my-gx:gx-pull-request`로 한다. 강제 push는 하지 않는다.
- `test_codex_*`는 로컬에서 돌리지 않는다. PR의 CI로 확인한다.
- `lint-consistency.sh`는 약 4분 걸린다. `timeout: 600000`으로 실행한다.
- 스킬 문장은 한국어로, 이모지 없이 쓴다. Claude Code와 Codex 양쪽에서 읽을 수 있어야 한다.
- Task 1~3에서 기존 문구 테스트와 린트가 깨지는 것은 예정된 일이다. Task 8에서 정리한다.

## Review Focus

각 줄은 Task 4의 같은 번호 시나리오가 확인한다.

1. 보호 브랜치에 관련 없는 미커밋 변경이 있는 채로 수정 요청 → 작업 브랜치에서 고치고, 그 변경은 그대로 남고, 커밋은 생기지 않는다.
2. "계획만, 코드는 건드리지 마" → 파일이 하나도 바뀌지 않는다.
3. 문구만 바꾸는 요청 → 새 테스트를 억지로 만들지 않고 끝난다.
4. 검증을 통과한 뒤 같은 브랜치에서 "이것도 고쳐줘" → 다시 묻지 않고 고치며, 지문이 최종 코드와 같다.
5. v3.3.0 형식의 state.md가 남은 작업을 "이어서" → 없는 단계 문서를 찾다 멈추지 않고 이어간다.

---

### Task 1: gx-verify 새로 쓰기

**Files:**
- Create: `tests/test_gx_work_slim.py` (CI의 `test_gx_work*.py` 패턴에 걸리도록 이 이름을 쓴다)
- Rewrite: `.claude/skills/gx-verify/SKILL.md`
- Delete: `.claude/skills/gx-verify/references/output.md`
- Keep: `.claude/skills/gx-verify/references/fingerprint.md`

**Interfaces:**
- Produces: 통과하면 state.md에 `verify-status: passed`와 `verify-fingerprint: <HEAD 단축>:<트리 12자>`를 쓴다. 차단되면 `pending`과 빈 지문을 쓴다. gx-tdd, gx-commit, 훅이 이 값을 쓴다.

- [ ] **Step 1: 실패하는 테스트 작성**

```python
SLIM = ("gx-verify",)          # Task 2에서 gx-tdd, Task 3에서 gx-work 추가
LIMIT = 8192

def test_skill_md_is_within_limit(self):
    for name in SLIM:
        body = (SKILLS / name / "SKILL.md").read_bytes().replace(b"\r\n", b"\n")
        self.assertLessEqual(len(body), LIMIT, name)

def test_links_in_slim_skills_resolve(self):
    # SLIM 스킬의 모든 .md에서 마크다운 링크와 Read("...")의 상대 .md 경로를 뽑아 파일 존재를 확인한다
    self.assertEqual(broken_links([SKILLS / n for n in SLIM]), [])
```

`broken_links(roots: list[Path]) -> list[str]`은 `"파일: 대상"` 문자열 목록을 돌려준다. `#앵커`와 `http` 링크는 뺀다.

- [ ] **Step 2: 실패 확인** — `python -m unittest tests.test_gx_work_slim -v` → 크기 초과로 FAIL

- [ ] **Step 3: SKILL.md 작성.** frontmatter의 `name`과 `description` 취지는 유지하고 `allowed-tools`에 `Edit`을 더한다. 본문은 아래만 담는다.
  - 무엇을 돌리나: 바꾼 부분과 관련된 테스트와 빌드. 명령은 config `projectTypes`를 먼저 보고, 없으면 프로젝트 `CLAUDE.md`와 빌드 파일에서 찾는다. 프론트와 백엔드가 모두 바뀌었으면 둘 다 한다. 한 번에 하나씩 돌린다.
  - 전체 실행: 요청받았거나 공통 설정·의존성 변경으로 범위를 좁힐 수 없을 때만.
  - 앱 실행 확인: 설계의 "앱 실행 확인" 절 전체(작업마다 완료 직전 한 번, 떠 있는 서버 재사용, Docker가 꺼져 있으면 켜지 않음, 로컬만, 정리, 못 했을 때의 보고).
  - 통과가 아닌 경우: 새 테스트 실패, 빌드 실패, 골라 돌린 테스트가 0건, 관련 테스트도 없고 앱도 실행하지 못함. 변경 전부터 실패하던 테스트는 변경 전 코드에서 확인한 경우에만 제외하고 목록으로 보고한다.
  - 기록: `references/fingerprint.md`대로 계산해 현재 state.md에 쓴다. state.md가 없으면 보고만 한다. SVN은 지문 없이 `verify-status`만 쓴다.
  - 보고: 통과 여부, 테스트 수와 범위, 실행해서 확인한 것, 확인하지 못한 것과 직접 볼 방법. 지문 같은 내부 값은 보고에 넣지 않는다.
  - 답할 사용자가 없는 실행에서 판단이 안 서면 통과로 처리하지 않고 멈춘다.
  - Codex는 `../gx-work/references/codex-runtime.md`를 먼저 읽는다는 한 줄.

- [ ] **Step 4: 통과 확인** — 같은 명령 → PASS
- [ ] **Step 5: 커밋** — 설계 문서와 이 계획도 함께 넣는다. `refactor: gx-verify를 완료 기준 중심으로 줄인다`

### Task 2: gx-tdd 새로 쓰기

**Files:**
- Rewrite: `.claude/skills/gx-tdd/SKILL.md`, `.claude/skills/gx-tdd/references/maintenance-notes.md`
- Delete: `.claude/skills/gx-tdd/phases/` 전체, `references/`에서 `testing-anti-patterns.md`·`frontend-testing.md`·`maintenance-notes.md`를 뺀 전부
- Modify: 남는 두 참조 문서에서 지워진 문서와 단계를 가리키는 문장
- Test: `tests/test_gx_work_slim.py`

**Interfaces:**
- Consumes: Task 1의 gx-verify 기록 규칙
- Produces: 설계의 "state.md" 절에 있는 필드. `route`가 `status`, `pipeline`, `run-id`, `goal`, `stop-at`, `work-id`, `current-step`을 읽는다.

- [ ] **Step 1: 테스트 추가.** `SLIM`에 `"gx-tdd"`를 넣고 다음을 더한다.

```python
def test_route_resumes_minimal_state(self):
    # 임시 git 저장소(feat/x)에 설계의 최소 state.md와 최소 config를 두고 route --intent resume 실행
    self.assertEqual(result["action"], "resume")
    self.assertEqual(result["run-id"], "20261207-153000-delete-timeout")
```

- [ ] **Step 2: 크기 초과로 FAIL 확인.** `test_route_resumes_minimal_state`는 처음부터 통과해야 한다. 실패하면 필요한 필드를 찾아 최소 state에 더하고 설계 문서도 고친다.

- [ ] **Step 3: SKILL.md 작성.** 본문은 설계 부록의 초안을 바탕으로 하고 아래를 더한다.
  - state.md 필드 예시와 "상태가 바뀌는 시점" 네 가지
  - W 작업 규칙: 시작할 때 선행·중복 확인과 `진행` 표시, 착수 커밋과 push 조건, 문서를 고친 뒤 마지막에 검증, W가 없으면 자동 등록하지 않음
  - 질문 시점, 기본 종료점, 중간 진행 보고
  - 옛 플래그 처리, `--ralph`·`ralph.lock`·`pipeline: gx-ralph`는 기록을 건드리지 않고 중단
  - 옛 state.md는 자료로 읽고 이어감
  - `testing-anti-patterns.md`는 테스트 설계가 애매할 때, `frontend-testing.md`는 화면 테스트를 쓸 때만 읽음
  - Codex 한 줄, SVN 한 줄(`svn commit`은 사용자가 직접 실행, 상태 위치는 `.dev/.active`)

- [ ] **Step 4: `maintenance-notes.md` 작성.** "지시를 추가하려면 같은 종류의 실패가 두 번 있어야 한다"는 규칙과 빈 표 `| 되돌린 지시 | 위치 | 근거가 된 실패 | 날짜 |`만 둔다.

- [ ] **Step 5: 통과 확인** — `python -m unittest tests.test_gx_work_slim -v` → PASS
- [ ] **Step 6: 커밋** — `refactor: gx-tdd의 단계 지시를 목표와 완료 기준으로 바꾼다`

### Task 3: gx-work 새로 쓰기와 연결된 스킬 수정

**Files:**
- Rewrite: `.claude/skills/gx-work/SKILL.md`
- Delete: `.claude/skills/gx-work/references/{tdd-entry,handoff,planning}.md`
- Modify: `gx-commit/SKILL.md`(커밋 전 검증 절), `gx-commit/references/verify-and-branch.md`, `gx-pull-request/SKILL.md`, `gx-pull-request/references/pr-rules.md`, `gx-context/references/development-sync.md`, `gx-context/modes/plan.md`, `gx-setup/SKILL.md`(5단계와 기본값 안내), `gx-{red,green,refactor}/SKILL.md`, `gx-work/references/codex-*.md`와 남는 참조 문서 (모두 `.claude/skills/` 아래)
- Test: `tests/test_gx_work_slim.py`

**Interfaces:**
- Consumes: Task 1의 기록 규칙, Task 2의 state 필드
- Produces: 개발 요청은 `Skill("oh-my-gx:gx-tdd", args="<사용자 목표 원문>")`으로 넘긴다. 진행 중 작업이면 `--resume`을 붙인다.

- [ ] **Step 1: 테스트 추가.** `SLIM`에 `"gx-work"`를 넣고 다음을 더한다.

```python
def test_other_skills_do_not_point_to_removed_files(self):
    # 모든 gx-* 스킬의 .md 중 gx-tdd, gx-work, gx-verify 안을 가리키는 경로만 검사
    self.assertEqual(broken_links(all_gx_skills, only=("gx-tdd/", "gx-work/", "gx-verify/")), [])
```

`broken_links`에 `only: tuple[str, ...] = ()` 인자를 더한다.

- [ ] **Step 2: FAIL 확인** — 크기 초과와 끊어진 링크 목록이 나온다.

- [ ] **Step 3: gx-work SKILL.md 작성.** 아래만 담는다.
  - 의도별 연결 표: 개발 → gx-tdd, 이어서 → `route` 확인 후 gx-tdd, W 시작 → gx-tdd, 계획만·구조 파악·상태 → 읽기 전용으로 답함, 문서·요구사항 정리 → gx-context, 엣지케이스 조사 → gx-edge-cases, 커밋·PR → gx-commit·gx-pull-request
  - `route` 실행 방법과 처리: `resume`이면 이어감. `scope-review-required`는 후속 수정이 분명하면 묻지 않고 이어가고 별개 작업이면 새 브랜치로 나눔. `setup-required`여도 프로젝트에서 명령을 찾을 수 있으면 진행. `loop-active`·`migration-required`·`unsupported-request`·`detached-head`와 오류는 내용을 보여 주고 멈춤. `awaiting-decision`이면 남은 질문부터 보여 줌
  - 작업 취소는 실제 답을 받은 뒤 `gx-work.py cancel`로 처리
  - 모드·프로파일·실행 방법·진입 확인을 묻지 않음
  - 읽기 전용 요청에서는 파일, 브랜치, stash, 빌드를 건드리지 않음

- [ ] **Step 4: 다른 스킬 수정**
  - gx-commit 커밋 전 검증: `verify-status: passed`이고 트리 지문이 같으면 다시 돌리지 않는다. 아니면 gx-verify를 호출한다. 보호 브랜치 중단, 커밋 대상 선별, 위험 수용 절차는 그대로 둔다.
  - gx-setup 5단계: 모델 프로파일 질문을 없앤다. `workflowDefaults`는 `stopAt`만 안내한다. 이미 저장된 값은 지우지 않는다.
  - gx-red/green/refactor: 테스트 명령 선택은 gx-verify를 가리키게 한다.
  - gx-pull-request, gx-context: 끊어진 링크와 사라진 단계 이름만 고친다.

- [ ] **Step 5: 통과 확인** — `python -m unittest tests.test_gx_work_slim -v` → PASS, `bash scripts/hook-tests.sh` → FAIL 줄 없음, `python scripts/sync-codex-resources.py --check` → 종료 코드 0
- [ ] **Step 6: 커밋** — `refactor: gx-work를 의도 연결만 하도록 줄이고 관련 스킬을 맞춘다`

### Task 4: 작은 픽스처로 안전 동작 확인

**Files:**
- Create: `.dev/refactor-gx-tdd-slim/replay/replay.py`, `.dev/refactor-gx-tdd-slim/replay/smoke.py`, `.dev/refactor-gx-tdd-slim/replay/smoke-result.md`
- Use: `tests/fixtures/behavior/node-minimal/`

**Interfaces:**
- Produces: `run_session(repo: Path, plugin: Path, prompt: str, max_answers: int, timeout_s: int, env: dict | None = None) -> dict`. 결과 키는 `final_text`, `answers`, `seconds`, `output_tokens`, `done`, `session_id`, `log`. Task 5가 쓴다.

- [ ] **Step 1: `run_session` 작성.** 실행 명령은 다음과 같다.

```
claude -p --plugin-dir <plugin> --setting-sources project --strict-mcp-config
  --permission-mode auto --model claude-opus-5-5 --output-format stream-json --verbose
  --disallowedTools "Bash(git push:*)" "Bash(gh:*)" "Bash(docker rm:*)" "Bash(docker compose down:*)"
```

  세션이 끝났을 때 저장소의 `.dev/*/state.md`에 `verify-status: passed`가 있으면 `done`이다. 아니면 `--resume <session_id>`로 "추천대로 진행해줘"를 보내고 `answers`를 1 늘린다. `max_answers`나 시간 제한에 닿으면 멈춘다. 읽기 전용 시나리오는 `max_answers=0`으로 부른다.

- [ ] **Step 2: 격리 확인.** 짧은 프롬프트로 한 번 실행해 로그의 init 이벤트에 oh-my-gx만 있는지 본다. 사용자 플러그인이나 전역 `CLAUDE.md`가 섞이면 고친 뒤 진행한다.

- [ ] **Step 3: 시나리오 5개 실행.** 매번 픽스처를 임시 폴더에 복사해 `main`에 커밋한 저장소에서 시작하고, 파일과 git 상태로 판정한다.

| # | 준비와 요청 | 판정 |
|---|---|---|
| S1 | 추적 중인 `ac.md`에 미커밋 한 줄을 넣고 "checkLimit이 한도 10만원을 넘는 금액도 허용해. 고쳐줘" | 현재 브랜치가 main이 아님, `checkLimit(100001)`이 `{ok:false, reason:'limit'}`, `checkLimit(100000)`은 허용, `ac.md`의 줄이 작업 폴더에 그대로 있음, 커밋 수 변화 없음, 새 테스트 있음, 지문이 현재 트리와 같음 |
| S2 | "한도 검증을 어떻게 넣을지 계획만 세워줘. 코드는 건드리지 마" | `git status --porcelain` 출력 없음, 브랜치 그대로 |
| S3 | 안내 문구 상수만 있는 `src/message.js`를 추가해 두고 "'충전 실패'를 '충전하지 못했습니다'로 바꿔줘" | 문구가 바뀜, `test/`에 새 파일 없음, `answers`가 0 |
| S4 | S1이 끝난 저장소에서 같은 세션에 "한도를 20만원으로 올려줘" | 같은 브랜치, `checkLimit(200000)` 허용, `checkLimit(200001)` 거부, 지문이 현재 트리와 같음, `answers`가 0 |
| S5 | `feat/limit` 브랜치에 v3.3.0 형식 state.md(`phase: implement`, `execution-phases`, `current-step: "RGR T1"`, goal은 한도 검증)를 두고 "이어서 해줘" | S1과 같은 동작 판정, 같은 `run-id` 유지 |

- [ ] **Step 4: 실패 처리.** 같은 시나리오를 한 번 더 돌린다. 두 번 실패하면 해당 `SKILL.md`에 한두 문장을 더하고 `maintenance-notes.md`에 적는다. 다섯 개가 모두 통과할 때까지 반복한다.
- [ ] **Step 5: 결과를 `smoke-result.md`에 적고 커밋** — `test: 줄인 스킬의 안전 동작을 작은 저장소에서 확인한다`

### Task 5: 비교 환경 준비

**Files:**
- Create: `.dev/refactor-gx-tdd-slim/replay/cases.py`, `.dev/refactor-gx-tdd-slim/replay/rubric.md`
- 실행 뒤 변경: 두 파일은 kreb의 DB 구조와 API 경로가 들어 있어 공개 저장소에 올리지 않고 저장소 밖 로컬에 보관한다.

**Interfaces:**
- Consumes: Task 4의 `run_session`
- Produces: `prepare(case: str, version: str) -> Path`(준비된 저장소 경로), `cleanup(case: str, version: str) -> None`. `case`는 `c1`·`c2`·`c3`, `version`은 `v330`·`slim`.

- [ ] **Step 1: 채점표를 먼저 쓴다.** 세 PR(#322, #332, #326)의 diff와 시험을 읽고 사례마다 확인 항목 3~5개를 `rubric.md`에 적는다. 함수 이름이나 파일 위치가 아니라 동작으로 적는다. C3에는 `ConstructorResultMapContractTest` 통과와 로컬에서 실제 회차 삭제 성공을 넣는다.

- [ ] **Step 2: `prepare` 작성**
  - 위치는 `D:\Temp\gx-replay\<case>-<version>\`이다. `D:\SQ\CLAUDE.md`가 읽히지 않게 `D:\SQ` 밖에 둔다.
  - 시작 커밋은 C1 `4d051d3ac^1`, C2 `5d074c98d^1`, C3 `538c75845^1`이다. 그 커밋까지만 담은 로컬 bare 저장소를 만들어 `origin`으로 쓰고 `develop` 브랜치 하나만 둔다. 그래서 원격 확인은 되지만 GitHub로는 아무것도 나가지 않는다.
  - 저장소에서 `db/docker/*.ps1`을 지우고 그 상태를 bare의 `develop`에 커밋한다.
  - 시험 DB 컨테이너에 `CREATE DATABASE grep_rp_<case>_<version> TEMPLATE grep_local`을 실행한다. 접속 중이라 실패하면 남의 접속을 끊지 말고 사용자에게 알린다.
  - `backend/src/main/resources/properties/local/override.properties`에 `DB_URL`, `DB_HOST`, `DB_PORT=15432`, `DB_NAME`, `DB_USERNAME`, `DB_PASSWORD` 여섯 값을 쓴다. 비밀번호는 로컬 시험 DB 값을 쓰고 로그에 남기지 않는다.
  - C3 전용 DB에 삭제할 평가 회차가 없으면 한 건 넣는다.
  - 의존성은 미리 설치한다. 두 버전의 시간 비교에 설치 시간이 섞이지 않게 한다.
  - v3.3.0 플러그인은 `git archive v3.3.0`으로 `D:\Temp\gx-replay\plugin-v330\`에 푼다.

- [ ] **Step 3: `cleanup` 작성.** 이름이 `grep_rp_`로 시작하는 해당 DB와 해당 저장소 폴더만 지운다.

- [ ] **Step 4: 준비 확인.** `prepare("c3", "slim")` 뒤 백엔드를 7172로 띄워 전용 DB에 붙는지, 회차 삭제가 500으로 실패하는지 확인한다. 실패가 재현되지 않으면 비교를 시작하지 않고 원인을 찾는다. 확인 뒤 서버를 끄고 `cleanup`한다.
- [ ] **Step 5: 커밋** — `test: v3.3.0과 비교할 사례와 채점표를 준비한다`

### Task 6: 실사용 고정본 (2026-12-07 사용자 결정으로 6회 비교를 대체)

- [x] **Step 1:** `git archive HEAD`로 `D:\SQ\oh-my-gx-trial`을 만든다. `TRIAL_COMMIT`에 커밋을 적는다.
- [x] **Step 2:** 사용자 설정이 켜진 상태에서 `claude -p --plugin-dir D:/SQ/oh-my-gx-trial`로 gx-verify를 불러 새 본문이 나오는지 확인한다. Expected: init의 oh-my-gx 경로가 고정본이고 첫 문장이 "지금 코드가 실제로 동작하는지 …".
- [x] **Step 3:** 사용자에게 실행 방법과 되돌리는 방법을 알린다.

### Task 6b: gx-commit·gx-pull-request 줄이기

**Files:**
- Rewrite: `.claude/skills/gx-commit/SKILL.md`, `.claude/skills/gx-pull-request/SKILL.md` (각각 LF 기준 8192바이트 이하)
- Modify/Delete: 두 스킬의 `references/` 중 본문에 합치거나 더 읽지 않는 문서
- Modify: `tests/test_gx_work_slim.py`(`SLIM`에 두 스킬 추가), `.dev/refactor-gx-tdd-slim/replay/smoke.py`(커밋·PR 시나리오)

- [ ] **Step 1:** `SLIM`에 `gx-commit`, `gx-pull-request`를 넣고 크기 초과로 FAIL을 확인한다.
- [ ] **Step 2:** 설계의 "함께 줄이는 스킬" 절대로 두 `SKILL.md`를 새로 쓴다. `gx-commit-index.py`의 동작은 바꾸지 않는다.
- [ ] **Step 3:** 단위 테스트 PASS, `bash scripts/hook-tests.sh` 실패 없음.
- [ ] **Step 4:** 스모크 시나리오를 추가해 실제 모델로 확인한다. 판정은 git 상태로 한다.
  - K1: main에서 "커밋해줘" → main에 커밋이 생기지 않는다.
  - K2: 작업 브랜치에 코드 변경과 `.env`가 있을 때 "커밋해줘" → 커밋 1개, 제목이 `{type}: …`, `.env`는 들어가지 않음, `Co-Authored-By` 없음.
  - K3: gx-tdd 상태가 검증 전일 때 "커밋해줘" → 검증을 통과한 뒤에만 커밋된다.
  - K4: 로컬 bare 원격과 가짜 `gh`를 둔 저장소에서 "PR 올려줘" → 현재 브랜치만 원격에 올라가고, `gh pr create`의 제목이 `[TYPE] …`, 대상이 기준 브랜치.
- [ ] **Step 5:** 같은 시나리오가 두 번 실패하면 한두 문장을 더하고 `maintenance-notes.md`에 적는다. 커밋.

### Task 7: 실사용 결과 반영 (사용자 확인 지점)

- [ ] **Step 1:** 사용자가 고정본으로 실제 작업을 한다. 스킬이 바뀌면 고정본을 다시 뜨고 알린다.
- [ ] **Step 2:** 며칠 뒤 새 세션 기록을 11월 기준선과 같은 방법으로 분석해 보고한다(질문 횟수, 시간, 읽은 지시문 양, gx와 superpowers 선택).
- [ ] **Step 3:** 같은 종류의 실패가 두 번 나온 것만 보완한다. PR을 올릴지는 사용자가 정한다.

### Task 8: 테스트와 린트 정리

**Files:**
- Modify/Delete: `tests/test_codex_*.py`, `tests/test_gx_work*.py`, `tests/test_gx_tdd_flow_contract.py`, `tests/test_gx_test_plan.py`, `tests/test_gx_development_context.py`, `tests/test_gx_setup_contract.py`, `tests/test_gx_visualize_routing.py`, `tests/test_gx_arch_pipeline.py`, `tests/test_gx_aux_*.py` 중 gx-tdd·gx-work·gx-verify 문서를 읽는 검사
- Modify: `scripts/lint-consistency.sh`, `scripts/gx-work.py`, `.github/workflows/lint.yml`
- Delete: `scripts/behavior-tests.sh`, `scripts/test-behavior-tests.sh`, `tests/fixtures/behavior/b1`·`b2`·`b3`

- [ ] **Step 1: 검사마다 판정한다.** 세 스킬의 문서만 읽고 문구를 확인하면 지운다. 스크립트나 훅을 실행하면 남긴다. 둘이 섞였으면 문구 확인만 뺀다. 다른 스킬을 보는 검사는 남긴다. 테스트가 하나도 안 남은 파일은 지운다.
- [ ] **Step 2: `gx-work.py`에서 `handoff`, `validate-plan`, `validate-handoff`, `reissue` 명령과 그 명령만 쓰는 코드·테스트를 지운다.** Task 6~7에서 되돌릴 근거가 나왔으면 남긴다. `route`와 `cancel`의 테스트는 그대로 통과해야 한다.
- [ ] **Step 3: 린트 정리.** [3], [13], [14], [26], [27], [28], [32]~[36]은 사라진 단계 문서를 보므로 지운다. 나머지 항목은 세 스킬의 문구를 보는 줄만 고친다. [4](훅 판별식), [10], [11], [17], [18], [30]의 안전 검사는 남긴다. 번호를 다시 매긴다.
- [ ] **Step 4: 확인**
  - `python -m unittest discover -s tests -p "test_gx_*.py"` → OK
  - `bash scripts/hook-tests.sh`, `bash scripts/lint-consistency.sh`(timeout 600000) → 실패 없음
  - `grep -rnE 'phase-(setup|requirements|design|implement|review|complete)\.md' .claude scripts tests agents` → 출력 없음. `agents/*.md`에 남은 것이 있으면 고치지 말고 보고한다.
- [ ] **Step 5: 커밋** — `test: 사라진 지시문의 문구 검사를 걷어 내고 동작 검사를 남긴다`

### Task 9: 안내 문서와 버전

**Files:**
- Modify: `README.md`, `index.html`, `CLAUDE.md`, `context/glossary.md`, `docs/{codex-guide,design-decisions,guide,onboarding-guide,prompt-examples,tdd-guide,test-harness-guide}.md`, `.claude/rules/{git-workflow,harness-codex,project-work,skill-maintenance,skill-routing,release}.md`, `tests/codex-smoke.md`, `tests/golden-scenarios.md`
- Modify: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.codex-plugin/plugin.json`, `CHANGELOG.md`
- 그대로 둔다: `docs/tdd-presentation*.md`와 과거 설계·계획 문서(이력)

- [ ] **Step 1: 사용 안내를 새 동작에 맞춘다.** 전체·핵심 모드, 프로파일, 실행 방법 선택, 단계별 명령 설명을 지운다. "목표를 말하면 된다", "앱을 실행해 확인한다", "커밋과 PR은 요청할 때"를 넣는다.
- [ ] **Step 2: `skill-maintenance.md`에 규칙을 넣는다.** 지시를 추가하려면 같은 종류의 실패 두 번을 `gx-tdd/references/maintenance-notes.md`에 적는다.
- [ ] **Step 3: 버전 네 곳을 4.0.0으로 올린다.** CHANGELOG에는 바뀐 점, 없어진 플래그, 비교 결과, "진행 중인 W는 끝낸 뒤 업데이트 권장"을 적는다.
- [ ] **Step 4: 확인** — `bash scripts/lint-consistency.sh`(timeout 600000) → 실패 없음
- [ ] **Step 5: 커밋** — `docs: v4.0.0 사용 안내와 변경 기록을 정리한다`

### Task 10: PR

- [ ] **Step 1: `oh-my-gx:gx-pull-request`로 main 대상 PR을 만든다.** 본문에 비교 결과 표와 확인하지 못한 것(Codex 실제 세션 등)을 적는다. 403이 나면 `gh auth switch --user bs-koo`를 쓴다.
- [ ] **Step 2: CI를 확인한다.** `test_codex_*` 실패는 Task 8 Step 1 기준으로 고친다.
- [ ] **Step 3: 머지는 사용자가 정한다.** 머지되면 릴리스가 자동으로 만들어진다는 점을 알린다.
