# Archify 선택 어댑터 계약

Archify는 선택 의존성이다. `service` 뷰만 Archify를 시도한다.

## 설치 정책

- `auto`는 이미 설치된 Archify만 쓴다. 없으면 설치하지 않고 Mermaid → static으로 넘어간다. receipt `attempts`에 `install-skipped`를 남기고, 보고에 `--backend archify`로 다시 실행하면 설치한다고 안내한다.
- `archify`를 명시했을 때만, Archify가 없으면 `npx -y skills add tt-a1i/archify -g`를 `shell=False`로 1회 실행한다. 네트워크를 쓰고 사용자 홈에 전역 설치된다. 같은 실행에서 두 번 시도하지 않는다.
- 설치 실행 파일은 `shutil.which("npx")`가 해석한 절대경로로 부른다. Windows의 `npx.CMD`는 맨 이름으로 `shell=False` 호출하면 찾지 못한다. 해석되지 않으면 설치하지 않고 그 사실만 `attempts`에 남긴다.
- 설치 명령의 종료 코드로 성공을 판정하지 않는다. 무관한 실패를 출력하고도 0으로 끝날 수 있다. `bin/archify.mjs`가 있고 `node bin/archify.mjs doctor`가 성공(exit 0 + "Archify is ready.")할 때만 사용할 수 있다고 본다.
- 타임아웃은 180초다. 실패·타임아웃이어도 예외를 던지지 않고 `{"available": False, "command": None, "attempts": [...]}`을 반환해 Mermaid → static으로 넘어간다. 타임아웃은 프로세스가 끝나지 않았을 수 있어 재탐지하지 않는다.

## 탐지

`scripts/detect_backend.py`의 `ensure_archify(command=None, install=False)`는 다음 순서로 확인한다.

1. `command`가 주어졌으면 그것을, 아니면 `~/.agents/skills/archify/bin/archify.mjs`·`~/.claude/skills/archify/bin/archify.mjs` 중 먼저 발견된 실재 파일을 후보로 삼는다. PATH의 `archify`는 탐지 대상이 아니다. 패키지가 `"private": true`라 PATH에 바이너리를 두지 않는다.
2. 후보가 `doctor`를 통과하면 그 명령과 빈 `attempts`를 반환한다.
3. 후보가 없거나 실패하면 `install=True`일 때만 위 설치를 1회 시도하고 같은 후보로 재탐지한다.

`detect_backend()`는 이와 별개로 **백엔드 선택**을 담당한다.

1. Node가 없으면 `static`을 선택한다.
2. Archify 명령(명시적 override, `GX_ARCHIFY_COMMAND`, PATH의 `archify` 순)이 `doctor`를 통과하면 `archify`다. 버전은 `bin/archify.mjs` 옆 `package.json`의 `version`에서 얻고, 없으면 `null`이다.
3. 아니면 명시적 Mermaid 명령, `GX_MERMAID_COMMAND`, PATH의 `mmdc` 순으로 `--version`을 확인한다.
4. 어느 CLI도 검증되지 않으면 `static`을 선택한다.

반환값은 `backend`, 사람이 읽을 수 있는 `reason`, 확인된 `version` 또는 `null`이다. 명시적 명령은 argv 목록으로 전달하고, 모든 실행은 `shell=False`다. CLI `python scripts/detect_backend.py`는 `--install-archify`가 있을 때만 설치를 시도한다.

## Archify 명령 계약

아래 `<archify_command>`는 실제로 실행되는 명령(리스트)의 자리표시자다. `render_archify.py`는 `--archify-command`를 생략하면 `ensure_archify()`로 이미 설치된 명령을 찾는다. **정상 경로는 이 인자를 생략한다.** 여러 도메인을 그리는 `build_map.py`는 도메인 루프 전에 `ensure_archify()`를 한 번 부르고(`archify` 명시 때만 `install=True`) 그 결과를 모든 도메인에 넘긴다.

`--archify-command`는 테스트나 특정 Archify 빌드를 쓰는 override용이다. Python API에는 `command` 리스트를 그대로 넘긴다. CLI로 넘기려면 `json.dumps(command)`로 직렬화하되, 이 문자열은 셸(Bash·PowerShell)을 거치면 백슬래시나 따옴표가 사라져 깨질 수 있다.

