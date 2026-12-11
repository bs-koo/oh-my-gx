# Codex 모델 정책

이 파일은 [공통 실행 규약](codex-runtime.md)에서 읽는다. Claude의 `Task`·frontmatter 모델은 그대로 쓴다. 아래는 Codex 디스패치에만 적용한다.

## 선택과 설정

설치된 [모델 helper](../../../../scripts/codex-model-policy.py)는 같은 설치 루트의 `codex-roles/index.json`에서 역할의 티어를 읽는다(역할 원본의 `opus`는 `high`, `sonnet`은 `mid`). 현재 역할은 모두 `high`다. 파이프라인이나 작업 크기로 티어를 바꾸지 않고, 표준/에코 프로파일과 config에 남은 `modelProfile`은 쓰지 않는다.

기본 `high`는 최신 허용 Astra/low, `mid`는 최신 허용 Sol/medium이다. 버전 번호를 고정하지 않고 실행 시점의 모델 목록에서 요청 effort를 지원하는 `gpt-<숫자 버전>-astra|sol` 이름을 숫자로 비교한다(6.10은 6.9보다 높다). 날짜 snapshot·preview·latest 별칭의 순서는 이름으로 추측하지 않는다. `high`/`mid`는 모델 티어이며 추론 강도 이름이 아니다. 명시적 프로젝트 effort override와 현재 부모 세션 effort는 유지한다.

선택적 `codex.modelTiers`로 티어별 계열(`family`) 또는 모델(`model`)과 effort를 정한다. 둘을 함께 넣지 않는다. `model`을 정하면 더 높은 버전이 허용돼도 그 모델을 유지한다. 최신 정책은 자식 배정에만 적용하고 메인 세션 모델을 바꾸지 않는다.

```json
{"codex":{"modelTiers":{"high":{"family":"astra","reasoning_effort":"low"}}}}
```

## 계산과 디스패치

실행 전 노출된 spawn allowlist와 모델별 허용 effort로 capabilities를 새로 만든다. 과거 세션의 값이나 API 모델 목록·config 모델명으로 사용 가능 여부를 추측하지 않는다. 이 입력은 사용자 전역 Codex 설정을 바꾸지 않는다.

```json
{"models":{"gpt-6-astra":["low","medium","high","xhigh"],"gpt-6.1-sol":["low","medium","high","xhigh"]},"parent_model":"gpt-6.1-sol","parent_reasoning_effort":"high"}
```

`$pluginRoot`는 codex-runtime에서 확인한 설치 루트다. capabilities는 표준입력(`-`)으로 넘겨 파일을 만들지 않는다(파일 경로도 받는다). PowerShell은 공통 규약의 UTF-8 입출력 설정을 먼저 적용하고, 파일을 쓰지 않는 요청(읽기 전용 예외)에서는 `PYTHONDONTWRITEBYTECODE=1`을 둔다.

```powershell
$capabilities | python "$pluginRoot/scripts/codex-model-policy.py" --cwd '<PROJECT_ROOT>' --capabilities - --role reviewer
```

exit 0이면 JSON의 `model`·`reasoning_effort`·`tier`·`reason`을 확인하고 디스패치한다. exit 2이면 지원 제한을 보고하고 멈춘다. 모델과 effort가 모두 허용돼야 선택되고, 후보가 없으면 helper가 준 대체 사유를 사용자에게 보인다. 같은 모델의 다른 effort로 대체된 것을 비용 절감으로 설명하지 않는다. 사용자 override도 allowlist 검사를 통과해야 하며 형식이 잘못된 설정은 exit 2다.

helper는 모델만 계산하고 collaboration 도구를 부르지 않는다. 반환된 `spawn_args`에 역할 본문·tools 제약·프로젝트 지침·태스크 전문을 합친 `message`와 `task_name`을 더해 `collaboration.spawn_agent`를 직접 부른다. `fork_turns: "none"`을 유지하고 `agent_type`은 생략하거나 스키마가 허용하는 `default`를 쓴다. `architect`·`code-reviewer` 같은 하네스 고정 모델 역할로 바꾸지 않는다.

## 메인 세션과 보고

gx-tdd가 맡기는 역할은 설계 비판 design-critic, 실패 테스트 red-writer, 구현 implementer, 독립 리뷰 reviewer다. 작은 수정·계획·검증처럼 메인 세션이 직접 한 일은 현재 부모 모델로 하며 역할이 실행했다고 적지 않는다. GX 역할의 일을 세션이 직접 했다면 그 역할로 `--execution session`을 계산한다. 이때 capabilities에 부모 모델·effort가 있어야 하고, 부모가 자식 allowlist 밖이어도 그대로 표시한다. 메인 세션 모델은 사용자가 고르며 플러그인이 바꿨다고 표시하지 않는다.

요청한 모델·실제 spawn 인자와 하네스 이벤트로 확인한 실행 모델을 구분해 보고한다. 확인하지 못한 모델은 미확인으로 두고, 계획이나 자식의 자기보고를 관측값으로 쓰지 않는다. 파일을 쓰지 않는 요청에서는 이 근거를 대화로만 남기고 `.dev`나 capabilities 파일을 만들지 않는다. 이 helper는 하네스의 모델 선택을 강제하거나 비용을 계측하지 않는다.
