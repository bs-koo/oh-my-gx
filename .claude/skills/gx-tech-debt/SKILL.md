---
name: gx-tech-debt
description: 기술 부채 분석·개선 우선순위 요청에 사용한다. 코드·아키텍처·의존성·테스트를 읽기 전용으로 진단하고 심각도·수정 비용에 따른 개선 로드맵을 제시한다. 특정 변경의 놓친 예외·회귀 테스트는 gx-edge-cases를 쓴다.
argument-hint: "[도메인|경로] [--type code|arch|deps|test|all]"
allowed-tools:
  # 파일시스템 (읽기 전용)
  - Bash(ls *)
  - Bash(test *)
  - Bash(pwd *)
  - Bash(basename *)
  - Bash(dirname *)
  - Bash(wc *)
  - Bash(date *)
  # VCS 루트 확인 (읽기 전용)
  - Bash(git rev-parse *)
  - Bash(svn info *)
  # 의존성 조회: 본문의 명령만 그대로 허용한다(fix·설치 명령은 사전 승인하지 않는다)
  - Bash(./gradlew dependencies)
  - Bash(npm outdated --json)
  - Bash(npm audit --json)
  - Bash(pip list --outdated --format=json)
  - Bash(python -m pip list --outdated --format=json)
  - Bash(python3 -m pip list --outdated --format=json)
  - Bash(pip-audit --format=json)
  - Bash(cargo tree --depth 1)
  - Bash(cargo audit --json)
  # 결과 분류 helper
  - Bash(python *gx-dependency-result.py*)
  - Bash(python3 *gx-dependency-result.py*)
  # 읽기 도구
  - Read
  - Glob
  - Grep
  # 오케스트레이션
  - Task
---

# 기술 부채 진단

코드베이스의 기술 부채를 유형별로 분석하고, 심각도와 수정 비용을 기반으로 우선순위 로드맵을 제공한다.

항상 한국어로 응답한다.

**하네스 적응**: 이 문서는 Claude Code 도구명으로 서술한다. 다른 하네스에서 실행 중이면 아래 대응으로 옮겨 수행한다.

Codex에서는 먼저 `Read("../gx-work/references/codex-runtime.md")`로 공통 실행 규약을 읽고, 이 스킬의 절차·게이트를 유지한다. 상대경로는 이 SKILL.md 위치 기준이다.
Codex on Windows: read this SKILL.md and referenced files as UTF-8; use `Get-Content -Encoding UTF8`.

- 질문: 두 하네스 모두 질문 도구(Claude `AskUserQuestion`, Codex `request_user_input` 계열)를 쓰지 않고 대화로 묻고 실제 답을 기다린다. Claude Code의 결정 기록 훅이 질문 도구의 답을 `.dev/{브랜치}/decisions.md`에 남기기 때문이다. 이 스킬은 읽기 전용이므로 질문 기록 helper·pending 파일을 만들지 않고 질문과 답을 대화 안에서만 유지한다. **답을 받기 전에 다음 단계로 넘어가지 않는다.**
- `Task(subagent_type="Explore")` → `spawn_agent`의 읽기 전용 탐색 에이전트. 대응 타입이 없으면 디스패치를 접고 오케스트레이터가 `Grep`·`Read`로 직접 탐색한다 — 탐색 범위와 보고 항목은 그대로 유지한다.

도구 이름이 다르다는 이유로 게이트를 건너뛰지 않는다. 확인·검증 단계는 하네스와 무관하게 유지한다.

## 역할 경계

코드 복잡도·중복·dead code, 아키텍처 위반·순환 의존, 오래된·취약한 의존성, 테스트 공백을 찾고 심각도×수정 비용으로 개선 순서를 정한다. 코드를 고치지 않는다. 비즈니스 정책 분석은 gx-lens, 특정 변경의 엣지케이스 조사는 gx-edge-cases가 맡고, 성능 벤치마크는 실행하지 않는다.

