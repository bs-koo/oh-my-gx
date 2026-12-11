> 호출 전제: gx-context/SKILL.md가 인자 파싱·모드 선택·하네스 적응을 완료했다. 이 파일의 상대경로는 gx-context/SKILL.md 위치를 기준으로 해석한다.

## 모드 E: 동기화 (--sync)

커밋·PR 이력과 작업 기록(`.dev/*/delivery.md`)을 분석하여 status.md를 갱신한다. gx-tdd 밖에서 개발한 내용과, gx-pull-request가 작업 기록에만 남긴 PR 주소를 원장에 반영할 때 쓴다.

사용자가 동기화를 요청했을 때만 실행하며 개발 중에 자동으로 부르지 않는다. 현재 미커밋 구현은 아래 이력 검색만으로 확인할 수 없다. 이 모드는 원장만 바꾸고 W행 상태는 이어지는 작업 계획 마무리가 다룬다. 최종 verify 뒤 context를 수정하면 기존 지문은 더 이상 현재 트리의 증거가 아니므로 완료·커밋·PR 전에 gx-verify를 다시 통과시킨다.

`--sync` 사용 시 도메인은 인자나 이번 요청 문장에서 정한다("결제 진행 상태 맞춰줘" → 결제). 요청 문장에서도 도메인을 알 수 없을 때, `context/` 하위 도메인이 하나뿐이면 그 도메인을 쓰고, 둘 이상이면 목록을 수집하여 다음과 같이 선택을 요청한다:

```
AskUserQuestion(
  questions: [{
    header: "도메인 선택",
    question: "동기화할 도메인을 선택해주세요.",
    multiSelect: false,
    options: [
      { label: "<도메인1>", description: "context/<도메인1>/" },
      { label: "<도메인2>", description: "context/<도메인2>/" }
    ]
  }]
)
```

### E-1. 사전 확인

1. `context/{도메인}/status.md` Read
2. ⬜ 항목과 PR 열이 `-`인 ✅ 항목이 모두 0개면 → "갱신할 미반영 항목이 없습니다." 출력 후 E-2~E-4를 건너뛰고 E-5로 간다. 여기서 끝내도 SKILL.md의 작업 계획 마무리는 실행한다.
3. ⬜ 항목 목록을 파싱하여 `PENDING_ITEMS` 배열로 저장한다. PR 열이 `-`인 ✅ 항목은 `PR_MISSING_ITEMS`로 따로 저장한다. 이 항목은 상태를 바꾸지 않고 PR 열만 채울 후보다.
4. 현재 작업 복사본의 VCS를 판별하여 `ACTIVE_VCS`를 `git` 또는 `svn`으로 고정한다. `git rev-parse --show-toplevel`이 성공하면 git, 그렇지 않고 `svn info --show-item wc-root`가 성공하면 svn이다. 둘 다 아니면 동기화할 이력을 정할 수 없으므로 종료한다.
5. `<!-- gx-sync ... -->`에서 `SYNC_GIT_HEAD`, `SYNC_SVN_REVISION`, `SYNC_PR_MERGED_AT`을 읽는다. 블록이나 값이 없으면 `-`로 둔다.
6. `ACTIVE_VCS = git`이고 gh를 사용할 수 있을 때만 `PR_SOURCE_ACTIVE = true`로 둔다. 그 밖에는 false이며, 특히 SVN 작업 복사본에서는 gh 설치 여부와 관계없이 PR source를 활성화하지 않는다.
7. 활성 source의 영속 cursor를 명령 인자로 넣기 전에 다음 형식과 실제 값을 엄격히 검증한다. 비활성 source의 cursor는 검증·조회하지 않고 기존 값을 유지한다.
   - git은 `-` 또는 40자리 hexadecimal만 허용한다. 40자리 값은 `git cat-file -e "${SYNC_GIT_HEAD}^{commit}"`도 성공해야 한다.
   - svn은 `-` 또는 부호 없는 10진수 숫자만 허용한다.
   - PR은 `-` 또는 `^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$`에 맞는 엄격한 UTC ISO 8601 값만 허용하고, 정규식 통과 후에도 실제 UTC 날짜·시각으로 파싱되는지 확인한다.
   - 형식·객체·파싱 검증 실패는 해당 소스의 `분석 실패`다. 검증 실패한 cursor를 명령 인자로 사용하지 않는다.
