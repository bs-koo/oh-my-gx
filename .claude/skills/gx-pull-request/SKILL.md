---
name: gx-pull-request
version: 2.0.0
description: 현재 Git 브랜치의 PR 생성·'PR 올려'·'풀리퀘' 요청에 사용한다. 검증 상태를 확인하고 커밋 이력을 바탕으로 제목·본문을 작성해 PR을 생성한다.
argument-hint: "[base-branch]"
allowed-tools:
  - Read
  - Bash(git log:*)
  - Bash(git diff:*)
  - Bash(git push:*)
  - Bash(git remote:*)
  - Bash(git branch:*)
  - Bash(git status:*)
  - Bash(git rev-parse:*)
  - Bash(git merge-base:*)
  - Bash(gh:*)
  # GH_HOST=<host> gh <cmd> 형태(GitHub Enterprise 호스트 지정)
  - Bash(GH_HOST=github.com gh:*)
  - Bash(which:*)
  - Bash(curl:*)
  - Bash(basename:*)
  - Bash(mktemp:*)
  - Bash(cat:*)
  - Bash(rm -f:*)
  # 검증 대상 확인·대상 브랜치 저장 스크립트 (Python 3.10+)
  - Bash(python:*)
  - Bash(python3:*)
  - AskUserQuestion
  - Skill
---

# PR 만들기

현재 브랜치의 커밋으로 PR을 만들고 주소를 알린다. 리뷰어가 코드를 열기 전에 왜, 무엇을 바꿨는지 알 수 있게 쓴다. 한국어로 응답한다.

Codex 등 다른 하네스에서는 먼저 [공통 실행 규약](../gx-work/references/codex-runtime.md)을 읽는다. SVN 프로젝트(`.claude/config.json`의 `vcs`가 `svn`)면 PR이 없으므로 지원하지 않는다고 알린다.

## 만들면 안 되는 경우

아래에 해당하면 원격에 올리기 전에 멈추고 이유를 알린다.

- `gh`가 없거나 로그인돼 있지 않다(`gh auth status`). 사용자가 직접 `gh auth login`을 하도록 안내한다.
- `origin`이 없거나 GitHub/GitHub Enterprise 저장소를 가리키지 않는다. detached HEAD다. 현재 브랜치가 대상 브랜치와 같다. 대상 브랜치보다 앞선 커밋이 없다.
- **검증 전인 gx-tdd 작업**: 커밋이 확정된 뒤 [검증 대상 도우미](../gx-verify/references/targets.md)의 `check --target head`가 `required`이면 `Skill("oh-my-gx:gx-verify", args="--target head")`를 통과시킨다. 미커밋 수정에서 얻은 결과는 커밋의 증거가 될 수 없다. 사용자가 검증 없이 올리라고 분명히 말했을 때만(Claude Code) 진행하고 Checklist에 `- [ ] 검증 미통과`를 넣는다. Codex는 중단한다.
- `ralph.lock` 또는 진행 중인 `pipeline: gx-ralph`·`flags: --ralph`, 예전 범위 종료 기록(`scope-status: closed`, `current-step: 범위 종료 확인`)이 있다.
- `check --target head`가 `commit-mismatch`이면 준비한 범위 밖의 내용(저장소 커밋 훅이 고친 파일 등)이 이미 커밋 이력에 있다. 해당 커밋과 스냅샷을 사용자에게 알리고 push·PR을 중단한다. 사용자가 그 커밋 내용을 확인하고 유지하기로 하면 결과의 `unverifiedCommits`에 적힌 `marker` 파일을 지운 뒤 `--target head`로 다시 검증한다.

`status: cancelled`인 작업은 막지 않는다. Checklist에 `- [ ] 검증 미통과(취소된 작업)`을 넣는다.

## 대상 브랜치

다음 순서로 정하고, 올리기 전에 대상 브랜치와 올라갈 커밋(`git log --oneline <대상>..HEAD`)을 알린다.

1. 사용자가 말한 브랜치(인자)
2. state.md의 `base`
3. config `conventions.baseBranch`
4. `main`, `master`, `develop` 중 하나만 있으면 그 브랜치
5. 여럿이면 현재 브랜치가 갈라져 나온 쪽(`git merge-base`가 가장 최근인 브랜치)

5번으로도 가릴 수 없을 때만 묻는다. 후보마다 "이 브랜치(다음부터 기본값으로 저장)"와 "이번만"을 선택지로 두어 답 한 번으로 저장 여부까지 정한다. 이름은 영문자·숫자·`-`·`_`·`.`·`/`만 허용하고, 로컬이나 `origin`에 있는지 확인한다. 저장을 골랐으면 PR을 만든 뒤 `python <플러그인 루트>/scripts/codex-project-config.py --cwd <프로젝트 루트> --updates -`에 `{"conventions":{"baseBranch":"<이름>"}}`를 표준 입력으로 주어 저장하고 알린다(플러그인 루트는 이 SKILL.md 폴더 기준 `../../..`, 설정 파일이 없으면 이 키만 담아 만든다).