정적 분석과 실제 의존성 조회를 구별한다. manifest·lock 파일 읽기는 정적 분석이고, 아래 Gradle/npm/pip/Cargo 명령은 네트워크·캐시를 쓰거나 프로젝트 스크립트를 실행할 수 있어 완전한 무변경 조회로 표시하지 않는다. 사용자가 실행·네트워크를 금지했으면 해당 명령을 실행하지 않고 정적으로 확인한 버전과 `실제 조회 미실행`을 보고한다. 설치·`fix` 명령이나 제품 코드·설정 변경은 하지 않는다. Python은 설치된 순수 [결과 분류 helper](../../../scripts/gx-dependency-result.py)에만 쓴다. 이 helper는 외부 명령을 실행하거나 파일을 쓰지 않는다.

## 인자

- `ARGS[0]` (optional): 분석 대상. 도메인명, 디렉토리 경로, 또는 자연어 요청. 미지정 시 프로젝트 전체.
- `--type code|arch|deps|test|all` (optional): 분석 유형. 기본값 `all`.

### 의도 파싱

| 변수 | 결정 방법 |
|------|----------|
| `TARGET` | ARGS[0]에서 도메인명/경로 추출. 없으면 프로젝트 전체 |
| `ANALYSIS_TYPE` | `--type` 값. 기본값 `all` |

## Step 0: 프로젝트 스캔

### 0-1: 프로젝트 루트 및 타입 감지

1. VCS에 따라 프로젝트 루트를 확인한다.
   - git: `git rev-parse --show-toplevel`
   - svn: `svn info`의 Working Copy Root Path, 또는 `pwd`
2. `.claude/config.json`의 `projectTypes.detect` 설정을 기준으로 프로젝트 타입을 우선 감지한다 (gx-commit/gx-work 스킬과 동일한 방식).
3. config에서 타입을 판단할 수 없는 경우에만 빌드/설정 파일을 추가 단서로 사용한다:
   - `build.gradle.kts` / `build.gradle` → java/kotlin
   - `package.json` → node
   - `requirements.txt` / `pyproject.toml` → python
   - 감지 불가 → 범용 모드 (코드/아키텍처 분석만)

### 0-2: 프로젝트 규모 파악

1. 소스 디렉토리에서 코드 파일 수를 카운트한다.
2. 파일 100개 이하 → 소규모, 100~500 → 중규모, 500+ → 대규모.
3. 대규모 프로젝트에서 TARGET이 미지정이면 "프로젝트가 큽니다 (N개 파일). 특정 도메인이나 디렉토리로 범위를 좁힐까요?"라고 대화로 묻고 답을 기다린다.

### 0-3: context / references 연동

`context/` 디렉토리가 존재하고, TARGET이 도메인명이면:
- `context/{도메인}/architecture.md`를 Read하여 의도된 아키텍처를 파악한다.
- 이후 아키텍처 부채 분석에서 "의도된 구조 vs 실제 구조" 비교에 사용한다.

`references/` 디렉토리가 존재하면:
- 디렉토리 하위 문서 목록을 Glob으로 수집한다.
- 시큐어코딩·API 표준·eGovFrame 규칙 등 프로젝트가 준수해야 하는 외부 규격 문서가 있는 경우, 아키텍처/코드 부채 분석에서 해당 규격 준수 여부를 보조 판단 근거로 활용한다.

## 공유 상수

- `SOURCE_EXTENSIONS`: `"*.{kt,java,ts,tsx,js,jsx,py,go,rs,swift,scala,groovy}"`
- `EXCLUDE_PATHS`: `build/, out/, dist/, target/, .gradle/, node_modules/, .dev/, .claude/, .github/, .git/, .svn/, venv/, .venv/, __pycache__/, worktrees/`

Agent 프롬프트에 위 상수를 포함하여 빌드 산출물과 의존성 디렉토리를 탐색 대상에서 제외한다.

