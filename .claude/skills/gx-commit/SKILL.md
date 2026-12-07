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

Codex 등 다른 하네스에서는 먼저 [공통 실행 규약](../gx-work/references/codex-runtime.md)을 읽는다. SVN 프로젝트(`.claude/config.json`의 `vcs`가 `svn`)면 지원하지 않는다고 알리고 `svn commit`을 직접 실행하도록 안내한다.

## 커밋하면 안 되는 경우

- **보호 브랜치**: `main`, `master`, `develop`에는 커밋하지 않는다. `{type}/{영문 소문자 설명}` 이름으로 작업 브랜치를 만들어(`git switch -c`) 변경을 그대로 가져가 커밋하고, 만든 브랜치를 알린다. `type`은 config `conventions.branchTypes` 중 변경 내용에 맞는 것이다.
- **detached HEAD**: 커밋하지 않고 브랜치가 필요하다고 알린다.
- **검증 전인 gx-tdd 작업**: `.dev/{브랜치명의 /를 -로 바꾼 값}/state.md`가 `pipeline: gx-tdd`, `status: in_progress`인데 `verify-status`가 `passed`가 아니거나 `verify-fingerprint`의 트리 부분(`:` 뒤 12자)이 지금 코드와 다르면, 먼저 `Skill("oh-my-gx:gx-verify")`를 통과시킨다. 통과하지 못하면 커밋하지 않고 이유를 보고한다. 지금 코드의 지문은 `python <플러그인 루트>/scripts/codex-fingerprint.py --cwd <프로젝트 루트>`로 구한다.
  - 사용자가 검증 없이 커밋하라고 분명히 말했을 때만(Claude Code) 아래 `prepare` 뒤, 커밋 직전에 `{"action":"accept-risk","cwd":…}`를 한 번 보내고 커밋한다. 결과 보고에 "검증 미통과 커밋"이라고 적는다. Codex에서는 이 길이 없다.
  - 병합을 마무리하는 커밋(충돌을 모두 해결한 상태)은 그대로 진행하고, 병합 뒤 다시 검증해야 한다고 알린다.
  - `status: cancelled`인 작업은 막지 않는다. "검증하지 않은 코드(취소된 작업)"라고 알리고 진행한다.
- **옛 무인 실행 기록**: `ralph.lock`이 있거나 state가 `pipeline: gx-ralph`이고 진행 중이면 커밋하지 않고 알린다. 기록은 건드리지 않는다.

커밋 전 훅도 보호 브랜치와 검증 상태를 다시 확인한다. 훅이 막으면 우회하지 말고 이유를 보고한다.

## 무엇을 커밋하나

- 이번 요청의 변경만 넣는다. 관련 없어 보이는 변경, 현재 브랜치의 것이 아닌 `.dev/{다른 이름}/` 기록은 빼고 알린다. 어느 쪽인지 알 수 없을 때만 묻는다.
- 민감 파일(config `sensitiveFilePatterns`: `.env*`, `*.key` 등)은 스크립트가 기본으로 뺀다. 사용자가 넣으라고 한 파일만 `allowSensitive`로 넘긴다. 빠진 파일이 비밀값이 아니라 이름만 걸린 소스 코드로 보이면 넣을지 한 번 묻는다.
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
2. **메시지**: 제목은 `{type}: {한국어 요약}`으로 50자 이내, 본문은 빈 줄 뒤에 `-`로 바뀐 점을 적는다. `type`은 브랜치 이름의 첫 부분(`feat/login` → `feat`, `codex/feat-…`처럼 도구 이름이 앞에 있으면 그다음)이고, 알 수 없으면 변경 내용에 맞는 것을 고른다. 사용자가 준 메시지가 있으면 그것을 쓴다. `Co-Authored-By` 같은 꼬리표는 붙이지 않는다.
3. **커밋**: 메시지를 작업 트리 밖의 임시 파일(`mktemp`)에 써서 `git commit -F <파일>`로 커밋한다. 작업 트리 안에 쓰면 검증한 코드 지문이 달라진다.
4. **마무리**: 성공하면 `{"action": "finish", "cwd": …, "snapshot": …}`을 보내고 `git show --stat HEAD`로 결과를 보여 준다. 커밋이 실패하면 `{"action": "restore", "cwd": …, "snapshot": …}`으로 스테이징을 되돌린다. 파일 이름으로 직접 되돌리지 않는다.

## 미리보기

`--preview`나 "커밋 대상 미리보기" 요청이면 `{"action": "preview", "cwd": …}` 결과로 파일별 포함 여부와 제외 이유를 표로 보여 주고 끝낸다. 파일 내용은 보여 주지 않고, 아무것도 바꾸지 않는다.

## 보고

커밋 제목, 담긴 파일 수, 빠진 파일과 이유, 브랜치를 알린다. gx-tdd 기록이 없는 커밋은 테스트와 빌드를 돌리지 않으므로 "커밋 전 검증 안 함"이라고 적는다. 사용자가 PR도 요청했으면 커밋이 성공한 뒤에만 `Skill("oh-my-gx:gx-pull-request")`로 이어간다.
