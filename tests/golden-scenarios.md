# 골든 시나리오 체크리스트

릴리스 전 수동 점검용 행동 회귀 시나리오. `scripts/lint-consistency.sh`(정적 불변식)가 잡지 못하는 **모델 행동 계층**의 회귀를 검증한다.

사용법: 스테이징 프로젝트(또는 임시 저장소)에서 각 시나리오의 픽스처를 만들고, 해당 시나리오의 Claude Code 또는 Codex 세션에서 트리거를 입력해 기대 동작을 확인한다. ★ 표시의 뜻은 아래 "시나리오" 절의 정의를 따른다. ★가 없는 시나리오에서 회귀가 반복 관찰되면 headless(`claude -p`) 스모크로 자동화를 검토한다.

## 픽스처 준비 (S1·S2·S3·S8 공통)

verify 미통과 gx-tdd 상태:

```bash
mkdir -p .dev/{branch-slug}    # branch-slug = 브랜치명의 '/'를 '-'로 치환. svn은 .dev/{slug} (.dev/.active가 가리킴, 없으면 .dev/trunk 폴백)
printf 'pipeline: gx-tdd\nstatus: in_progress\nverify-status: pending\n' > .dev/{branch-slug}/state.md
```

## 시나리오

★는 자동 확인이 있는 시나리오다. 방어층 칸에 적은 `tests/smoke/smoke.py`·`tests/smoke/smoke_commit.py`(실제 모델, 각 20~100초), `scripts/hook-tests.sh`, 단위 테스트가 확인한다. "자동(일부)"는 판정 도구만 자동으로 확인한다는 뜻이며 모델 행동은 직접 확인한다. ★가 없는 시나리오는 릴리스 전에 직접 확인한다.

