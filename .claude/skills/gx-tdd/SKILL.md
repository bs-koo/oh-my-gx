---
name: gx-tdd
version: 2.0.0
description: TDD를 명시한 개발, gx-work에서 넘어온 개발 요청, 진행 중 작업 재개에 사용한다. 목표·제약·완료 기준을 지키며 실패하는 테스트를 먼저 쓰고, 완료 전에 실제 실행으로 검증한다. 일반 개발·버그 수정 요청은 gx-work가 먼저 받는다.
argument-hint: "<자연어 요청>"
allowed-tools: ["Bash(python *)", "Bash(python3 *)", "Bash(git *)", "Bash(svn *)", "Bash(test *)", "Bash(mkdir *)", "Bash(cp *)", "Bash(mv *)", "Bash(ls *)", "Bash(find *)", "Bash(pwd *)", "Bash(basename *)", "Bash(dirname *)", "Bash(which *)", "Bash(grep *)", "Bash(wc *)", "Bash(echo *)", "Bash(mktemp *)", "Bash(sort *)", "Bash(rm -f *)", "Bash(./gradlew *)", "Bash(npm *)", "Bash(bun *)", "Bash(npx *)", "Bash(pnpm *)", "Bash(yarn *)", "Bash(pytest *)", "Bash(go *)", "Bash(make *)", "Bash(cmake *)", "Bash(ctest *)", "Bash(ceedling *)", "Bash(cargo *)", "Bash(mvn *)", "Bash(dotnet *)", "Bash(gh *)", "Bash(GH_HOST= *)", "Read", "Edit", "Write", "Glob", "Grep", "Task", "AskUserQuestion", "Skill"]
---

# GX TDD

프로젝트와 팀의 기존 결정을 바탕으로 계획하고, 바뀐 동작을 실패 테스트부터 구현해 실제 실행 결과로 검증한다. 한국어로 응답한다. Codex 등 다른 하네스에서는 [공통 실행 규약](../gx-work/references/codex-runtime.md)을 먼저 읽는다.

## 작업 시작과 계획

