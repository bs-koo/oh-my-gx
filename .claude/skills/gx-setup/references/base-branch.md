> gx-setup/SKILL.md에서 해당 분기에 진입할 때 읽는다. 소비 프로젝트 경로·변수는 원래 스킬의 값을 유지하고, 번들 상대경로는 이 파일 위치 기준이다.

### 3.6단계: 기본 베이스 브랜치 (git)

`main`과 `develop`이 함께 있는 저장소(git-flow)는 PR 대상 브랜치를 커밋 계보만으로 가려야 한다. 여기서 한 번 정해 `conventions.baseBranch`에 저장한다. gx-pull-request는 인자로 받은 브랜치와 작업 기록(state.md)의 `base`가 없을 때 이 값을 PR 대상으로 쓰고, gx-edge-cases도 작업 기록의 `base`가 없을 때 비교 기준으로 쓴다. gx-tdd는 작업 브랜치를 만든 기준을 state.md의 `base`에 남기며, 그 값이 이 설정보다 먼저 PR 대상이 된다. 비어 있으면 실행 시 `main`·`master`·`develop` 존재 여부와 `git merge-base`로 정하고, 그래도 가릴 수 없을 때만 묻는다.

1. `conventions.baseBranch`에 값이 있으면 `git rev-parse --verify --quiet <값>` 또는 `origin/<값>`으로 브랜치가 있는지 확인한다. 있으면 `기본 베이스 브랜치 : 완료 ✅ ({값}, 기존 설정 유지)`를 출력하고 끝낸다. 바꾸려면 config 값을 비우고 gx-setup을 다시 실행한다. 브랜치를 찾지 못했으면 그렇게 알리고 2로 간다.
2. `git branch --list main develop`과 `git branch -r --list origin/main origin/develop`으로 로컬·원격 브랜치를 확인한다. `main`과 `develop`이 **함께** 있을 때만 3으로 간다. 그 밖이면 `기본 베이스 브랜치 : 건너뜀 (main·develop 동시 존재 아님 — 실행 시 자동 감지)`를 출력한다.
3. 사용자에게 묻는다.
   ```
   AskUserQuestion(
     questions: [{
       header: "베이스 브랜치",
       question: "main과 develop이 함께 있습니다. PR의 기본 대상 브랜치를 무엇으로 할까요? 저장하면 이후 실행에서 따로 정하지 않습니다.",
       multiSelect: false,
       options: [
         { label: "develop (Recommended)", description: "develop으로 PR합니다 (git-flow)" },
         { label: "main", description: "main으로 PR합니다" },
         { label: "매번 묻기", description: "저장하지 않고 실행마다 커밋 계보로 정하며, 가릴 수 없을 때만 묻습니다" }
       ]
     }]
   )
   ```
4. develop·main을 고르면 상위 스킬의 config helper에 `{"conventions":{"baseBranch":"{선택}"}}`를 넘겨 기록한다. `기본 베이스 브랜치 : 완료 ✅ ({선택})`을 출력한다. "매번 묻기"면 기록하지 않고 `기본 베이스 브랜치 : 건너뜀 (매번 묻기)`를 출력한다.
