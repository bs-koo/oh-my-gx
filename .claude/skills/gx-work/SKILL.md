---
name: gx-work
description: 기능 구현·버그 수정·PR까지 개발·진행 중 작업 이어서·'W01 시작'·계획만·설계 인터뷰·구조 파악 요청의 기본 진입점이다. 요청의 의도를 보고 조사·문서 정리(gx-context)·개발(gx-tdd)·커밋/PR 중 필요한 것만 연결한다. TDD를 명시한 요청은 gx-tdd가 직접 받는다.
allowed-tools: [Read, Write, Edit, Glob, Grep, Bash, Task, AskUserQuestion, Skill]
---

# GX Work

사용자가 원하는 것이 무엇인지 보고 알맞은 일로 연결한다. 개발은 gx-tdd가 한다. 여기서는 개발을 시작해도 되는지 다시 확인하지 않는다. 한국어로 응답한다.

gx-work로 시작한 작업의 진행 방식은 사용자가 정한 것으로 본다. 계획·TDD·디버깅·리뷰 대응·마무리는 gx-tdd·gx-verify·gx-commit·gx-pull-request로 하고, 다른 플러그인의 같은 용도 스킬은 사용자가 이름으로 지정할 때만 쓴다.

Codex 등 다른 하네스에서는 먼저 [공통 실행 규약](references/codex-runtime.md)을 읽고, 대상 스킬의 설치된 `SKILL.md`를 읽어 그대로 수행한다.

## 의도별 처리

| 사용자가 원하는 것 | 처리 |
|---|---|
| 기능 구현, 버그 수정, "PR까지" | 아래 "진행 중 작업 확인" 뒤 `Skill("oh-my-gx:gx-tdd", args="<사용자 요청 원문>")` |
| `W03 시작`처럼 작업 ID 지정 | `.dev/plan.md`에 그 행이 있을 때만 작업으로 본다. 위와 같이 gx-tdd로 넘긴다 |
| 이어서, 아까 하던 작업 | `--intent resume`으로 아래 진행 중 작업 확인 |
| 지금 할 수 있는 작업 | `.dev/plan.md`에서 선행이 끝난 대기 작업과 [팀 착수 상태](references/team-work.md)의 확인 범위를 알려 준다. 읽기 전용 |
| 구조 파악, 원인 조사, 상태 조회 | 관련 코드와 `context/`를 읽고 근거와 불확실한 점을 답한다. 읽을 범위가 넓으면 `oh-my-gx:researcher`에 맡겨 결론과 근거 위치만 받는다. 읽기 전용 |
| 계획만, 설계만, “grill me”, “설계를 질문으로 좁혀줘” | [계획과 설계 비판](../gx-tdd/references/planning.md)과 [설계 문답](../gx-tdd/references/design-dialogue.md)으로 미정을 좁혀 대화로 마친다. 문서 반영도 요청했다면 아래 gx-context 경로로, 개발까지 요청했다면 진행 중 작업 확인을 거쳐 gx-tdd로 연결한다 |
| 리뷰만 | 변경분을 읽고 근거가 있는 문제만 보고한다. 읽기 전용 |
| 용어·요구사항·문서 정리, 작업 나누기 | `Skill("oh-my-gx:gx-context")` |
| 요구사항·문서에 반영하고 개발까지 | gx-context로 문서를 반영한 뒤, 다시 묻지 않고 첫 행처럼 gx-tdd로 넘긴다 |
| 엣지케이스 조사 | `Skill("oh-my-gx:gx-edge-cases")` |
| 정책 근거, 정책을 바꾸면 생길 영향 | `Skill("oh-my-gx:gx-lens", args="<사용자 요청 원문>")` |
| 자료 조사·비교, 기술 부채 진단 | 각각 `Skill("oh-my-gx:gx-research", args="<사용자 요청 원문>")`, `Skill("oh-my-gx:gx-tech-debt", args="<사용자 요청 원문>")` |
| 구조·흐름 그림, 이미 만든 변경의 영향 그림 | `Skill("oh-my-gx:gx-visualize", args="<사용자 요청 원문>")`. 이미 만든 변경의 영향은 `impact` 뷰다 |
| 완료 검증 | `Skill("oh-my-gx:gx-verify")` |
| 커밋, PR | 요청한 동작만 해당 스킬로 넘긴다. PR만이면 `Skill("oh-my-gx:gx-pull-request")`, 둘 다이면 `Skill("oh-my-gx:gx-commit")` 성공 후 PR로 넘긴다 |