8. 검증 후 조회가 시작되기 전에 활성 VCS의 상한을 한 번만 캡처한다. git의 `git rev-parse HEAD`는 `CANDIDATE_GIT_HEAD`, svn의 `svn info --show-item revision`은 `CANDIDATE_SVN_REVISION`에 저장한다. `PR_SOURCE_ACTIVE = true`일 때만 `CANDIDATE_PR_SYNC_AT`에 현재 UTC 시각을 저장한다. 각 후보 캡처 명령과 후보 값 검증이 성공해야 하며, 아직 status.md에는 쓰지 않는다. 이후 모든 조회는 이 후보 상한을 사용한다.
9. 후보 캡처 뒤 활성 source의 저장 cursor와 상한의 순서를 검증한다.
   - SVN cursor가 `-`가 아니면 `SYNC_SVN_REVISION <= CANDIDATE_SVN_REVISION`이어야 한다. 더 크면 `SVN cursor 역전`으로 명시한 `분석 실패`이며 기존 cursor를 보존한다.
   - PR cursor가 `-`가 아니면 `SYNC_PR_MERGED_AT <= CANDIDATE_PR_SYNC_AT`이어야 한다. 더 크면 `PR cursor 역전`으로 명시한 `분석 실패`이며 기존 cursor를 보존한다.
   - 두 값이 같은 경우만 변경 없음에 해당하는 정상 빈 범위다. cursor가 후보보다 큰 역전은 정상 빈 범위로 처리하지 않는다.

### E-2. git 히스토리 분석

1. **git cursor 조회**: `SYNC_GIT_HEAD`가 `-`가 아니면 `git merge-base --is-ancestor ${SYNC_GIT_HEAD} ${CANDIDATE_GIT_HEAD}`를 실행하고 종료 코드를 보존한다. 종료 코드 `0`만 증분 조회로 인정하여 `git log --format='%H%x00%B%x00' ${SYNC_GIT_HEAD}..${CANDIDATE_GIT_HEAD}`를 실행한다. 종료 코드 `1`은 branch/rewrite로 cursor가 현재 계보에 없다고 보고 2번의 full-ID fallback으로 전환한다. 종료 코드 `2` 이상은 명령 실행 오류이므로 git `분석 실패`이며 fallback하지 않는다.
2. **git 초기·fallback 조회**: 각 pending FR/NFR/AC ID를 전체 이력, 즉 `CANDIDATE_GIT_HEAD`에서 도달 가능한 전체 커밋에서 `git log --format='%H%x00%B%x00' ${CANDIDATE_GIT_HEAD} --regexp-ignore-case --grep=<ID>`로 검색한다. `--grep` 결과도 커밋 제목과 본문 전체인 `%B`에서 5번의 exact token을 재검증한다. 설명 키워드는 최근 100건 `git log --format='%H%x00%B%x00' -100 ${CANDIDATE_GIT_HEAD}`에서 보조 검색한다.
3. **svn 조회**: `SYNC_SVN_REVISION`이 `-`가 아니면 E-1의 순서 검증을 통과한 뒤 `SVN_FROM_REVISION = SYNC_SVN_REVISION + 1`로 계산하여 `svn log --xml -r ${SVN_FROM_REVISION}:${CANDIDATE_SVN_REVISION}`을 조회한다. cursor와 후보가 같아 하한이 상한보다 1 큰 경우만 성공한 빈 범위로 처리한다. 초기 조회는 각 pending ID로 `svn log --xml -r 1:${CANDIDATE_SVN_REVISION} --search <ID>`를 수행하고, 반환된 각 logentry의 메시지에서 exact token을 재검증한다. 설명 키워드는 `svn log --xml -l 100 -r ${CANDIDATE_SVN_REVISION}:1`에서 보조 검색한다.
4. **PR 조회**: `PR_SOURCE_ACTIVE = true`일 때만 PR을 조회한다. 저장소를 확인한 뒤 `gh api --paginate`로 `repos/{owner}/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=100`의 모든 page를 끝까지 읽는다. 각 응답에서 number·title·body·html_url·merged_at을 읽고, merged_at이 null이 아닌 PR만 남긴다. cursor가 있으면 `start = SYNC_PR_MERGED_AT`, 초기 조회면 하한 없음으로 두고 `start <= merged_at < candidate` (`candidate = CANDIDATE_PR_SYNC_AT`) 범위만 분석한다. 모든 page의 명령·JSON 파싱·필드 처리가 성공해야 PR 분석 성공이며, 한 page라도 실패하면 PR `분석 실패`다. `ACTIVE_VCS = svn`이면 결과에 `svn: 건너뜀 (PR 개념 없음)`을 기록하고 SVN 분석과 cursor 처리는 정상적으로 계속한다.
5. **case-insensitive exact ID 매칭**: Git/SVN/PR 모두 pending ID와 입력 텍스트를 ASCII 대문자로 동일하게 정규화한 뒤, git `%B`, SVN 메시지, PR 제목·본문에서 `(^|[^A-Za-z0-9-])<ID>($|[^A-Za-z0-9-])` 경계를 재검증한다. 따라서 `fr-1`은 `FR-1`과 일치하지만 `NFR-1`이나 `FR-10`과 일치하지 않는다. exact ID를 우선 매칭하고, ID가 없을 때만 설명 키워드 일치를 후보로 제시한다.
6. **작업 기록 조회**: git이면 `.dev/*/delivery.md`(gx-pull-request가 PR 생성 뒤 남긴 PR URL·푸시한 SHA·베이스)를 읽는다. `PR_SOURCE_ACTIVE = true`이면 각 PR을 `gh pr view <URL> --json mergedAt,title,body`로 조회해 병합 여부와 제목·본문을 확인한다. 같은 폴더 `state.md`의 `work-id`가 `.dev/plan.md`의 W행을 가리키면 그 행의 요구사항 ID와 연결한다. 범위(`FR-4~6`)는 펼치고, `공통`·`통합` 행의 `{도메인}:FR-N`은 이번 도메인 것만 쓴다. W행이 없으면 조회한 제목·본문에서 `PENDING_ITEMS`·`PR_MISSING_ITEMS`의 ID를 5번과 같은 exact ID 매칭으로 찾는다. 작업 기록은 PR을 만들었다는 근거일 뿐 병합 근거가 아니다. ⬜ 항목은 그 PR이 병합으로 확인되거나, 푸시한 SHA가 기록된 베이스 브랜치(`origin/<베이스>`가 있으면 그것, 없으면 로컬 `<베이스>`)의 조상(`git merge-base --is-ancestor` 종료 코드 `0`)일 때만 ✅ 후보로 올린다. 현재 HEAD를 기준으로 삼지 않는다. 작업 브랜치에서 실행하면 병합 전 SHA도 HEAD의 조상이기 때문이다. 그 밖에는 PR 주소만 보여 주며 상태는 그대로 둔다. `PR_MISSING_ITEMS`에는 PR 주소만 채운다. 읽지 못한 기록은 그 파일만 `분석 실패`로 표시하며 cursor와는 무관하다.
7. 명령 실패, cursor·후보 검증 실패, 출력 파싱 실패는 해당 소스의 `분석 실패`로 표시한다. 분석·명령 실패 시 cursor를 갱신하지 않는다.

