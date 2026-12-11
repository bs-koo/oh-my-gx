> 정상 검증의 상태 기록에는 [검증 대상 고정](targets.md)의 `start`·`finish`가 돌려준 지문을 쓴다. 이 파일은 지문 형식과, Python이 없을 때 커밋 전 훅이 쓰는 계산을 설명한다.

# verify 코드 지문

Git의 `verify-fingerprint`는 `{HEAD 단축}:{트리 해시 앞 12자}` 형태다(예: `7c9e814:3ca970cc12ab`). SVN 작업 사본은 [SVN 검증 대상 지문](targets.md)을 쓴다. 진단할 때는 설치 플러그인의 `scripts/codex-fingerprint.py --cwd <프로젝트 루트>`로 같은 값을 구한다. 종료 코드 0과 `^[0-9a-f]+:[0-9a-f]{12}$` 형식의 한 줄이 아니면(예: `8c235d4:notree`) 지문으로 쓰지 않는다.

커밋 전 훅은 Python 3.10+가 있으면 `scripts/gx-verify-target.py check`로 판정하고, 없을 때만 아래 규약을 bash로 계산한다. 아래는 그 설명이며 **직접 실행하지 않는다**. 하위 폴더에서 실행하면 `.dev`가 빠지지 않아 state.md를 기록할 때마다 지문이 달라지고, 임시 인덱스만 바꿔도 `git add`/`write-tree`가 소비 저장소 `.git/objects`에 쓴다.
```bash
# 저장소 루트에서, 임시 인덱스로(실제 인덱스는 건드리지 않는다)
GIT_INDEX_FILE="$IDX" git add -A
GIT_INDEX_FILE="$IDX" git rm -r --cached -q --ignore-unmatch .dev
GIT_INDEX_FILE="$IDX" git write-tree   # 앞 12자만 사용
git rev-parse --short HEAD
```
`.dev/`는 파이프라인 산출물이라 지문에서 뺀다. 훅·gx-commit·gx-pull-request·라우팅은 **트리 성분**만 대조한다(HEAD 성분은 기록·추적용).