## Step 1: 유형별 부채 분석

ANALYSIS_TYPE에 따라 해당 유형만 실행하거나, `all`이면 전체 실행한다.
**각 유형은 독립적이므로 Agent를 병렬로 실행한다.**

### 에러 처리
- Agent가 실패하면 해당 유형을 "분석 불가"로 표시하고 나머지 유형의 결과로 보고서를 생성한다.
- 전체 Agent가 실패하면 사용자에게 알리고 분석 범위를 좁혀 재시도를 안내한다.

### 1-1: 코드 부채 (`code`)

`Task(subagent_type="Explore")` — 다음을 탐색한다:

**중복 코드:**
- 유사한 로직이 여러 파일에 반복되는 패턴을 Grep으로 탐색한다.
- 같은 이름의 메서드가 다른 클래스에 존재하는지 확인한다.

**복잡도:**
- 파일 크기가 500줄을 초과하는 파일을 식별한다 (공공 SI 레거시 코드베이스 기준).
- 한 클래스/모듈에 public 메서드가 20개 이상인 경우를 식별한다 (God 클래스 후보).
- 깊은 중첩 (3단계 이상 if/for) 패턴을 Grep으로 탐색한다.

**Dead Code:**
- 사용되지 않는 import를 Grep으로 탐색한다.
- 한 번도 참조되지 않는 public 클래스/함수를 식별한다.
- `@Deprecated`, `TODO`, `FIXME`, `HACK` 주석을 카운트한다.

**네이밍:**
- 1-2글자 변수명이 반복적으로 사용되는 패턴을 탐색한다.
- 네이밍 컨벤션 불일치 (camelCase와 snake_case 혼용 등)를 식별한다.

각 발견 항목에 다음을 기록한다:
```
- 파일: {경로}
- 유형: {중복|복잡도|dead code|네이밍}
- 설명: {구체적 내용}
- 심각도: CRITICAL|HIGH|MEDIUM|LOW
```

### 1-2: 아키텍처 부채 (`arch`)

`Task(subagent_type="Explore")` — 다음을 탐색한다:

**순환 의존성:**
- import/require 문을 분석하여 A→B→A 패턴을 탐지한다.
- 패키지/모듈 간 양방향 참조를 식별한다.

**레이어 위반:**
- 프로젝트 구조에서 레이어를 추론한다 (domain/, service/, controller/, infrastructure/ 등).
- 하위 레이어가 상위 레이어를 참조하는 경우를 식별한다 (예: domain이 controller를 import).
- context의 `architecture.md`가 있으면 의도된 의존 방향과 비교한다.

**책임 분리:**
- 하나의 클래스/모듈이 여러 레이어의 역할을 수행하는 경우를 식별한다.
- Repository에 비즈니스 로직이 포함된 경우, Controller에 도메인 로직이 포함된 경우 등.

**설정/상수 산재:**
- 매직 넘버/하드코딩된 문자열이 코드 곳곳에 흩어진 경우를 탐지한다.

**외부 규격 위반 (references 연동):**
- `references/` 문서에 명시된 금지 패턴이나 필수 규칙이 있으면, 해당 규칙을 위반하는 코드를 식별한다.

### 1-3: 의존성 부채 (`deps`)

config `projectTypes`에서 감지된 타입 기준으로 의존성 상태를 확인한다 (**SSOT는 config**). 아래에 분석 절차가 정의된 생태계만 실행한다.

사용자 정의 타입 키는 해당 프로젝트의 manifest와 `roots`로 생태계·작업 위치를 확인한다. pnpm/yarn/bun 프로젝트를 npm으로, Maven 프로젝트를 Gradle로 대신 실행하지 않는다. Python도 프로젝트 인터프리터·환경을 확인할 수 없으면 전역 pip 결과를 프로젝트 결과로 사용하지 않는다. 지원하지 않는 조합은 `unsupported`로 보고한다. 모든 실제 조회 출력은 아래 [결과 계약](references/dependency-results.md)에 따라 분류한다.