## 미커밋 변경

- 사용자가 커밋과 PR을 함께 요청했으면 먼저 `Skill("oh-my-gx:gx-commit")`을 하고, 성공한 뒤에 계속한다.
- PR만 요청했는데 미커밋 변경이 있으면, 이번 PR에 들어가지 않는다고 알리고 커밋된 내용으로 진행한다. 커밋이 하나도 없으면 먼저 커밋하라고 안내하고 끝낸다.

## 제목과 본문

`git log <대상>..HEAD`와 `git diff <대상>...HEAD --stat`을 읽고 쓴다(커밋이 50개를 넘으면 `--oneline` 요약만).

- **제목**: `[{TYPE}] 설명을 ~한다.` 50자 이내. `TYPE`은 브랜치 이름 첫 부분을 config `conventions.prTitleMapping`으로 바꾼 값이다(`feat` → `FEATURE`, `fix` → `BUGFIX`).
- **본문**: 아래 틀을 쓴다. Checklist 말고는 불릿이 아니라 문장으로 쓴다.

```
## Background
왜 이 변경이 필요한지. 어떤 문제가 있었는지.

## Summary
무엇을 했는지와 핵심 접근 방식.

## Changes
무엇이 어떻게 바뀌었는지를 기능 단위로. 파일 이름을 나열하지 않는다.

## Checklist
- [ ] 주요 기능이 로컬에서 동작하는지 확인
- [ ] 테스트 통과 확인
```

- Checklist는 변경에 맞게 고친다. 테스트가 없는 변경이면 테스트 항목을 빼고, DB 변경이나 설정 변경이 있으면 그 항목을 넣는다.
- gx-tdd 작업이면 state.md의 메모에서 확인한 것, 확인하지 못한 것, 기존 실패 테스트를 가져와 Checklist 위에 `## Audit Summary`로 적는다. 확인하지 못한 것을 빼지 않는다.
- 업무 규칙이 바뀌면 Summary와 Audit Summary에 변경된 규칙·적용 범위, decisions/context의 근거 위치, 인수 확인 결과와 미확인 항목을 적는다. 규칙 변경이 없으면 이 항목을 생략한다.
- `Co-Authored-By` 같은 꼬리표는 붙이지 않는다.

## 올리고 만들기

1. 열린 PR을 `gh pr view --json url,state,baseRefName`으로 확인한다. 베이스가 결정한 대상과 같을 때만 재사용한다. 다르면 기존 PR의 주소·베이스를 알리고 푸시나 편집 전에 멈춘다. PR이 없다는 결과와 조회 실패를 구별한다.
2. `check --target head`로 검증 근거와 HEAD·브랜치를 다시 확인한다. 기록이 없거나 취소한 작업은 검증하지 않았음을 명시한다. 확정한 SHA로 `git push origin <전체 SHA>:refs/heads/<현재 브랜치>`만 실행한다(제한 시간은 config `timeouts.network`, 기본 120000ms). 강제 푸시는 하지 않는다. 실패하면 오류를 보여 주고 끝낸다.
3. 열린 PR이 없으면 본문을 임시 파일에 쓰고 `gh pr create --base <대상> --head <현재 브랜치> --title "<제목>" --body-file <파일>`을 실행한다. 기존 PR이면 대상을 다시 만들지 않고, 내용이 크게 달라졌을 때만 확인한 URL로 `gh pr edit`을 실행한다. GitHub Enterprise에서는 같은 `GH_HOST`를 인증·조회·생성·편집에 사용한다. 실패하면 올린 브랜치와 오류를 알린다.
4. 실제 PR 주소를 알린다. 같은 작업에 기존 상태 기록이 있으면 그 폴더의 `delivery.md`에 PR URL, 푸시한 SHA, 베이스를 남긴다. 도메인 원장의 PR 주소는 명시적 후속 gx-context sync에서 반영하며 전달 기록만 자동 커밋하거나 푸시하지 않는다.

## 알림

새 PR을 만들었고 config `notifications.googleChat`의 `enabled`가 `true`이며 `webhookUrl`이 있으면 `[프로젝트 폴더 이름] 새로운 PR을 확인해주세요: <주소>`를 보낸다(JSON 본문을 임시 파일에 쓰고 `curl --max-time 10 -s -o /dev/null -X POST "<webhookUrl>" -H "Content-Type: application/json; charset=utf-8" --data-binary "@<파일>"`). 실패해도 경고만 한다. 설정이 없으면 아무 말도 하지 않는다.
