---
name: gx-commit
version: 2.0.0
description: Git 변경사항의 커밋(commit), 커밋 대상 미리보기, 포함·제외 파일 확인 요청에 사용한다. 보호 브랜치·검증 상태를 확인하고 브랜치 규칙에 맞는 한국어 메시지로 커밋한다.
argument-hint: "[메시지] [--preview]"
allowed-tools:
  - Bash(git rev-parse:*)
  - Bash(git status:*)
  - Bash(git diff:*)
  - Bash(git add:*)
  - Bash(git commit:*)
  - Bash(git show:*)
  - Bash(git branch:*)
  - Bash(git switch:*)
  - Bash(git check-ignore:*)
  - Bash(git reset:*)
  - Bash(git log:*)
  - Bash(git rm:*)
  - Bash(which:*)
  - Bash(test:*)
  # 스테이징·제외·복구 스크립트 (Python 3.10+)
  - Bash(python:*)
  - Bash(python3:*)
  - Read
  - Glob
  - Grep
  - AskUserQuestion
  - Skill
---

# 커밋

이번 작업의 변경을 안전하게 커밋하고, 무엇이 들어갔는지 알린다. 범위가 분명하면 다시 묻지 않는다. 한국어로 응답한다.

Codex 등 다른 하네스에서는 먼저 [공통 실행 규약](../gx-work/references/codex-runtime.md)을 읽는다. SVN 수동 커밋 안내 직전에 진행·완료된 TDD 작업의 [작업 사본 지문](../gx-verify/references/targets.md)을 대조하고 달라졌으면 다시 검증한다.

## 커밋하면 안 되는 경우

- **보호 브랜치**: `main`, `master`, `develop`에는 커밋하지 않는다. `{type}/{영문 소문자 설명}` 이름으로 작업 브랜치를 만들어(`git switch -c`) 변경을 그대로 가져가 커밋하고, 만든 브랜치를 알린다. `type`은 config `conventions.branchTypes` 중 변경 내용에 맞는 것이다.
- **detached HEAD**: 커밋하지 않고 브랜치가 필요하다고 알린다.
- **검증 전인 gx-tdd 작업**: 준비한 스테이징의 [검증 대상 도우미](../gx-verify/references/targets.md) `check --target index`가 `required`이면 `Skill("oh-my-gx:gx-verify", args="--target index")`를 수행한다. 실패하면 준비 스냅샷으로 스테이징을 복구하고 커밋하지 않는다.
  - 사용자가 검증 없이 커밋하라고 분명히 말했을 때만(Claude Code) 커밋 직전에 `{"action":"accept-risk","cwd":…,"target":"index"}`를 보낸다. 결과 보고에 "검증 미통과 커밋"이라고 적는다. Codex는 중단한다.
  - 병합을 마무리하는 커밋(충돌을 모두 해결한 상태)은 그대로 진행하고, 병합 뒤 다시 검증해야 한다고 알린다.
  - `status: cancelled`인 작업은 막지 않는다. "검증하지 않은 코드(취소된 작업)"라고 알리고 진행한다.
- **중단 기록**: `check --target index`가 잠금·이전 GX 작업 미이관·범위 종료(`retired`, `migration-required`, `closed`)를 알리면 준비 전에 중단한다.

커밋 전 훅도 보호 브랜치와 검증 상태를 다시 확인한다. 훅이 막으면 우회하지 말고 이유를 보고한다.

## 무엇을 커밋하나