**java/kotlin:**
1. `build.gradle.kts` 또는 `build.gradle`을 Read하여 의존성 목록을 파악한다.
2. `./gradlew dependencies` 실행이 가능하면 (`timeout: 180000`, 그래프 구성에 1분 넘게 걸리기도 한다) 의존성 트리를 확인한다. 트리는 helper가 분류하지 않는 참고 조회라 발견 수와 health `statuses`에 넣지 않는다. 지원하는 취약점 감사가 없으므로 `deps:audit`는 `unsupported`로 둔다.
3. 주요 프레임워크 버전 (Spring Boot, JDK, eGovFrame 등)의 EOL 여부를 확인한다.

**node:**
1. `package.json`을 Read하여 의존성 목록을 파악한다.
2. npm 프로젝트이면 `npm outdated --json` (`timeout: 30000`)으로 업데이트 가능한 패키지를 확인한다. non-zero가 발견을 뜻할 수 있으므로 stdout를 보존하되 성공 스키마·종료코드를 함께 분류한다. `{}`와 오류 JSON 객체를 구별한다.
3. `npm audit --json` (`timeout: 30000`)으로 알려진 취약점을 확인한다. 취약점 발견에 따른 non-zero는 성공 스키마가 확인된 경우에만 분석 결과로 인정한다. `error` 객체·빈 출력·파싱 실패를 취약점 0건으로 바꾸지 않는다.

**python:**
1. `requirements.txt` 또는 `pyproject.toml`을 Read한다.
2. 버전 고정 여부 (pinned vs unpinned)를 확인한다.
3. 확인한 프로젝트 환경에서 `pip list --outdated --format=json` (`timeout: 30000`)으로 업데이트 가능한 패키지를 확인한다. stdout의 정상 배열과 실행 실패를 구별한다.
4. 같은 환경에서 `pip-audit --format=json` (`timeout: 30000`)이 실행 가능하면 알려진 취약점을 확인한다. 성공 스키마·건너뛴 의존성·오류·종료코드를 함께 분류한다.

**rust:**
1. `Cargo.toml`을 Read하여 의존성 목록을 파악한다.
2. `cargo tree --depth 1` (`timeout: 60000`)로 직접 의존성을 확인한다. Gradle 트리처럼 참고 조회라 `statuses`에 넣지 않는다.
3. `cargo audit --json` (`timeout: 60000`)이 실행 가능하면 알려진 취약점을 확인한다. 미설치면 분석 불가로 보고한다. 취약점 발견에 따른 non-zero는 정상 JSON 스키마와 개수 일치가 확인된 경우에만 결과로 인정한다.

**그 외 (분석 절차 미정의 타입·감지 불가):**
- 건너뛰지 않고 보고서에 명시 기재한다: "의존성 분석 미지원 — 수동 확인 필요 (vendored 라이브러리, git 서브모듈, 시스템 패키지 여부를 직접 점검하세요)". C/Make처럼 패키지 매니저가 없는 생태계가 여기 해당한다. 조용한 생략 금지.

### 1-4: 테스트 부채 (`test`)

`Task(subagent_type="Explore")` — 다음을 탐색한다:

**커버리지 구조:**
1. 소스 디렉토리와 테스트 디렉토리의 파일을 매칭한다.
2. 테스트가 없는 소스 파일 목록을 도출한다.
3. 핵심 로직 (도메인/서비스 계층)에 테스트가 없는 경우를 CRITICAL로 분류한다.

**테스트 품질:**
1. 테스트 파일을 샘플링(최대 5개)하여 Read한다.
2. assertion이 없는 테스트 메서드를 식별한다.
3. 테스트 이름에서 검증 대상이 불명확한 경우를 식별한다.

