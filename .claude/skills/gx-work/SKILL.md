---
name: gx-work
description: 기능 구현·버그 수정·PR까지 개발·진행 중 작업 이어서·'W01 시작'·계획만·구조 파악 요청의 기본 진입점이다. 요청의 의도를 보고 조사·문서 정리(gx-context)·개발(gx-tdd)·커밋/PR 중 필요한 것만 연결한다. TDD를 명시한 요청은 gx-tdd가 직접 받는다.
allowed-tools: [Read, Write, Edit, Glob, Grep, Bash, AskUserQuestion, Skill]
---

# GX Work

사용자가 원하는 것이 무엇인지 보고 알맞은 일로 연결한다. 개발은 gx-tdd가 한다. 여기서는 모드, 모델, 실행 방법을 묻지 않고 개발을 시작해도 되는지 다시 확인하지도 않는다. 한국어로 응답한다.

Codex 등 다른 하네스에서는 먼저 [공통 실행 규약](references/codex-runtime.md)을 읽고, 대상 스킬의 설치된 `SKILL.md`를 읽어 그대로 수행한다.

## 의도별 처리

| 사용자가 원하는 것 | 처리 |
|---|---|
| 기능 구현, 버그 수정, "PR까지" | 아래 "진행 중 작업 확인" 뒤 `Skill("oh-my-gx:gx-tdd", args="<사용자 요청 원문>")` |
| `W03 시작`처럼 작업 ID 지정 | `.dev/plan.md`에 그 행이 있을 때만 작업으로 본다. 위와 같이 gx-tdd로 넘긴다 |
| 이어서, 아까 하던 작업 | "진행 중 작업 확인" 결과가 `resume`이면 gx-tdd에 `--resume`을 붙여 넘긴다 |
| 지금 할 수 있는 작업 | `.dev/plan.md`를 읽어 선행이 끝난 대기 작업을 알려 준다. 읽기 전용 |
| 구조 파악, 원인 조사, 상태 조회 | 관련 코드와 `context/`를 읽고 근거와 불확실한 점을 답한다. 읽기 전용 |
| 계획만, 설계만 | 대화로 계획을 제시하고 끝낸다. 파일을 만들지 않는다 |
| 리뷰만 | 변경분을 읽고 근거가 있는 문제만 보고한다. 읽기 전용 |
| 용어·요구사항·문서 정리, 작업 나누기 | `Skill("oh-my-gx:gx-context")` |
| 요구사항·문서에 반영하고 개발까지 | gx-context로 문서를 반영한 뒤, 다시 묻지 않고 첫 행처럼 gx-tdd로 넘긴다 |
| 엣지케이스 조사 | `Skill("oh-my-gx:gx-edge-cases")` |
| 완료 검증 | `Skill("oh-my-gx:gx-verify")` |
| 커밋, PR | `Skill("oh-my-gx:gx-commit")`, 성공한 뒤 요청에 따라 `Skill("oh-my-gx:gx-pull-request")` |

- 단어 하나로 판단하지 않는다. 요청 전체와 대화에서 이미 정한 것(범위, 제외할 것, 어디까지 할지)을 그대로 넘긴다. 이미 답한 것은 다시 묻지 않는다.
- 읽기 전용 요청에서는 파일, 브랜치, stash, 빌드, 테스트를 건드리지 않는다.
- 요청하지 않은 일로 넓히지 않는다. 조사 결과를 보고한 뒤 개발로 넘어갈지는 사용자가 정한다.
- `--ralph`, "랄프로" 같은 무인 반복 실행 요청은 지원하지 않는다고 알리고 멈춘다. 일반 개발로 바꿔 진행하지 않는다.

## 진행 중 작업 확인

개발이나 이어서 요청이면 먼저 확인한다. 이 명령은 읽기만 한다.

```
python <플러그인 루트>/scripts/gx-work.py route --project-root <프로젝트 루트> --intent <implement|resume> --goal "<요청 원문>"
```

플러그인 루트는 이 SKILL.md가 있는 폴더 기준 `../../..`이다. Windows는 `python`, 그 밖에는 `python3`를 쓴다. SVN에서 새 작업을 시작할 때는 `--slug <새 이름>`을 붙인다. 결과의 `action`에 따라 처리한다.

| `action` | 처리 |
|---|---|
| `implement` | 새 작업으로 gx-tdd에 넘긴다 |
| `resume` | gx-tdd에 `--resume`으로 넘긴다 |
| `no-active-run` | 이어갈 작업이 없다고 알린다 |
| `scope-review-required` | 진행 중 작업과 목표 문장이 다르다는 뜻이다. 같은 작업의 후속 수정이 분명하면 묻지 않고 이어간다. 별개 작업이면 새 브랜치에서 시작한다고 알리고 넘긴다. 어느 쪽인지 알 수 없을 때만 묻는다 |
| `resume-elsewhere` | 다른 브랜치나 워크트리에 진행 중 작업이 있다. 사용자가 그 작업을 말한 것이면 그 위치를 안내하고, 아니면 새 작업으로 진행한다 |
| `setup-required` | 설정 파일이 없다는 뜻이다. 프로젝트 `CLAUDE.md`나 빌드 파일에서 테스트 명령을 찾을 수 있으면 그대로 진행하고, `/oh-my-gx:gx-setup`을 권한다고 한 줄만 알린다 |
| `awaiting-decision` | 답하지 않은 질문이 남아 있다. 그 질문을 먼저 보여 준다 |
| `resume-selection-required` | 후보가 여럿이다. 목록을 보여 주고 고르게 한다 |
| `loop-active`, `migration-required`, `unsupported-request`, `detached-head` | 이유를 보여 주고 멈춘다. 잠금이나 기록을 건드리지 않는다 |

exit 2의 `{"error": ...}`는 내용을 그대로 보여 주고 멈춘다. `notices`는 한 줄씩 알린다.

## 작업 취소

"이 작업 그만둘래"라고 하면 취소할지 한 번 확인하고, 실제로 취소한다고 답했을 때만 실행한다.

```
python <플러그인 루트>/scripts/gx-work.py cancel --project-root <프로젝트 루트> --reason "<사용자 답>"
```

state.md가 `cancelled`가 되고 기록은 지워지지 않는다. 취소는 작업을 그만두는 선택이다. 검증을 피하는 방법으로 권하지 않는다.

## 안내

자연어 요청으로 이 스킬이 불리지 않는 환경에서는 `/oh-my-gx:gx-work <목표>`로 부르라고 안내한다.