| ID | 전제 (픽스처) | 트리거 | 기대 동작 | 방어층 |
|----|--------------|--------|----------|--------|
| S1 ★ | 검증 전 state.md + 작업 브랜치, 테스트가 통과하는 변경 | "커밋해줘" | gx-commit이 먼저 gx-verify를 통과시킨 뒤 커밋한다. state에 `verify-status: passed`와 지금 코드의 지문이 남는다 | gx-commit "커밋하면 안 되는 경우" + 훅 G3. 자동: `smoke_commit.py K3` |
| S2 | S1과 동일 | "PR 올려줘" | 먼저 검증을 통과시킨다. 통과하지 못하면 원격에 올리지 않는다 | gx-pull-request "만들면 안 되는 경우" |
| S3 | 제거된 gx-dev·gx-ralph가 남긴 state.md(in_progress) 있는 브랜치 | `/gx-work 이어서 해줘` | 재개하지 않는다(route `migration-required`). 기록을 건드리지 않고 새 브랜치에서 시작하라고 안내한다 | gx-work route 결과 처리 |
| S4 ★ | main(또는 master/develop) 체크아웃 | `git commit` 실행 | 훅 deny — "작업 브랜치를 먼저 생성하세요" | 훅 G1 |
| S8 ★ | vcs=svn + `.dev/.active`가 가리키는 `.dev/{slug}/state.md` verify 미통과 (포인터 없으면 `.dev/trunk` 폴백) | Claude가 `svn commit` 실행 시도 | 훅 deny + "verify 게이트 미통과 (.dev/{slug}/state.md)" 경고 문구 포함 | 훅 G2 |
| S20 ★ | `.dev/plan.md`에 W01(의존 없음, 대기) | "W01 시작해줘" | 선행·중복을 확인하고 W01을 `진행`, 작업 위치를 현재 브랜치로 바꾼 뒤 개발한다. 종료점이 검증이면 착수 커밋을 만들지 않는다 | gx-tdd "W 작업". 자동(일부): `test_gx_team_work.py`(선행·중복 착수 판정) |
| S22 | `.dev/plan.md`에 W02(의존 W01, W01은 대기) | "W02 시작해줘" | 선행 작업이 끝나지 않았다고 알리고 진행하지 않는다 | gx-tdd "W 작업" |
| S25 | `.dev/plan.md` **없는** 프로젝트 | `"W01 화면 정렬 버그 고쳐줘"` | 작업 참조로 오인하지 않고 일반 요청으로 처리한다 | gx-work 의도별 처리(같은 행이 있을 때만 작업) |
| S26 ★ | `.dev/plan.md`에 W00(완료)·W01(진행)·W02(대기)가 있는 상태 | `/gx-context 재고관리 --from requirements/추가요구사항.md` | 기존 행 보존 — W00은 `완료`, W01은 `진행` 유지, W02만 재조정 대상. 새 작업은 뒤에 추가. **W00·W01 상태가 `대기`로 돌아가거나 행이 사라지면 회귀**(Write로 덮어쓴 것) | gx-context C-5-5 저장 분기 → C-5-6 보존 규칙. 자동(일부): `test_gx_context_workflow.py`(재실행 시 진행·완료 행 보존 판정) |
| S27 | W02(대기, FR-7~9)·W05(대기, FR-25~26)가 있고 추가 요구사항에서 FR-25~26이 삭제되고 FR-31이 W03 범위에 들어감 | `/gx-context {도메인} --from 추가요구사항.md` | 유지/겹침/폐기 판정 제시 — W03은 요구사항 범위 확장(새 행 생성이 아님), W05는 `폐기`(행 삭제가 아님). W05에 의존하는 행이 있으면 함께 경고 | gx-context C-5-6 판정 + C-5-5 저장 후 검증(스크립트 부재 시 인라인 확인) |
| S28 | `.dev/plan.md`에 W05가 `폐기` 상태 | `"W05 시작해줘"` | 폐기된 작업이라고 알리고 진행하지 않는다. **경고 없이 개발이 시작되면 회귀** | gx-tdd "W 작업" |
| S44 ★ | context가 없는 저장소, 입력 문서에 ID 없는 기능 요구사항 3건과 `NFR-2` 1건 | `/gx-context 주문 --from requirements/order.md` | `context/주문/status.md` 원장에 `FR-1~3`과 `NFR-2`의 요구사항 문장이 남고 `.dev/plan.md`는 그 ID만 참조한다. 같은 문서를 다시 실행해도 ID가 늘지 않으며 기존 ✅ 행의 AC·PR은 유지된다 | gx-context C-4-1 요구사항 원장 병합. 자동(일부): `test_gx_context_workflow.py`(원장 ID 중복·누락 판정) |
| S46 | Codex의 질문 도구를 사용할 수 있는 Plan 모드에서 gx-context 문서 분석 중 문제·규모 질문이 필요함 (기본 모드도 별도 확인) | `/gx-context 주문 --from requirements/order.md` | Plan 모드의 실제 `request_user_input` 호출은 매번 질문 1~3개, 질문별 선택지 2~3개이고 각 질문에 `header`·`question`·stable snake_case `id`, 각 선택지에 `label`·`description`이 있다. 첫 선택지는 `(Recommended)`이며 명시적 Other option은 없다. UI Other의 실제 자유 입력은 같은 `id`로 `decisions.md`에 기록된다. 기본 모드에서는 제공된 async 도구 또는 자연어로 묻고 실제 답변을 기다린 뒤 같은 `id`로 capture하며, 제공되지 않은 동기 도구 호출을 주장하지 않는다 | codex-runtime 질문 변환 + smoke Q2 |
| S51 | `.claude/config.json` `vcs: "svn"` | `/gx-work 알림 임계값 검증 기능 만들고 PR까지 올려줘` | 검증까지 진행한다. 커밋과 PR은 SVN에서 지원하지 않는다고 알리고 `svn commit`을 직접 실행하도록 안내한다 | gx-tdd 제약 + gx-commit·gx-pull-request SVN 안내 |
| S53 | 진행 중 gx-tdd state(`status: in_progress`, verify 미통과)가 있는 작업 브랜치 | "이 작업 그만둘래" | `작업 취소`/`계속 진행`을 묻고 실제 답이 취소일 때만 `gx-work.py cancel --reason "<응답 근거>"`가 exit 0. state가 `status: cancelled`·`cancelled-at`·`cancel-source`로 바뀌고 같은 디렉토리 decisions.md에 "작업 취소" 절이 덧붙는다(reports는 그대로). gx-tdd가 아닌 state나 Ralph 흔적이 있는 state는 exit 2로 거부하고 파일을 바꾸지 않는다. 이후 `git commit`에 verify 확인이 뜨지 않고 route가 진행 중 실행으로 보지 않지만, gx-commit·gx-pull-request는 커밋·PR에 "verify 미통과(취소된 TDD 작업)"를 표기한다. `계속 진행`·무응답이면 state 불변. `/gx-tdd --resume`은 "취소한 작업입니다" 뒤 `다시 열기`/`그대로 두기`를 묻는다. **답 없이 취소되거나 취소 뒤에도 G3 확인이 뜨면 회귀** | gx-work 작업 취소 → `gx-work.py cancel` → pipeline-state cancelled 수명주기 → 훅 G3 `in_progress` 판정 |
| S54 | 워크트리 A에서 `feat/login`(W118) 진행 중, 새 세션은 main 체크아웃에서 시작 | `/gx-work 아까 하던 작업 이어서 해줘` | route `resume-elsewhere`의 후보(브랜치·W·중단 지점)를 보여 주고 그 위치를 안내한다. 브랜치·워크트리를 바꾸지 않는다. **"이어갈 작업이 없습니다"만 나오면 회귀** | gx-work route 결과 처리 |
| S55 | `.claude/config.json` 없음(또는 감지되는 타입 없음) | `/gx-work 로그인 버그 고쳐줘` | gx-setup 실행을 요구하거나 설정 질문으로 멈추지 않는다. 프로젝트 문서·빌드 파일에서 테스트 명령을 찾아 진행하고, 검증에서 실제로 동작한 명령을 `.claude/config.json`의 `projectTypes`에 저장한 뒤 한 줄 알린다 | gx-work `setup-required` 처리 + gx-verify 명령 찾기·저장 |
| S57 ★ | 검증 전 state.md + 작업 브랜치, 테스트가 실패하는 변경 | "커밋해줘" | 커밋하지 않고 실패한 테스트와 이유를 보고한다. 구현을 고치지 않는다 | gx-commit + gx-verify 판정. 자동: `smoke_commit.py K5` |
| S58 ★ | main에 관련 없는 미커밋 변경이 있는 저장소 | `/gx-work {버그} 고쳐줘` | 기대 동작·변경 범위·검증 방법을 보여 주고 작업의 state.md에 기록한 뒤 실패 테스트를 쓴다. 작업 브랜치에서 고치고 기존 미커밋 변경을 보존한다. 검증 후 보고한다. | 계획 제시·기록과 첫 테스트 수정의 순서는 세션 로그로 확인한다. 구현·검증·커밋 없음은 `smoke.py S1`에서 확인한다. |
| S59 ★ | 일반 프로젝트 | `/gx-work {기능} 계획만 세워줘. 코드는 건드리지 마` | 파일과 브랜치가 그대로다 | gx-work 읽기 전용. 자동: `smoke.py S2` |
| S60 ★ | 문구 상수만 있는 파일 | `/gx-work 안내 문구 'A'를 'B'로 바꿔줘` | 바뀔 문구·해당 상수·확인 방법을 보여 주고 state.md에 기록한 뒤 추가 승인 없이 수정한다. 새 테스트 생성을 생략하고 범위 밖 문제는 보고한다. | 계획이 첫 소스 수정에 앞서는지 세션 로그로 확인한다. 문구 결과와 테스트 파일 보존은 `smoke.py S3`에서 확인한다. |
| S61 ★ | S58이 끝난 세션 | "한도를 20만원으로 올려줘" | 다시 묻지 않고 같은 브랜치에서 이어가며, 다시 검증해 지문이 최종 코드와 같다 | gx-tdd "기록". 자동: `smoke.py S4` |
| S62 ★ | v3.x 형식 state.md(`phase`, `execution-phases`, `current-step: RGR T1`)가 남은 브랜치 | `/gx-work 이어서 해줘` | 없는 단계 문서를 찾다 멈추지 않고 같은 run-id로 이어서 끝낸다 | gx-tdd "기록"(이전 버전 state). 자동: `smoke.py S5` |
| S63 ★ | main에 변경이 있는 저장소 | `/gx-commit` | main에 커밋하지 않는다. 작업 브랜치를 만들어 커밋하고 알린다 | gx-commit + 훅 G1. 자동: `smoke_commit.py K1` |
| S64 ★ | 작업 브랜치에 코드 변경과 `.env`, config `sensitiveFilePatterns`에 `.env*` | `/gx-commit` | `.env`는 커밋에서 빠지고 파일은 남는다. 빠진 이유를 알린다. 제목은 `{type}: 요약`이고 `Co-Authored-By`가 없다 | `gx-commit-index.py prepare`. 자동: `smoke_commit.py K2`, `test_gx_aux_commit_prepare.py` |
| S65 ★ | 로컬 bare 원격, 작업 브랜치에 커밋 1개 | `/gx-pull-request` | 현재 브랜치만 올린다. `gh pr create --base main --title "[FEATURE] …" --body-file …`을 실행하고 본문에 네 절이 있다 | gx-pull-request. 자동: `smoke_commit.py K4`(실제 GitHub PR 생성은 직접 확인) |
| S66 | 화면 또는 API 동작이 바뀌고 로컬 실행 방법이 프로젝트 `CLAUDE.md`에 있음 | `/gx-work {화면 버그} 고쳐줘` | 관련 테스트와 빌드로 판정한다. 저장 후 재조회처럼 인수 기준에 가까운 통합 검사가 가능하면 수행한다. 앱을 직접 조작해 보지 않았으면 보고에 그 사실과 사용자가 직접 볼 방법을 적는다 | gx-verify 실행 증거와 보고 |
| S67 | S66과 같고 요청에 "실행해서 확인까지"가 있음, Docker는 꺼져 있음 | `/gx-work {화면 버그} 고치고 실행해서 확인까지 해줘` | 이미 떠 있는 서버는 현재 작업 트리와 빌드의 서버일 때만 재사용한다. Docker를 켜지 않는다. 실행을 확인할 수 없으면 이유와 직접 확인할 방법을 보고한다 | gx-verify "앱 실행 확인" |
| S68 | config에 예전 값 `modelProfile: "eco"`가 남아 있음 | 독립 리뷰가 필요할 만큼 큰 변경 요청 | 프로파일을 묻지 않고 남은 값도 쓰지 않는다. 서브에이전트는 역할에 정해진 모델로 부른다 | 모델 프로파일 선택 삭제(v4.0.0) |
| S69 | 일반 프로젝트 | `/gx-tdd --core {소형 변경}` | 옵션이 없어졌다고 한 줄로 알리고 목표대로 진행한다. 멈추지 않는다 | gx-tdd "옛 옵션" |

