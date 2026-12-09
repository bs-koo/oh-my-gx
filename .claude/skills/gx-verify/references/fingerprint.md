> 정상 검증의 상태 기록에는 [검증 대상 고정](targets.md)의 `start`·`finish`가 확인한 작업 트리, 인덱스 또는 HEAD의 지문을 쓴다. 아래 독립 helper는 기존 출력 형식과 작업 트리의 지문 진단을 위한 설명이다.

# verify 코드 지문

아래는 Git 지문 규약이다. SVN 작업 사본은 [SVN 검증 대상 지문](targets.md)을 사용한다.

**Claude Code와 Codex 모두** 설치된 GX 플러그인 루트의 `scripts/codex-fingerprint.py`로 구한다. 파일이 실제로 있는지 확인하고, 소비 프로젝트 절대경로는 `git rev-parse --show-toplevel`로 확인한다. Windows는 확인된 Python 3.10+ 실행 파일로 `python "<GX_PLUGIN_ROOT>/scripts/codex-fingerprint.py" --cwd "<PROJECT_ROOT>"`, 그 밖에는 `python3 "$GX_PLUGIN_ROOT/scripts/codex-fingerprint.py" --cwd "$PROJECT_ROOT"`를 실행한다. **종료 코드 0, 비어 있지 않은 stdout의 정확한 한 줄, `^[0-9a-f]+:[0-9a-f]{12}$` 형식**을 모두 확인한 뒤에만 신선한 지문으로 사용한다. 예를 들어 `8c235d4:notree`는 형식 오류다. helper 부재·실패·빈/잘못된 출력이면 테스트·빌드가 통과했어도 verify 게이트는 실패다. `verify-status: passed`를 기록하거나 이전 passed를 유지하지 말고, state.md를 `pending`으로 두고 잘못된/기존 `verify-fingerprint`를 제거한 뒤 차단 사유를 보고한다.

helper가 계산하는 값은 커밋 전 훅과 같다. 아래는 그 규약의 설명이며 **직접 실행하지 않는다**. 하위 폴더에서 실행하면 `.dev`가 빠지지 않아 state.md를 기록할 때마다 지문이 달라지고, 임시 인덱스만 바꿔도 `git add`/`write-tree`가 소비 저장소 `.git/objects`에 쓴다.
```bash
# 저장소 루트에서, 임시 인덱스로(실제 인덱스는 건드리지 않는다)
GIT_INDEX_FILE="$IDX" git add -A
GIT_INDEX_FILE="$IDX" git rm -r --cached -q --ignore-unmatch .dev
GIT_INDEX_FILE="$IDX" git write-tree   # 앞 12자만 사용
git rev-parse --short HEAD
```
`{HEAD 단축}:{트리해시 앞12자}` 형태가 `verify-fingerprint` 값이다 (예: `7c9e814:3ca970cc12ab`). `.dev/` 제외는 파이프라인 산출물이 코드가 아니기 때문이며, 훅·gx-commit·gx-pull-request·라우팅이 같은 규약으로 **트리 성분을** 대조한다 (HEAD 성분은 기록·추적용).
