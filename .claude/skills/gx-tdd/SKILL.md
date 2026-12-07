---
name: gx-tdd
version: 2.0.0
description: TDD를 명시한 개발, gx-work에서 넘어온 개발 요청, 진행 중 작업 재개에 사용한다. 목표·제약·완료 기준을 지키며 실패하는 테스트를 먼저 쓰고, 완료 전에 실제 실행으로 검증한다. 일반 개발·버그 수정 요청은 gx-work가 먼저 받는다.
argument-hint: "<자연어 요청>"
allowed-tools: ["Bash(python *)", "Bash(python3 *)", "Bash(git *)", "Bash(svn *)", "Bash(test *)", "Bash(mkdir *)", "Bash(cp *)", "Bash(mv *)", "Bash(ls *)", "Bash(find *)", "Bash(pwd *)", "Bash(basename *)", "Bash(dirname *)", "Bash(which *)", "Bash(grep *)", "Bash(wc *)", "Bash(echo *)", "Bash(mktemp *)", "Bash(sort *)", "Bash(rm -f *)", "Bash(./gradlew *)", "Bash(npm *)", "Bash(bun *)", "Bash(npx *)", "Bash(pnpm *)", "Bash(yarn *)", "Bash(pytest *)", "Bash(go *)", "Bash(make *)", "Bash(cmake *)", "Bash(ctest *)", "Bash(ceedling *)", "Bash(cargo *)", "Bash(mvn *)", "Bash(dotnet *)", "Bash(gh *)", "Bash(GH_HOST= *)", "Read", "Edit", "Write", "Glob", "Grep", "Task", "AskUserQuestion", "Skill"]
---

# GX TDD

사용자가 원하는 결과를 만들고, 실제로 되는지 확인해서 보고한다. 진행 순서, 작업을 나누는 방법, 문서 작성 여부, 에이전트 사용은 작업 크기를 보고 직접 정한다. 작은 수정에 큰 절차를 쓰지 않는다. 한국어로 응답한다.

Codex 등 다른 하네스에서는 먼저 [공통 실행 규약](../gx-work/references/codex-runtime.md)을 읽는다. 다른 스킬은 `oh-my-gx:` 접두사로 호출한다.

## 목표

- 원하는 결과와 그 이유를 먼저 파악한다. 코드와 문서를 읽으면 알 수 있는 것은 묻지 않는다.
- 답에 따라 결과가 달라지거나 되돌리기 어려운 결정만 묻는다(요구사항 해석, 데이터 삭제·이관, 운영 영향). 물을 때는 쉬운 말과 구체적인 예시로 설명하고 추천을 함께 말한다.
- "계획만", "설계만", "리뷰만"처럼 범위를 정해 주면 거기서 끝낸다. 이때 파일, 브랜치, 빌드를 건드리지 않는다.

## 제약

- 프로젝트 `CLAUDE.md`와 관련 `context/` 문서를 먼저 읽고 따른다.
- 요청한 범위만 바꾼다. 다른 문제를 발견하면 고치지 말고 알린다.
- 보호 브랜치(main, master, develop)에서 코드를 바꾸지 않는다. 작업 브랜치를 먼저 만든다. 이름은 `.claude/config.json`의 `conventions.branchFormat`을 따른다.
- 이미 있던 미커밋 변경, stash, 다른 작업의 `.dev/` 기록은 건드리지 않는다.
- 기본은 검증하고 보고하는 데까지다. 커밋, push, PR은 사용자가 요청했거나 config `workflowDefaults.stopAt`에 정해져 있을 때만 하고, `oh-my-gx:gx-commit`과 `oh-my-gx:gx-pull-request`로 한다. 강제 push는 하지 않는다. SVN은 `svn commit`을 사용자가 직접 실행한다.
- 테스트와 빌드는 관련된 것만, 한 번에 하나씩 실행한다. 전체 실행은 요청받았거나 범위를 좁힐 수 없을 때만 한다.
- 서브에이전트를 쓸 때는 `oh-my-gx:` 에이전트를 먼저 고른다(`oh-my-gx:red-writer`, `oh-my-gx:implementer`, `oh-my-gx:reviewer`, `oh-my-gx:researcher` 등).
- 토큰 절약 설정을 따른다. `.claude/config.json`의 `modelProfile`이 `eco`이거나 요청에 "에코로"·`--eco`가 있으면 서브에이전트를 `model: "sonnet"`으로 부른다(architect만 원래 모델 유지). "표준으로"·`--standard`는 이번 작업만 원래 모델로 돌린다. 프로파일을 묻지 않는다.
- `--ralph`, "랄프로" 같은 무인 반복 실행 요청은 지원하지 않는다고 알리고 멈춘다. `ralph.lock`이나 `pipeline: gx-ralph` 기록이 있으면 건드리지 않고 알린다.

## 완료 기준