- 단어 하나로 판단하지 않는다. 요청 전체와 대화에서 이미 정한 것(범위, 제외할 것, 어디까지 할지)을 그대로 넘긴다. 이미 답한 것은 다시 묻지 않는다.
- 업무 정책이나 공유 계약에 영향이 있으면 [공유 결정 이력](references/decision-history.md)의 관련 원문·적용 범위를 계획에 넣는다. gx-context에서 받은 도메인·FR·결정 위치를 개발에 함께 넘기고, gx-tdd에서는 같은 원문·범위를 재조회하지 않는다.
- W를 말하지 않아도 인계받은 FR·작업 링크가 기존 계획표의 한 행을 명확히 가리키면 그 W를 이어 쓴다. 이름만 비슷한 행을 자동으로 착수하거나 새 W를 만들지 않는다.
- 읽기 전용 요청에서는 파일, 브랜치, stash, 빌드, 테스트를 건드리지 않는다.
- 요청하지 않은 일로 넓히지 않는다. 조사·분석·그림·리뷰만 요청했으면 결과를 보고하고, 개발로 넘어갈지는 사용자가 정한다. 수정까지 요청했으면 첫 행으로 간다.
- `--ralph`, "랄프로" 같은 무인 반복 실행 요청은 지원하지 않는다고 알리고 멈춘다. 일반 개발로 바꿔 진행하지 않는다.

## 진행 중 작업 확인

개발이나 이어서 요청이면 먼저 확인한다. 이 명령은 읽기만 한다.

```
python <플러그인 루트>/scripts/gx-work.py route --project-root <프로젝트 루트> --intent <implement|resume> --goal "<요청 원문>"
```

플러그인 루트는 이 SKILL.md 기준 `../../..`이다. Windows는 `python`, 그 밖에는 `python3`를 쓴다. Git 소유권 오류가 나면 확인된 현재 저장소의 절대경로만 `--git-safe-directory <경로>`에 넣어 재시도한다. SVN 새 작업은 `--slug <새 이름>`을 붙인다. 사용자가 종료점을 말했으면 `--stop-at <verify|commit|pr>`을 붙인다. 결과의 `action`에 따라 처리한다.

| `action` | 처리 |
|---|---|
| `implement` | 새 작업으로 gx-tdd에 넘긴다 |
| `resume` | gx-tdd에 `--resume`으로 넘긴다 |
| `no-active-run` | 이어갈 작업이 없다고 알린다 |
| `scope-review-required` | 같은 기능의 후속 요청이면 이 브랜치에서 묻지 않고 이어간다. 요청이 정한 값·동작·종료점은 사용자 결정으로 계획에 넣고, 어긋나는 요구사항 문서도 같은 계획에서 고친다. 말하지 않은 종료점은 기존 값을 쓴다. 다른 기능이면 합치지 않고 `reason`대로 새 브랜치(미커밋 변경이 있으면 새 워크트리)에서 시작하게 알린다 |
| `resume-elsewhere` | 다른 브랜치·워크트리에 진행 중 작업이 있다. 후보의 위치·목표·단계를 보여 주고 그 위치에서 이어가게 안내한다. "이어서" 요청으로 새 작업을 시작하지 않는다 |
| `setup-required` | 설정 파일이 손상됐다. `reason`을 보여 주고 멈춘다 |
| `awaiting-decision` | 답하지 않은 질문이 남아 있다. 그 질문을 먼저 보여 준다. 버리고 새 작업을 하겠다고 답하면 [질문 helper](references/codex-questions.md)의 `discard`로 보관한다 |
| `resume-selection-required` | 후보가 여럿이다. 목록을 보여 주고 고르게 한다 |
| `scope-closed`, `loop-active`, `migration-required`, `unsupported-request`, `detached-head` | 이유를 보여 주고 멈춘다. 종료된 범위·잠금·기록을 건드리지 않는다 |

exit 2의 `{"error": ...}`는 내용을 보여 주고 멈춘다. `notices`는 한 줄씩 알린다. `stop-at-change-required`이면 사용자가 말한 종료점으로 바꿔 넘긴다. 계획 승인 여부는 gx-tdd가 실제 범위로 판단한다.

## 작업 취소

"이 작업 그만둘래"라고 하면 취소할지 한 번 확인하고, 실제로 취소한다고 답했을 때만 실행한다.

```
python <플러그인 루트>/scripts/gx-work.py cancel --project-root <프로젝트 루트> --reason "<사용자 답>"
```

state.md가 `cancelled`가 되고 기록은 지워지지 않는다. 취소는 작업을 그만두는 선택이다. 검증을 피하는 방법으로 권하지 않는다.
