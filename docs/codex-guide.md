---
layout: default
title: Codex 사용 가이드
permalink: /codex/
---

# Codex에서 oh-my-gx 사용하기

oh-my-gx는 프로젝트 지식 관리, 요구사항 정의, 설계·구현·리뷰·검증과 PR 생성을 지원하는 개발 워크플로입니다. Claude Code와 Codex에서 도메인 문서와 작업 계획을 정리하고, 테스트 주도 개발(TDD), 코드 리뷰, 최종 검증을 연결합니다. 설치 패키지는 `oh-my-gx`이며 커밋·PR은 요청한 범위에 따라 진행합니다.

**설치 → 프로젝트에서 Codex 실행 → 바로 gx-work로 작업 요청** 순서로 시작합니다. 별도 설정 단계는 없으며 필요한 설정은 쓰는 스킬이 그때 채웁니다. v4.0.0은 Windows Codex CLI 0.172.0에서 실측했습니다(아래 4절 끝).

## 1. 설치

Codex 로그인, Git, Python 3.10 이상이 필요합니다. Windows에서는 Git for Windows의 Git Bash도 사용합니다. 테스트·빌드 도구는 프로젝트 언어에 맞게 준비합니다.

<a id="수정본을-지금-처음-설치할-때"></a>

### 처음 설치할 때

Windows PowerShell에서 기본 배포를 설치합니다.

```powershell
codex.cmd plugin marketplace add bs-koo/oh-my-gx
codex.cmd plugin add oh-my-gx@oh-my-gx
codex.cmd plugin list --json
```

이미 설치한 경우에는 아래 갱신 절차를 참고하세요. Bash에서는 `codex.cmd` 대신 `codex`를 사용합니다. Linux의 실제 모델 세션과 macOS는 아직 실측하지 않았습니다.

작업할 프로젝트 폴더로 이동해 새 Codex 세션을 엽니다.

```powershell
cd C:\path\to\your-project
codex.cmd
```

Codex 입력창의 `/skills`에서 GX 스킬 13개를 확인하고, `/hooks`에서 GX 훅 정의와 신뢰 상태를 확인합니다. 훅이 표시되지 않거나 신뢰되지 않으면 보호 훅이 실행된다고 볼 수 없습니다.

## 2. 채팅으로 사용

다음은 **Codex 채팅창에 입력하는 요청 예시**입니다. 터미널 명령이 아닙니다.

```text
oh-my-gx:gx-work로 로그인 입력 검증 기능을 구현해줘.
```

기존 문서·컨텍스트·상태를 확인하고 필요한 조사·문서 작업만 수행합니다. 개발 요청이면 gx-tdd로 넘깁니다. 작은 수정도 테스트나 구현을 고치기 전에 기대 동작·변경 범위·검증 방법을 사용자에게 보여 주고 현재 작업의 `state.md`에 계획을 남깁니다. 한두 파일의 분명하고 위험이 낮은 수정은 별도 승인 없이 진행합니다. 그 밖의 변경은 코드를 바꾸기 전에 사용자 결과·인수 기준을 담은 최종 계획을 한 번 승인받습니다. 이미 승인한 동일 범위는 이어서 사용합니다.

gx-tdd는 목표, 제약, 완료 기준을 지키며 진행 방법을 스스로 정합니다. 바뀐 동작은 실패하는 테스트로 먼저 확인하고, 마지막에 gx-verify(관련 테스트·빌드)를 통과시킵니다. 앱 실행 확인은 요청했을 때만 합니다. 기본은 검증하고 보고하는 데까지이며, 커밋·PR은 요청했거나 설정 `workflowDefaults.stopAt`에 정했을 때만 합니다.

설정은 프로젝트의 `.claude/config.json`을 Claude Code와 함께 씁니다. 테스트·빌드 명령은 처음 검증할 때 프로젝트 `CLAUDE.md`와 빌드 파일에서 찾아 검증을 시작하기 전에 `projectTypes`에 없는 값만 저장하고, PR 대상 브랜치를 물어서 정했으면 `conventions.baseBranch`에 저장합니다. `gh` 로그인과 `.dev` 공유 여부는 쓰는 시점에 확인합니다. 설정을 한 번에 점검·변경하거나 Google Chat 알림을 연결하려면 `oh-my-gx:gx-setup 스킬로 설정을 점검해줘`처럼 요청합니다. 기존 사용자 정의 설정은 보존합니다.

작업 계획(W)의 작업이면 선행과 배정을 확인하고 검증 결과를 받은 뒤 W 및 관련 원장에 반영합니다. 공통 브랜치가 있는 팀은 요청한 종료점이 원격 공유를 허용할 때 그 작업 브랜치에만 착수 기록을 올립니다. 로컬 실행, 원격 미확인, 공유된 배정은 구별해 보고합니다. 여러 작업에 적용할 확정 정책은 관련 context 문서에 결정 근거를 연결합니다. W가 없는 작은 수정을 팀 작업표나 요구사항 원장에 새로 등록하는 것은 요청받은 경우에만 합니다. 읽기 전용과 문서 수정 금지를 지킵니다.