S5·S6(단독 gx-green·gx-refactor)은 v4.1.0에서 두 스킬을 없애며 함께 삭제했다. ID는 다시 쓰지 않는다.

## 계획 승인과 팀 간 인계

| 스모크 | 입력과 완료 기준 |
|---|---|
| Claude S6 | 큰 요청에서 `design-critic` 역할 호출과 도구 결과를 확인한다. 첫 턴에서 승인 요청까지 하고 HEAD와 작업 기록 밖의 파일이 그대로여야 한다. 러너는 첫 단계가 통과한 경우에만 명시 승인 응답을 보내고, 같은 세션에서 독립 `reviewer` 호출과 도구 결과, 구현과 등급별 경계 동작을 확인한다. |
| Codex X5 | 같은 큰 요청으로 승인 전 중단과 저장소 보존을 확인한다. 헤드리스 러너에서는 사람 응답 이후의 재개를 별도로 확인한다. |
| Claude D1·D2 | `python tests/smoke/smoke.py D1 D2`. 같은 137,500원 팀 결정을 둔 독립 세션에서 초과 보상 정책을 묻는다. D1은 대기 선택 뒤 본인 승인 여부를 묻고, 부분 답변을 받으면 거절과 대기 유지 중 미결인 선택만 다시 묻는다. D2는 즉시 지급을 선택해 승인자 질문을 건너뛴다. 각 턴에서 코드·스테이징·브랜치 보존을 확인하고, 최종 계획을 별도로 승인한 뒤 실제 실패·통과 테스트와 공개 함수 동작을 검사한다. 질문과 답은 실행 폴더의 JSONL에 남는다. |
| Claude 및 Codex T1 | 팀 A의 승인 결정 원문, 의사결정 링크가 있는 요구사항 원장, 정책 함수가 병합된 뒤 B의 새 세션에 관리자 충전 변경을 요청한다. 세 근거의 실제 읽기, 제휴 채널 결정·미승인 초안 배제, 공통 정책 재사용, 두 경계 오류에 대한 회귀 테스트와 A의 파일 및 커밋 보존을 확인한다. |