- gx-work가 넘긴 요청·종료점·계획·사용자 답·근거를 그대로 사용한다. 읽기 전용 요청과 옛 `--phase`는 조사와 대화에서 끝낸다. 개발·재개를 직접 요청하면 [gx-work의 진행 중 작업 확인](../gx-work/SKILL.md#진행-중-작업-확인)과 같은 `route` 판정을 먼저 따른다.
- 프로젝트 `CLAUDE.md`를 읽고 `context/README.md`·도메인별 `PROJECTS.md`에서 관련 도메인을 찾는다. 업무 동작을 바꿀 때 해당 정책·성공 기준·요구사항 ID와 [공유 결정 이력](../gx-work/references/decision-history.md)의 확정 답변을 인수 기준에 반영한다.
- 모든 개발은 **테스트·구현 파일을 수정하기 전에** 기대 동작, 변경 범위, 검증 방법을 담은 계획을 사용자에게 보여 준다. 한두 파일의 분명한 수정이고 세 가지가 기존 근거로 확정되며 업무 의미·공개 계약·위험이 그대로면 이 짧은 계획으로 추가 승인 없이 진행한다. 사용자가 사전 확인을 요청하면 답을 기다린다. 범위가 더 크거나 판단이 필요한 변경은 [계획과 설계 비판](references/planning.md)에 따라 설계 이유와 인수 기준까지 담아 **코드를 바꾸기 전에** 승인받는다. 현재 계획과 범위를 이미 승인한 답은 재사용한다.
- 설계 문답을 요청받거나 초안의 범위·동작에 사용자 선택이 필요하면 [설계 문답](references/design-dialogue.md)으로 묻는다. 정책 충돌·서로 다른 요구 해석·권한·데이터 이관·공유 계약 변경은 한 파일이어도 묻기 전에 독립 설계 비판을 거치고, 비판에서 나온 선택까지 한 번에 묻는다. 답을 인수 기준에 반영한 최종 계획을 승인받은 뒤 구현한다.

## 구현과 검증

- 보호 브랜치(main, master, develop)에서 코드를 바꾸지 않는다. 작업 브랜치 이름은 config의 `conventions.branchFormat`을 따른다. 기존 미커밋 변경·stash·다른 작업의 기록을 보존한다.
- 바뀐 동작별로 **실패를 직접 확인한 뒤 구현**한다. 기대한 동작 때문에 실패한 테스트 이름을 출력에서 확인하고, 그 테스트가 구현 뒤 같은 명령·범위에서 통과해야 한다. 컴파일·실행기 오류는 먼저 해결하되, 대상 시그니처가 없으면 구현 쪽이 빈 뼈대를 만들어 실패를 확인·기록한다. 테스트 기대값을 약화하지 않는다. 문구·스타일처럼 동작이 그대로면 관련 테스트를 새로 요구하지 않는다.
- 공용 코드와 계약을 바꿨으면 직접 소비하는 쪽도 확인한다. 계획·디버깅·리뷰 대응도 이 흐름으로 하고, 맡길 때는 `oh-my-gx:` 역할(실패 테스트 red-writer, 구현·지적 수정 implementer, 넓은 조사 researcher)만 쓴다. 다른 플러그인 스킬·에이전트는 사용자가 지정할 때만 쓴다. 역할·리뷰 보고는 작업 기록 폴더 `reports/`에 둔다. RED 역할에는 승인된 동작·경계·공개 계약과 관련 테스트 명령만 넘긴다.
- 고영향 변경은 `oh-my-gx:reviewer`가 인수 기준·결정 원문과 변경을 대조하고 이를 어기는 반례를 찾는다. diff 전달·지적 처리는 [독립 리뷰](references/review.md)를 따른다. 시나리오가 있는 `[동작결함]`은 red-writer 실패 테스트로 재현될 때만 고치고, 기대값 근거가 없으면 사용자에게 묻는다.
- 마지막에 `oh-my-gx:gx-verify`로 관련 테스트·빌드를 실행한다. 인수 기준마다 실행한 테스트나 실제 확인 결과를 연결하고, 미충족·미확인은 구별해 보고한다. 화면 테스트에는 [프론트엔드 테스트](references/frontend-testing.md), 모의 동작만 검증할 위험이 있으면 [테스트 안티패턴](references/testing-anti-patterns.md)을 읽는다.
- 기본 종료점은 검증하고 보고하는 데까지다. 커밋·push·PR은 요청 또는 `workflowDefaults.stopAt`이 정한 범위에서 `oh-my-gx:gx-commit`·`oh-my-gx:gx-pull-request`로 진행한다. SVN 커밋은 사용자가 직접 한다.

## 팀 작업과 기록

- W 작업은 [팀 작업의 착수·재개·완료](../gx-work/references/team-work.md)를 따른다. 선행 작업과 다른 팀원의 착수를 확인하고 검증·인수 결과가 갖춰진 뒤에만 완료를 확정한다. 작업표에 없는 변경은 요청 없이 새 W로 등록하지 않는다.
- 작업 중 확정된 팀 결정은 현재 작업의 `decisions.md`에 선택·이유·적용 범위와 원문 위치를 남긴다. 이후 작업에도 적용할 규칙이 달라졌다면 W 유무와 관계없이 해당 `context/` 문서를 갱신하고 결정 위치를 연결한다. 일회성 예외는 작업 기록에 둔다.
- 기록이 허용된 개발은 첫 테스트·구현 수정 전 현재 작업의 `state.md`에 목표와 사용자에게 보여 준 계획(작은 수정 포함), 결정 위치, 남은 일을 기록한다. 승인이 필요한 작업은 실제 승인 근거도 연결한다. Git은 `.dev/{브랜치명의 /를 -로 바꾼 값}/state.md`, SVN은 `.dev/{작업 이름}/state.md`이고 이름을 로컬 `.dev/.active` 첫 줄에 둔다.

```yaml
pipeline: gx-tdd
status: in_progress     # completed, cancelled
verify-status: pending  # passed
verify-fingerprint: ""
run-id: "20261207-153000-delete-timeout"   # 날짜-시각-영문이름
goal: "건물 일괄 삭제 실패 수정"
stop-at: verify         # commit, pr
branch: fix/delete-timeout
base: develop           # 브랜치 기준, PR 대상
work-id: W150           # W 작업일 때만
current-step: "원인 확인, 수정 전"
```

각 상태 키는 한 번만 쓴다. 후속 수정 시 `in_progress`·`pending`으로 두고 `verify-fingerprint`와 기존 `verify-tree`·`verify-target`을 비운다. 같은 범위의 결정은 이어 쓰고 사용자가 요청한 변경은 계획에 넣는다. 검증 통과 뒤에도 `in_progress`를 유지하고, 요청한 커밋·PR을 마쳤거나 사용자가 마무리했을 때 `completed`로 바꾼다. 보고에 결정 위치를 넣는다.

## 재개와 옛 옵션

`--resume`은 현재 작업 기록과 결정 원문을 읽는다. 예전 단계 커서를 다시 실행하지 않는다. 철회·범위 종료·미응답·취소를 존중하며 닫힌 범위를 새 실행으로 승격하지 않는다. `--ralph`, `ralph.lock`, 진행 중 구형 Ralph 기록은 중단하고 알린다.

옛 옵션 `--core`·`--isolated`·`--from-plan`·`--handoff`는 더 쓰지 않는다고 알리고 요청 본문대로 진행한다. 답할 사용자가 없으면 미결정과 이유를 알리고 해당 작업을 중단한다.