정책 조사만 필요하면 `oh-my-gx:gx-lens로 결제 한도 정책을 확인해줘`처럼 요청합니다. 파일·라인 근거와 확인 수준을 보여주고 조회 후 종료합니다. 변경 아이디어가 있으면 영향 분석을 추가하며, 운영 설정값을 확인하지 못한 경우에는 미확인으로 남깁니다.

계획만 필요하거나 PR까지 맡기려면 요청 범위를 명시합니다.

```text
oh-my-gx:gx-work로 알림 기능의 계획만 작성해줘.
oh-my-gx:gx-work로 이 기획서의 기능을 구현하고 PR까지 올려줘.
```

계획만 요청하면 gx-work가 계획을 대화로 제시하고 종료합니다. 파일을 만들거나 브랜치를 전환하지 않습니다. `gx-tdd`도 직접 사용할 수 있습니다.

### 구현 후 엣지케이스 조사

```text
oh-my-gx:gx-edge-cases로 --base main 기준 주문 취소 변경의 엣지케이스를 조사해줘.
oh-my-gx:gx-work로 주문 취소 구현이 끝났으니 빠진 엣지케이스를 조사해줘.
```

`3.3.0`에서 `gx-cross-review` 명령과 `--advisor` 옵션을 제거했습니다. 구현이 끝난 뒤 필요할 때 `gx-edge-cases`를 직접 호출하거나 `gx-work`에 조사를 요청하세요. `--base <ref>`로 비교 기준을 지정하거나 파일·기능으로 범위를 좁힐 수 있습니다.

`gx-edge-cases`는 변경 코드의 실제 호출 경로를 따라가며 기대 동작과 기존 테스트의 단언을 읽기 전용으로 대조합니다. 발생 조건, 코드 근거, 영향, 회귀 테스트 제안을 대화로 보고합니다. 테스트와 빌드를 실제로 실행해 검증하려면 `gx-verify`를 호출하세요.

```text
oh-my-gx:gx-verify로 테스트와 빌드를 실행해 검증해줘.
```

검증 후 Git 작업까지 맡기려면 별도로 요청합니다.

```text
oh-my-gx:gx-commit으로 이번 변경을 커밋해줘.
oh-my-gx:gx-pull-request로 main 대상 PR을 만들어줘.
```

커밋·PR은 작업 브랜치에서 진행합니다. 보호 브랜치에서 커밋을 요청하면 작업 브랜치로 변경을 가져가서 커밋한 뒤 그 이름을 알립니다. PR만 요청하면 이미 커밋된 내용으로 진행합니다. 진행 중 TDD 작업에서 근거가 부족하면 커밋은 스테이징된 코드, PR은 올릴 HEAD를 검증한 뒤 진행합니다. Claude Code의 권한 모드나 위험 수용 예외는 Codex에 적용되지 않습니다. 취소 뒤의 커밋·PR에는 검증하지 않은 취소 작업임을 표시합니다. Codex의 일반 권한 승인이나 별도 PR 머지 요청이 필요할 수 있습니다.

### 질문 대기와 모델 배정