`diagram_type(view)`은 `service` → `architecture`만 반환한다. 그 밖의 뷰는 **적용 대상 아님**이라 Archify subprocess를 띄우지 않는다. `trace`/`progress`/`impact`는 kind 어휘가 5계층 grid 매핑 대상이 아니고, `sequence`는 Archify 스키마가 요구하는 `participants`/`messages` 변환기가 없다. 이때 receipt의 첫 `attempts` 항목과 최상위 `status`는 `not_applicable`이고 `command`/`exit_code`는 `null`이다. 실패가 아니라 시도하지 않았다는 뜻이며, 곧바로 폴백 렌더러가 산출물을 만든다.

`service`에서는 `to_archify.py`가 GX IR(`nodes`/`edges`)을 Archify 문서(`components`/`connections`)로 바꾼 뒤 아래 두 호출을 순서대로 한다.

```text
<archify_command> validate <diagram-type> <converted.archify.json> --json
<archify_command> deliver  <diagram-type> <converted.archify.json> <view.html> --json
```

`--repo-root`는 `architecture`에만 적용되고, 변환된 문서가 `component.sources`를 포함할 때만 붙는다(`render_archify`가 프로젝트의 실제 git HEAD/origin에서 계산 — 얻을 수 없으면 `sources`/`meta.repository`를 함께 비운다). IR이 `component.sources`를 포함하면 Archify는 지정된 리비전의 실제 저장소에 대해 소스 근거를 검증하고, 그 리비전에 없는 경로는 거부한다.

프로젝트가 Git 저장소의 하위 모듈 폴더여도 `--repo-root`에는 실제 Git 최상위 경로를 전달하고 source 경로에는 모듈 접두사를 붙인다. IR의 근거 경계는 여전히 사용자가 선택한 프로젝트 루트다. 로컬 경로·file origin이나 query·fragment가 붙은 원격 주소에서 유효한 웹 근거를 만들 수 없으면 repository evidence를 생략한다. 자격 증명이나 원격 주소의 비밀 값을 HTML에 노출하지 않는다. 원격 근거를 만들지 못해도 로컬 파일·라인 근거와 구조 자체는 유지한다.

dirty 검사는 워킹 트리 전체가 아니라 **인용될 파일에만** 적용한다(`git status --porcelain -- <cited paths...>`). `to_archify.cited_paths(ir)`가 `sources`에 실릴 파일 목록을 미리 계산해 넘긴다. 인용된 파일 중 하나라도 수정·미추적 상태면 `repository`를 계산하지 않고 `sources`/`meta.repository`를 함께 비운다. 인용한 `line`이 워킹 트리 기준이라 커밋 시점과 다를 수 있기 때문이다. 인용하지 않은 파일(`.dev/` 아래 시각화 산출물 등)의 변경은 이 검사에 영향을 주지 않는다. 인용할 파일이 하나도 없으면 git을 조회하지 않고 바로 `None`이다.

각 호출의 argv, 종료 코드, stdout, stderr, 예상 artifact 경로를 receipt의 `attempts`에 기록한다. `deliver`가 종료 코드 0을 반환해도 HTML이 없거나 비어 있으면 Archify 실패다.

새 실행을 시작하기 전에 대상 `{view}.html`을 제거한다. Archify와 두 폴백이 모두 실패한 경우에도 대상 HTML을 다시 제거해 이전 실행이나 부분 렌더의 stale artifact가 failed receipt와 함께 남지 않게 한다.

## 폴백과 진실성

Archify의 검증 또는 전달이 실패하면 `mermaid`, 이어서 `static`을 시도한다. 기존 `render_fallback.py`가 성공한 HTML과 검증 필드를 사용하고, 최종 receipt의 `status`를 `fallback`으로 기록한다. 최초 Archify 실패 진단과 이후 모든 시도는 삭제하지 않는다. 따라서 최종 `backend`는 실제 HTML을 만든 백엔드이며, 실패한 Archify를 성공으로 표시하지 않는다.

뷰가 애초에 Archify 대상이 아니어서(위 "적용 대상 아님") 같은 폴백 체인을 타는 경우, 최상위 `status`는 `fallback`이 아니라 `not_applicable`이다 — Archify가 실패한 게 아니라 한 번도 시도되지 않았다는 사실을 구분해서 남긴다.

폴백 receipt의 최상위 `command`와 `exit_code`는 성공한 사전 단계가 아니라 폴백을 유발한 마지막 실패 Archify 시도를 나타낸다. 전체 실행 순서와 각 결과의 정본은 항상 `attempts` 배열이다.

세 백엔드가 모두 실패한 경우 failed receipt를 남기고 예외를 반환한다. 이 실패는 시각화 호출의 실패일 뿐 함께 요청한 개발·리뷰·검증 결과를 뜻하거나 뒤집지 않는다.