- 바뀐 동작마다, 고치기 전에 실패하고 고친 뒤 통과하는 테스트가 있다. 실패를 직접 확인한 뒤 구현한다. 문구나 스타일처럼 동작이 바뀌지 않는 변경에는 요구하지 않는다.
- 테스트를 통과시키려고 테스트의 기대값을 약하게 바꾸지 않았다.
- 마지막에 `oh-my-gx:gx-verify`를 통과했다(관련 테스트, 빌드, 앱 실행 확인).
- W 작업이면 아래 "W 작업" 절을 지켰다.

테스트를 어떻게 쓸지 애매하면 [테스트 안티패턴](references/testing-anti-patterns.md)을, 화면 테스트를 쓸 때는 [프론트엔드 테스트](references/frontend-testing.md)를 읽는다. 그 밖에는 읽지 않는다.

## W 작업

`.dev/plan.md`에 있는 작업(W01 등)을 할 때 적용한다. 여러 사람이 같은 계획을 쓴다.

- 시작할 때 해당 행의 선행 작업이 끝났는지, 다른 사람이 이미 진행 중인지 확인한다. 걸리면 진행하지 말고 알린다.
- 상태를 `진행`으로, 작업 위치를 현재 브랜치로 바꾼다. 종료점이 커밋이나 PR이면 state.md를 만들기 전에 이 한 파일만 `docs: [plan] {ID} 착수`로 직접 `git commit`하고, PR일 때만 현재 브랜치로 push한다.
- 끝나면 W 행, 요구사항 상태(`context/{도메인}/status.md`), 달라진 `context/` 내용을 결과에 맞게 고친다. 문서를 고친 뒤 마지막에 검증한다.
- W가 없는 작업은 계획이나 요구사항에 자동으로 등록하지 않는다. 사용자가 요청하면 `oh-my-gx:gx-context`로 등록한다.

## 기록

코드를 바꾸기 전에 state.md를 만든다. 커밋 전 훅과 "이어서" 요청이 이 파일을 읽는다. 위치는 git이면 `.dev/{브랜치명의 /를 -로 바꾼 값}/state.md`, SVN이면 `.dev/{작업 이름}/state.md`이고 그 이름을 `.dev/.active` 첫 줄에 적는다(`.active`는 커밋하지 않는다).

```yaml
pipeline: gx-tdd
status: in_progress        # completed, cancelled
verify-status: pending     # passed
verify-fingerprint: ""
run-id: "20261207-153000-delete-timeout"   # 날짜-시각-짧은 이름
goal: "건물 일괄 삭제 실패 수정"
stop-at: verify            # commit, pr
branch: fix/delete-timeout
base: develop              # 작업 브랜치를 만든 기준. PR 대상이 된다
work-id: W150              # W 작업일 때만
current-step: "원인 확인, 수정 전"
```

그 아래에는 이어서 작업하는 데 필요한 것(결정한 내용, 남은 일, 기존 실패 테스트)을 자유롭게 적는다. 위 키 이름을 본문에 `키: 값` 형태로 다시 쓰지 않는다.

- 코드를 바꾸기 시작하면 상태가 무엇이었든 `in_progress`와 `pending`으로 두고 지문을 비운다.
- 검증을 통과해도 `in_progress`로 둔다. 커밋이나 PR까지 끝났거나 사용자가 마무리했다고 하면 `completed`로 바꾼다.
- 같은 브랜치에서 이어지는 요청은 `goal`에 덧붙여 계속한다. 다시 묻지 않는다. 별개의 작업이면 새 브랜치로 나눈다.
- 이전 버전이 남긴 state.md(단계 목록, 승인 기록 등)는 목표와 계획을 알려 주는 자료로만 읽는다. 단계 커서는 따르지 않고 `verify-status`는 `pending`에서 시작한다.

## 진행 중 알림과 보고

오래 걸리는 작업은 지금 하는 일과 남은 일을 중간에 짧게 알린다. 끝나면 쉬운 말로 보고한다.

- 무엇이 문제였거나 무엇을 만들었는지
- 사용자 입장에서 무엇이 달라졌는지
- 무엇으로 확인했는지(테스트, 앱 실행 결과)
- 확인하지 못한 것과 그 이유, 직접 볼 방법
- 사용자가 정해야 할 것이 남았으면 그것

## 옛 옵션

`--core`, `--isolated`, `--phase`, `--handoff`, `--from-plan`은 더 쓰지 않는다. 붙어 있으면 필요 없어졌다고 한 줄로 알리고 목표대로 진행한다. `--phase requirements`, `design`, `review`는 각각 계획만, 설계만, 리뷰만 하라는 뜻으로 받는다. `--resume`은 state.md를 읽고 이어간다.

답할 사용자가 없는 실행에서 꼭 필요한 질문이 생기면, 추측으로 진행하지 않고 질문을 state.md에 남기고 멈춘다.