필수 선택·승인 질문은 본문과 선택지를 대화에 표시하고 실제 답변을 기다립니다. 비동기 질문 등록이나 추천 항목 선택 상태는 답변으로 취급하지 않습니다. 자연어로 답해도 같은 계획에 대한 실제 응답이면 기존 질문에 기록하고 그 실행을 이어갑니다. 무인 실행에서 필수 답변을 받을 수 없으면 중단 사유를 남깁니다. 도구 용도 제한과 기록·재개 절차는 [질문 계약](https://github.com/bs-koo/oh-my-gx/blob/main/.claude/skills/gx-work/references/codex-questions.md)을 참고하세요.

자식 모델은 설치된 정책 helper가 현재 spawn 허용 목록과 effort를 확인해 결정합니다. GX 역할 9개는 모두 high 티어(Claude Code의 Opus)이며, 기본으로 최신 허용 Astra를 effort low로 씁니다. 세션이 직접 하는 구현은 현재 메인 모델을 따릅니다. 미지원 계열을 대체했으면 그 사유를 표시합니다.

프로젝트 `.claude/config.json`에 선택적으로 티어 설정을 추가할 수 있습니다. 설정은 실제 세션에서 지원되는 모델·effort여야 하며 사용자 전역 Codex 설정과 메인 모델을 자동으로 변경하지 않습니다.

```json
{"codex":{"modelTiers":{"high":{"family":"astra","reasoning_effort":"low"}}}}
```

설정을 비워도 위 자동 최신 정책을 사용합니다. 특정 버전을 유지하려면 `family` 대신 `model`을 지정합니다. 날짜 snapshot·preview·별칭의 최신 순서는 모델 이름만으로 추측하지 않습니다. 호출별 요청 모델·effort와 확인 가능한 실제 관측값은 구분해 기록합니다. 정책 계산이 실제 앱 UI·하네스 모델 호출까지 검증한 것은 아닙니다. [모델 정책과 역할별 배정](https://github.com/bs-koo/oh-my-gx/blob/main/.claude/skills/gx-work/references/codex-models.md)를 참고하세요.

## 3. Superpowers와 함께 사용

Superpowers와 GX는 별도 플러그인입니다. GX 사용에 Superpowers 설치가 필수는 아닙니다. gx-work는 의도·상태를 파악해 필요한 스킬을 선택하고 결과와 다음 단계를 제안합니다. 고정된 brainstorming → writing-plans 단계를 GX에 추가하지 않으며 도메인/요구사항/W 관리는 context, 개발은 gx-tdd가 맡습니다. 둘 다 설치했다면 사용할 스킬 이름을 명시하세요. GX로 시작한 작업은 계획·디버깅·리뷰 대응도 GX 흐름으로 하고, 다른 플러그인의 같은 용도 스킬은 이름으로 지정했을 때만 씁니다. 어떤 스킬로 시작할지는 스킬 본문으로 정할 수 없으므로, 개발을 GX로 하려면 프로젝트 `CLAUDE.md`·`AGENTS.md`에 "개발 요청은 oh-my-gx:gx-work로 시작한다" 한 줄을 넣으세요.

| 원하는 작업 | 채팅 예시 |
|---|---|
| Superpowers로 계획 작성 | `Superpowers writing-plans로 구현 계획을 작성해줘` |
| GX 설정 한 번에 점검(선택) | `oh-my-gx:gx-setup 스킬로 설정을 점검해줘` |
| GX로 개발 시작 | `oh-my-gx:gx-work로 이 기능을 구현해줘` |
| GX로 계획만 작성 | `oh-my-gx:gx-work로 이 기능의 계획만 작성해줘` |
| GX로 구현부터 PR까지 | `oh-my-gx:gx-work로 이 기능을 구현하고 PR까지 올려줘` |
| GX로 엣지케이스 조사 | `oh-my-gx:gx-edge-cases로 구현이 끝난 주문 취소의 빠진 예외 케이스를 조사해줘` |
| GX로 실행 검증 | `oh-my-gx:gx-verify로 테스트와 빌드를 실행해 검증해줘` |

## 4. 갱신과 문제 확인

현재 등록된 Git marketplace를 새로 가져온 뒤 플러그인을 다시 설치하고 새 세션을 엽니다.

```powershell
codex.cmd plugin marketplace list --json
codex.cmd plugin marketplace upgrade oh-my-gx
codex.cmd plugin add oh-my-gx@oh-my-gx
codex.cmd plugin list --json
```

갱신은 **등록된 ref**를 따릅니다. 수정 브랜치를 등록했다면 갱신만으로 main으로 전환되지 않습니다. 버전 숫자만 보지 말고 marketplace와 설치 상태도 확인하세요.

| 증상 | 확인할 것 |
|---|---|
| GX 스킬이 안 보임 | 설치 목록·활성 상태를 확인하고 새 Codex 세션에서 `/skills` 확인 |
| 보호 훅이 안 보임 | `/hooks`에서 GX 정의·신뢰 확인 |
| 엣지케이스 조사 범위가 비어 있음 | 커밋된 변경의 `--base <ref>` 또는 확인할 파일·기능 지정 |

v4.0.0은 2026-12-07 Windows Codex CLI 0.172.0에서 격리한 Codex 홈에 로컬 marketplace로 설치해 네 시나리오(작업 브랜치에서 수정하고 기존 미커밋 변경 보존, 계획만, `.env`를 뺀 커밋, 검증 전 커밋 차단)를 시나리오마다 1회 실행했고 모두 통과했습니다. 판정은 모델의 말이 아니라 파일과 Git 상태로 했습니다. 훅 실행(신뢰 등록 없음), 질문 UI와 응답 기록, 역할 위임, PR 생성, Linux, `workspace-write` 샌드박스는 확인하지 못했습니다. 역할 도구 목록은 권한을 강제하는 경계가 아닙니다. 시나리오와 증거 기준은 [Codex 실측 기록](https://github.com/bs-koo/oh-my-gx/blob/main/tests/codex-smoke.md)을, 이전 버전(스킬 17개)의 실측은 [PR #89](https://github.com/bs-koo/oh-my-gx/pull/89)와 [실측 보고서](https://github.com/bs-koo/oh-my-gx/blob/main/docs/reports/2026-09-14-codex-validation.md)를 참고하세요.