- 이번 요청의 변경만 넣는다. 관련 없어 보이는 변경, 현재 브랜치의 것이 아닌 `.dev/{다른 이름}/` 기록은 빼고 알린다. 어느 쪽인지 알 수 없을 때만 묻는다.
- 배포 기본 민감 패턴(`.env*`, `*.key` 등)과 프로젝트 `sensitiveFilePatterns`에 걸리는 파일은 기본으로 뺀다. 사용자가 넣으라고 한 파일만 `allowSensitive`로 넘긴다. 소스 코드가 이름 때문에 빠졌다면 넣을지 한 번 묻는다.
- `.dev`의 실행 중 파일(질문 대기, 로그, 증거, 시각화 산출물 등)과 50MiB가 넘는 `.dev` 파일도 스크립트가 뺀다. config `devArtifacts`가 `local`이면 그 값을 넘긴다.
- 추적 중인 빌드 산출물(config `projectTypes.*.artifacts`)이 있으면 알리고, 사용자가 원하면 `untrack`으로 추적만 해제한다.
- `.dev`가 git에서 무시되고 있으면(`git check-ignore -q .dev/x`) 작업 계획과 기록이 커밋에 안 들어간다고 알린다. 여기서 `.gitignore`를 고치지 않는다.

## 커밋하는 방법

플러그인 루트는 이 SKILL.md가 있는 폴더 기준 `../../..`이다. 스크립트에는 JSON을 표준 입력으로 준다. Windows는 `python`, 그 밖에는 `python3`를 쓴다.

1. **준비**: `python <플러그인 루트>/scripts/gx-commit-index.py`에 아래를 보낸다. 스테이징과 제외 확인을 한 번에 한다.
   ```json
   {"action": "prepare", "cwd": "<프로젝트 루트 절대경로>", "paths": null, "excludes": [], "allowSensitive": [], "devArtifacts": "commit"}
   ```
   `paths`가 `null`이면 모든 변경, 배열이면 그 경로만 담는다. 결과의 `files`(담긴 파일), `sensitiveExcluded`·`devExcluded`·`largeExcluded`(빠진 파일), `snapshot`을 확인한다. 실패하면 스테이징은 원래대로이므로 오류를 보고한다.
2. **검증**: 준비한 인덱스의 `gate`를 확인한다. 대상 검증으로 상태 기록이 바뀌면 같은 스냅샷에 `refresh-state`를 호출해 이미 선택된 상태 파일만 갱신한다. 작업 트리로 커밋 증거를 대체하지 않는다.
3. **메시지**: 제목은 `{type}: {한국어 요약}`으로 50자 이내, 본문은 빈 줄 뒤에 `-`로 바뀐 점을 적는다. `type`은 브랜치의 작업 유형이다. 사용자가 준 메시지는 그대로 쓰고 `Co-Authored-By` 같은 꼬리표는 붙이지 않는다.
4. **커밋**: 작업 트리 밖 임시 파일에 메시지를 쓴다. 같은 스냅샷에 `assert-excluded`와 `check --target index`를 다시 실행하고, 근거가 여전히 맞을 때 저장소 루트에서 확인한 파일 경로로 별도 명령 `git commit -F '<절대 경로>'`를 실행한다.
5. **마무리**: 성공하면 `{"action":"finish","cwd":…,"snapshot":…}`을 보내 실제 커밋 전체가 준비한 트리와 같은지 확인한다. 다르면 로컬 커밋과 스냅샷을 보존하고 push·PR을 중단한다. 일치하면 `git show --stat HEAD`와 복원한 범위 밖 스테이징을 알린다. 커밋 생성 전에 중단되면 `restore`로 복구한다.

## 미리보기

`--preview`나 "커밋 대상 미리보기" 요청이면 `{"action": "preview", "cwd": …}` 결과로 파일별 포함 여부와 제외 이유를 표로 보여 주고 끝낸다. 파일 내용은 보여 주지 않고, 아무것도 바꾸지 않는다.

## 보고

커밋 제목, 담긴 파일 수, 빠진 파일과 이유, 브랜치를 알린다. gx-tdd 기록이 없는 커밋은 테스트와 빌드를 돌리지 않으므로 "커밋 전 검증 안 함"이라고 적는다. 사용자가 PR도 요청했으면 커밋이 성공한 뒤에만 `Skill("oh-my-gx:gx-pull-request")`로 이어간다.
