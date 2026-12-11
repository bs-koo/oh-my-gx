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

- **보호 브랜치**: `main`, `master`, `develop`에는 커밋하지 않는다. 준비하기 전에 `{type}/{영문 소문자 설명}` 작업 브랜치를 별도 명령 `git switch -c`로 먼저 만들어 변경을 그대로 가져가 커밋하고, 만든 브랜치를 알린다. `type`은 config `conventions.branchTypes` 중 변경 내용에 맞는 것이다.
- **detached HEAD**: 커밋하지 않고 브랜치가 필요하다고 알린다.
- **검증 전인 gx-tdd 작업**: `commit` 결과가 `required`이면 `Skill("oh-my-gx:gx-verify", args="--target index")`를 수행한다. 도우미는 [검증 대상 도우미](../gx-verify/references/targets.md)의 `check --target index`와 같은 판정을 한다. 결과에 `worktreeVerified: true`가 있으면 먼저 `notInTarget`(작업 트리 검증에는 들어갔지만 이번 커밋에서 빠지는 파일)을 보여 주고 넣을지 묻는다. 넣으면 `restore` 뒤 그 경로를 포함해 다시 준비하고, 빼면 index를 검증한다. 민감 파일·명시 제외로 뺀 파일은 넣자고 권하지 않는다. 검증이 실패하면 `restore`로 스테이징을 복구하고 커밋하지 않는다.
  - 사용자가 검증 없이 커밋하라고 분명히 말했을 때만(Claude Code) `commit`에 `"acceptRisk": true`를 넣는다. 결과 보고에 "검증 미통과 커밋"이라고 적는다. Codex는 중단한다(도우미도 Claude Code 밖에서는 커밋하지 않는다).
  - 병합을 마무리하는 커밋(충돌을 모두 해결한 상태)에서 `commit` 결과가 `merging: true`이면 Claude Code는 저장소 루트에서 `git commit -F '<메시지 파일>'`로 직접 커밋한다(훅이 경고와 함께 통과시킨다). Codex는 직접 커밋하지 않고 사용자가 터미널에서 커밋하도록 안내한다. 커밋되면 같은 스냅샷으로 `finish`를 불러 트리 대조와 범위 밖 스테이징 복원을 한다. 병합 뒤 다시 검증해야 한다고 알린다.
  - `status: cancelled`인 작업은 막지 않는다. "검증하지 않은 코드(취소된 작업)"라고 알리고 진행한다.
- **중단 기록**: `commit`이 잠금·이전 GX 작업 미이관·범위 종료(`retired`, `migration-required`, `closed`)로 거부하면 `restore`로 되돌리고 중단한다.

## 무엇을 커밋하나

- 이번 요청의 변경만 넣는다. 관련 없어 보이는 변경, 현재 브랜치의 것이 아닌 `.dev/{다른 이름}/` 기록은 빼고 알린다. 어느 쪽인지 알 수 없을 때만 묻는다.
- 배포 기본 민감 패턴(`.env*`, `*.key` 등)과 프로젝트 `sensitiveFilePatterns`에 걸리는 파일은 기본으로 뺀다. 사용자가 넣으라고 한 파일만 `allowSensitive`로 넘긴다. 소스 코드가 이름 때문에 빠졌다면 넣을지 한 번 묻는다.
- `.dev`의 실행 중 파일(질문 대기, 로그, 증거, 시각화 산출물 등)과 50MiB가 넘는 `.dev` 파일도 스크립트가 뺀다. config `devArtifacts`가 `local`이면 그 값을 넘긴다.
- 추적 중인 빌드 산출물(config `projectTypes.*.artifacts`)이 있으면 알리고, 사용자가 원하면 `prepare`의 `untrack`에 넣어 추적만 해제한다.
- `.dev`가 git에서 무시되고 있으면(`git check-ignore -q .dev/x`) 작업 계획과 기록이 커밋에 안 들어간다고 알린다. 여기서 `.gitignore`를 고치지 않는다.

## 커밋하는 방법

플러그인 루트는 이 SKILL.md가 있는 폴더 기준 `../../..`이다. 스크립트에는 JSON을 표준 입력으로 준다. Windows는 `python`, 그 밖에는 `python3`를 쓴다.

1. **준비**: `python <플러그인 루트>/scripts/gx-commit-index.py`에 아래를 보낸다. 스테이징과 제외 확인을 한 번에 한다.
   ```json
   {"action": "prepare", "cwd": "<프로젝트 루트 절대경로>", "paths": null, "excludes": [], "allowSensitive": [], "devArtifacts": "commit", "untrack": []}
   ```
   `paths`가 `null`이면 모든 변경, 배열이면 그 경로만 담는다. 추적만 해제할 산출물은 `untrack`에 넣는다. 결과의 `files`(담긴 파일), `sensitiveExcluded`·`devExcluded`·`largeExcluded`(빠진 파일), `snapshot`을 확인한다. 실패하면 스테이징은 원래대로이므로 오류를 보고한다.
2. **메시지**: 제목은 `{type}: {한국어 요약}`으로 50자 이내, 본문은 빈 줄 뒤에 `-`로 바뀐 점을 적는다. `type`은 브랜치의 작업 유형이다. 사용자가 준 메시지는 그대로 쓰고 `Co-Authored-By` 같은 꼬리표는 붙이지 않는다.
3. **커밋**: 작업 트리 밖 임시 파일에 메시지를 쓴다(Windows는 `C:/…`처럼 드라이브 문자가 있는 경로, Git Bash의 `/tmp/…`는 `cygpath -w`로 바꾼다). 같은 스냅샷으로 `{"action":"commit","cwd":…,"snapshot":…,"messageFile":"<절대 경로>"}`를 보낸다. 도우미가 보호 브랜치·제외·검증 상태를 다시 확인해 커밋하고, 실제 커밋 트리가 준비한 트리와 같은지 대조한다.
4. **결과**: `committed: true`면 `git show --stat HEAD`와 복원한 범위 밖 스테이징을 알린다. `committed: false`면 위 규칙대로 처리한다. 검증으로 상태 기록이 바뀌었으면 같은 스냅샷에 `refresh-state`를 보내 이미 선택된 상태 파일만 갱신하고 다시 `commit`을 보낸다. 작업 트리로 커밋 증거를 대체하지 않는다. `error`(저장소 커밋 훅 실패 등)는 그대로 보고하고, 커밋을 그만두면 `{"action":"restore","cwd":…,"snapshot":…}`로 복구한다.
   - 도우미가 실패로 끝났는데 메시지에 커밋 SHA가 있으면 커밋은 이미 생겼다. `restore`하지 말고 push·PR을 멈춘다. SHA, 스냅샷 위치, 범위 밖 스테이징이 복원되지 않았다는 것(원래 index는 스냅샷의 `original.index`)을 알린다.
   - 막히면 우회하지 말고 이유를 보고한다.

## 미리보기

`--preview`나 "커밋 대상 미리보기" 요청이면 `{"action": "preview", "cwd": …}` 결과로 파일별 포함 여부와 제외 이유를 표로 보여 주고 끝낸다. 파일 내용은 보여 주지 않고, 아무것도 바꾸지 않는다.

## 보고

커밋 제목, 담긴 파일 수, 빠진 파일과 이유, 브랜치를 알린다. gx-tdd 기록이 없는 커밋은 테스트와 빌드를 돌리지 않으므로 "커밋 전 검증 안 함"이라고 적는다. 사용자가 PR도 요청했으면 커밋이 성공한 뒤에만 `Skill("oh-my-gx:gx-pull-request")`로 이어간다.