### E-3. 매칭 결과 제시

```
status.md 동기화 분석 결과:

  1. ✅ AC-1 (FR-1): 로그인 기능 — 커밋 a1b2c3d "feat: 로그인 기능 추가"
  2. ✅ AC-4 (FR-16): 비밀번호 변경 — PR #125 "FEATURE: 비밀번호 변경"
  3. ⬜ AC-2 (FR-2): 회원가입 — 매칭되는 커밋/PR 없음
  4. ✅ FR-7: 한도 변경 — PR 열만 채움: #131 (작업 기록 .dev/feat-limit/delivery.md)

위 항목을 반영할까요?
```

다음과 같이 확인한다. 사용자가 항목을 조정할 수 있다 (제외/추가).

```
AskUserQuestion(
  questions: [{
    header: "status.md 갱신",
    question: "위 항목을 status.md에 반영할까요?",
    multiSelect: false,
    options: [
      { label: "전체 반영", description: "제안된 항목을 모두 반영합니다" },
      { label: "조정 후 반영", description: "선택하면 후속 질문에서 제외/추가할 항목을 묻습니다" },
      { label: "건너뛰기", description: "갱신하지 않고 종료합니다" }
    ]
  }]
)
```

"조정 후 반영"을 선택하면 제외/추가할 항목을 후속 질문으로 묻고 답변을 기다린다. 원 질문 UI Other의 조정 내용은 바로 받는다. 조정된 항목을 확인한 뒤 E-4로 진행한다.

### E-4. status.md 갱신

사용자가 승인한 항목만 Edit으로 반영:
- ⬜ → ✅ 변경
- PR 열에 PR 링크 또는 커밋 해시 기입. `PR_MISSING_ITEMS`는 상태를 바꾸지 않고 PR 열만 채운다
- 수정일 갱신
- 사용자가 `전체 반영`, `조정 후 반영`, `건너뛰기` 중 하나를 확정하고 모든 활성 source의 분석 명령과, `PR_SOURCE_ACTIVE = true`인 경우 PR의 모든 page 처리가 성공했을 때만 승인한 행 변경과 gx-sync 블록 갱신을 같은 Edit으로 수행한다. 활성 source의 cursor에는 캡처해 둔 `CANDIDATE_GIT_HEAD`, `CANDIDATE_SVN_REVISION`, `CANDIDATE_PR_SYNC_AT`을 기록하고, 사용하지 않은 source의 기존 값을 유지한다.
- 질문 중단, cursor·후보 검증 또는 순서 검증 실패, 파일 Edit 실패, 분석·명령·파싱 실패, PR page 일부 실패 시 기존 cursor를 유지한다.

### E-5. 완료 안내

안내를 출력한 뒤 종료하지 않고 SKILL.md의 작업 계획 마무리로 넘어간다. "건너뛰기"를 골라 원장을 바꾸지 않았어도 넘어간다.

```
status.md 갱신 완료: ✅ {N}건 반영 (AC-1, AC-4)
남은 미반영: ⬜ {M}건
```

---
