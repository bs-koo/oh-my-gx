# 검증 대상 고정

Git은 설치 플러그인의 `scripts/gx-verify-target.py`를 사용한다. 소비 프로젝트 루트는 `git rev-parse --show-toplevel`로 확인한다. 플러그인 루트는 호출한 SKILL.md가 있는 폴더 기준 `../../..`다. Windows는 `python`, 그 밖에는 `python3`을 사용한다. SVN에는 Git 지문을 쓰지 않는다.

1. 실행 직전 `python <도우미> --cwd <프로젝트루트> start --target <worktree|index|head>`를 호출한다. 기본 `worktree`는 로컬 개발, `index`는 실제 선택 스테이징, `head`는 현재 푸시할 커밋이다.
2. 테스트·빌드·앱 확인은 반환된 `directory` 또는 그 아래 모듈에서 실행한다. 로컬 파일이 선택한 코드와 다르면 별도 임시 체크아웃을 돌려준다. 원본에서 승인 조건과 설정을 읽을 수 있지만 실행하지 않은 원본 테스트나 앱 결과를 인용해 통과시킬 수 없다. 필요한 의존성이나 로컬 실행 조건이 임시 위치에 없으면 확인 불가 사유를 보고한다.
3. 실행이 끝나면 `python <도우미> --cwd <프로젝트루트> finish --session <session>`을 호출한다. 검증 대상과 실제 실행 위치가 시작 때와 같은지 확인한다. exit 0이어야 해당 지문을 기록할 수 있다. 실제 테스트와 빌드가 통과해야 승인 기준을 충족한다. 대상이 바뀌었거나 실행 위치(임시 체크아웃)의 코드가 대상과 다르다는 오류에는 검증 중 새로 생기거나 바뀐 경로(최대 20개)가 붙는다. 테스트가 만든 산출물(커버리지 보고서, 새 스냅샷 등)이면 `.gitignore`에 넣거나 지운 뒤 다시 검증하고, 코드 변경이면 그 변경까지 포함해 다시 검증한다.
4. 성공·실패 모두 실제 결과를 남긴 뒤 `python <도우미> --cwd <프로젝트루트> close --session <session>`으로 임시 파일을 정리한다.

커밋은 gx-commit 도우미의 `commit` 액션이 `check --target index`와 같은 판정을 하고, PR은 `check --target head`의 `gate`를 읽는다. `passed`는 그 트리의 통과 기록이 있다는 뜻이다. `required`는 재검증이 필요하다. `commit` 결과나 `check --explain`이 `required`와 함께 `worktreeVerified: true`를 주면 작업 트리 검증은 통과했지만 `notInTarget`(최대 50개, 넘으면 `notInTargetTruncated: true`)의 파일이 대상 트리와 달라 다시 검증해야 한다는 뜻이다. 커밋 전 훅이 부르는 `check`는 이 설명을 계산하지 않는다. `cancelled`·`untracked`는 검증 결과가 아니다. `retired`·`closed`·`migration-required`·`detached`·`commit-mismatch`는 작업을 중단한다. `commit-mismatch`면 `unverifiedCommits`에 준비한 트리와 달랐던 커밋과 그 표식(`marker`)이 온다. `check` 출력의 `commit`은 그때의 전체 HEAD SHA다. 다른 브랜치의 상태가 같은 폴더에 있으면 먼저 기존 작업을 보존하고 이름 충돌을 해소한다.

기존 [코드 지문 계약](fingerprint.md)의 `verify-fingerprint`는 계속 읽는다. 새 기록은 전체 `verify-tree`도 대조한다. `.dev/`는 지문에서 제외한다. 임시 인덱스와 Git 개체 저장소를 쓰므로 원본의 작업 파일이나 스테이징을 변경하지 않는다.

SVN 작업 사본은 루트에서 `python <플러그인 루트>/scripts/gx-svn-fingerprint.py --cwd <작업 사본 루트>`를 테스트·빌드 직전과 직후에 실행한다. 두 번 모두 성공하고 동일한 `svn-sha256:<64자리>`를 반환해야 검증 근거로 기록한다. 수동 커밋을 안내할 때도 지금 계산한 값과 상태 파일의 값을 비교한다. 지문 없는 옛 기록, 값 변경, 조회 실패는 재검증 사유다. helper는 저장소와 URL, 혼합 리비전, 속성·작업 파일 변경 및 새 파일 내용을 확인하며 `.dev/`는 제외한다.