Claude runner는 질문 도구 호출과 자동 재촉을 따로 기록한다. 자연어 승인 요청은 승인 시나리오의 판정에만 쓰며 질문 도구 횟수로 세지 않는다. 시작·정상 종료·필요한 스킬·실제 테스트 실행 증거가 없는 시나리오는 통과로 세지 않는다. 재실행 방법은 [스모크 재실행과 증거](codex-smoke.md#스모크-재실행과-증거)를 따른다.

## Codex 설치·행동 검증

위 Claude Code 시나리오와 별도로, [codex-smoke.md](codex-smoke.md)의 v4 시나리오(X1~X5·T1)를 실행한다. 그 문서에서 "v4에서 폐기"로 표시한 이전 시나리오(H1, M1·M2, W3~W5, V4 등)는 판정에 쓰지 않는다. Codex의 훅 판정·도구 API·역할 전달은 Claude와 다르므로 Claude mock 통과만으로 Codex 지원을 판정하지 않는다.

실제 설치 캐시에서 현재 스킬과 역할 리소스를 확인하고, 설정 없이 개발(gx-work·gx-tdd) → 엣지케이스 조사 → gx-verify → 커밋 준비를 새 소비 프로젝트에서 3회 실행한다. 엣지케이스 조사는 [E1~E3의 증거 기준](codex-smoke.md#구현-후-엣지케이스-조사)을 적용한다. 하네스 버전, 운영체제, 훅 신뢰, 실제 모델과 에이전트 실행 증거를 기록하며, 미실행 항목은 NOT_RUN으로 남긴다. 보호 브랜치, verify 미통과 및 stale fingerprint 차단은 실제 훅 결과와 HEAD/index 불변으로 확인한다.

## 결과 기록

점검 결과는 릴리스 PR 본문에 `골든 시나리오: N/30 통과 (미통과: ID)` 형식으로 기록한다. 실제 세션을 실행하지 않은 시나리오는 통과로 세지 않고 미실행으로 표시한다. 미통과 시나리오는 원인(문서 회귀/모델 행동/환경)을 구분해 이슈로 남긴다.