**테스트 구조:**
1. 단위/통합/E2E 테스트의 비율을 파악한다.
2. 테스트 헬퍼/픽스처의 존재 여부를 확인한다.

## Step 2: 우선순위 산정

Step 1의 결과를 종합하여 우선순위를 매긴다.

### 산정 기준

| 요소 | 가중치 | 설명 |
|------|--------|------|
| 심각도 | 40% | CRITICAL(4) > HIGH(3) > MEDIUM(2) > LOW(1) |
| 수정 용이성 | 30% | 소(3점, Quick Win) > 중(2점) > 대(1점) |
| 영향 범위 | 30% | 광범위(3점) > 제한적(2점) > 국소적(1점) |

- 점수 = 심각도×0.4 + 수정 용이성×0.3 + 영향범위×0.3
- 점수 높은 순으로 정렬한다.

### 전체 점수 (Health Score)

발견된 부채 건수와 심각도를 기반으로 100점 만점의 건강 점수를 산출한다:
- CRITICAL 1건당 -15점, HIGH 1건당 -5점, MEDIUM 1건당 -2점, LOW 1건당 -1점
- 최저 0점. 100점에서 감산한다.
- 등급: A(90+), B(75+), C(60+), D(40+), F(40 미만)

이는 **분석한 범위의 휴리스틱 점수**이며 프로젝트 전체의 안전성·품질 보증이 아니다. 요청한 모든 유형·의존성 조회의 상태를 먼저 채우고 [결과 계약](references/dependency-results.md)의 `health` 계산을 사용한다. `partial`·`error`·`timeout`·`unsupported`·미실행이 하나라도 있으면 전체 점수와 등급은 `산정 보류`로 표시하고 미분석 경계를 나열한다. 이때 `complete`인 유형만 `statuses`에 넣어 `health`를 다시 부르면 `부분 점수(code·arch·test)`처럼 대상 유형을 밝혀 함께 보일 수 있다. 부분 점수를 전체 점수로 쓰지 않는다. 미분석을 0건으로 입력해 100점을 만들지 않는다. 확인된 발견과 우선순위는 그대로 보고한다.

## Step 3: 보고서 출력

```
## 기술 부채 보고서: {프로젝트/도메인}

### 요약
- 건강 점수: {등급} ({점수}/100) 또는 `산정 보류`(부분 점수와 대상 유형)
- 분석 범위: {전체|도메인명|경로}
- CRITICAL: N건 | HIGH: N건 | MEDIUM: N건 | LOW: N건

### 우선순위 로드맵

| # | 유형 | 위치 | 심각도 | 수정 비용 | 설명 |
|---|------|------|--------|----------|------|
| 1 | 아키텍처 | service/ | CRITICAL | 중 | 순환 의존성 A↔B |
| 2 | 의존성 | build.gradle | HIGH | 소 | Spring Boot 2.x EOL |
| 3 | 코드 | UserService.kt | HIGH | 중 | 350줄, public 메서드 22개 |
| ... | | | | | |

### 유형별 상세

#### 코드 부채 (N건)
{발견 항목 상세}

#### 아키텍처 부채 (N건)
{발견 항목 상세}

#### 의존성 부채 (N건)
{발견 항목 상세}

#### 테스트 부채 (N건)
{발견 항목 상세}

Agent 실패로 분석이 불가한 유형은 다음 형식으로 표시한다:
#### {유형} 부채
> 분석 불가: {실패 사유}
```

상세 섹션에서는 각 항목에 대해:
- **위치**: 파일 경로 (라인 범위)
- **현상**: 구체적으로 무엇이 문제인지
- **권고**: 어떻게 개선할 수 있는지 (코드 수정은 제안하되 직접 수정하지 않음)

보고서를 출력하고 질문 없이 종료한다. 사용자가 이어서 항목을 지정하면 그 항목의 코드를 Read해 구체적인 개선 방안을 제시한다.
