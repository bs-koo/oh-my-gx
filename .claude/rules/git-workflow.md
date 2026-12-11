# VCS 워크플로우

이 규칙은 `.claude/config.json`의 `"vcs"` 값에 따라 분기한다.

---

## Git 워크플로우 (vcs: "git" 또는 미설정)

**이 섹션은 `config.json`의 `vcs`가 `"git"`이거나 미설정(`""`)일 때만 적용한다. `"svn"`이면 아래 SVN 섹션을 따른다.**

### 브랜치 규칙

코드를 수정할 때는 **보호 브랜치(main/master/develop)에서 직접 수정하지 마세요.** (PreToolUse 훅 `pre-tool-guard.sh`가 이 세 브랜치의 커밋을 차단한다.)

1. **파일을 수정하기 전에** 작업 브랜치를 먼저 생성하세요. 수정 후에 브랜치를 만드는 것이 아니라, 브랜치를 만든 뒤 수정을 시작하세요.

#### 브랜치 정리 시 안전 규칙

브랜치 삭제, `git clean` 등 정리 작업 전에 반드시 확인하세요:

1. `git status`로 미커밋 변경사항(modified, untracked) 확인
2. `git stash list`로 stash 확인
3. **미커밋 변경사항이 있으면 절대 삭제하지 않는다** — 사용자에게 먼저 알리고 지시를 받을 것
4. `--force` 옵션(`git branch -D` 등) 사용 금지 — 사용자가 명시적으로 요청한 경우에만
5. PR이 머지되었더라도 워킹 디렉토리에 새 작업이 시작되었을 수 있으므로 **PR 상태만으로 판단하지 않는다**

### 커밋 규칙

커밋/PR 스킬 라우팅 규칙은 `.claude/rules/skill-routing.md`를 따른다.

gx-tdd의 커밋·PR 검증은 대상 인덱스와 푸시할 HEAD를 각각 확인한다. 신뢰된 PreToolUse 훅(`pre-tool-guard.sh` G3)도 직접 `git commit` 시도를 검사한다. Python 3.10+가 있으면 gx-commit·gx-pull-request와 같은 `scripts/gx-verify-target.py check` 판정을 쓰고, 없을 때만 이전 bash 판정을 쓴다. 진행 중인 GX 작업이 있는 저장소의 detached HEAD 커밋은 막는다. Claude Code의 위험 수용은 gx-commit 도우미의 `commit` 액션에서만 받고(훅은 토큰을 읽지 않는다), 훅의 확인 생략은 bypassPermissions의 allow뿐이며 병합 마무리 커밋은 일반 권한 흐름에 맡긴다. Codex에서는 사용자 확인만으로 검증 미통과를 우회하지 않는다. 훅이 실제로 실행됐는지는 설치·신뢰 상태로 확인한다.

### 작업 상태와 최신 기준 확인

`gx-work`의 읽기 전용 상태 확인으로 현재 브랜치·진행 작업·미커밋 변경을 확인한다. 계획·조사·상태 조회에서는 checkout, pull, rebase, stash를 실행하지 않는다.

베이스를 갱신하거나 브랜치를 옮겨야 하면 현재 작업의 기록과 사용자 범위를 먼저 확인한다. PR이 병합됐어도 기존 브랜치에 이어진 작업이나 미커밋 변경이 있는지 확인한다. W의 관련 원격 브랜치와 공유 여부는 [팀 작업](../skills/gx-work/references/team-work.md)을 따른다.

**제거된 실행 기록**: `.dev/{branch-slug}/state.md`가 `pipeline: gx-ralph`·`status: in_progress`이거나 활성 flags에 Ralph가 있거나 `ralph.lock`이 남아 있으면 최신 상태 유지 절차 전에 읽기 전용으로 중단한다. 브랜치 복귀·pull·rebase·커밋이나 러너 재실행을 하지 않고 기록을 보존한다. 실행 종료를 확인한 뒤 사용자가 명시한 새 TDD 범위로 전환한다. 완료된 과거 기록을 새 실행의 승인으로 쓰지 않는다.

---

## SVN 워크플로우 (vcs: "svn")

### 브랜치 규칙

SVN은 브랜치 없이 trunk에서 직접 작업한다. 별도 브랜치 생성/관리가 불필요하다.

### 커밋 규칙

SVN에서는 `/gx-commit`, `/gx-pull-request` 스킬을 지원하지 않는다. 사용자가 터미널에서 `svn commit`을 직접 실행하도록 안내한다 (PreToolUse 훅이 Claude의 `svn commit` 실행을 차단하므로 대신 실행하지 않는다).

`.dev/.active`의 작업 기록(없으면 `.dev/trunk/state.md`)이 `pipeline: gx-tdd`이면서 `status: in_progress` 또는 `status: completed`이면, 수동 커밋을 안내하기 직전에 [SVN 검증 지문](../skills/gx-verify/references/targets.md)을 다시 계산한다. `verify-status: passed`와 기록된 지문이 현재 작업본에 일치할 때 안내하고, 값이 바뀌거나 비교할 수 없으면 재검증한다. 사용자 터미널의 직접 커밋은 훅의 적용 범위 밖이다.

### 최신 상태 유지

읽기 전용 요청에서는 `svn info`·`svn status`로 확인한다. 최신 기준으로 갱신해야 하는 작업에서는 미커밋 변경과 작업 범위를 확인하고 허용된 경우에만 `svn update`를 실행한다.
