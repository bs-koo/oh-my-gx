---
name: gx-visualize
description: GX 산출물의 요구사항 추적·진행 상태·변경 영향·서비스 구조·호출 순서를 근거가 연결된 한국어 HTML로 작성한다. '시각화 포함'·'구조를 그림으로 보여줘'처럼 시각화를 명시적으로 요청한 경우에만 사용한다.
argument-hint: <trace|progress|impact|service|sequence> [--input <path>] [--input-path <path>]... [--dev-dir <path>] [--output <path>] [--backend auto|archify|mermaid|static] [--project-root <path>] [--map-dir <path>] [--domain <name>] [--changed-since <ref>] [--labels <path>]
allowed-tools:
  - Read
  - Glob
  - Grep
  - Bash
---

# 구조·흐름 시각화

GX 작업 산출물을 근거가 추적되는 JSON IR과 한국어 HTML로 변환한다. 이 스킬은 사용자가 시각화를 명시적으로 요청했을 때만 실행하며, 설계·구현·리뷰·커밋 게이트를 대신하지 않는다.

## 호출 계약

```text
gx-visualize <trace|progress|impact|service|sequence> [--input <path>] [--input-path <path>]... [--dev-dir <path>] [--output <path>] [--backend auto|archify|mermaid|static] [--project-root <path>] [--map-dir <path>] [--domain <name>] [--changed-since <ref>] [--labels <path>]
```

- 기본 백엔드: `auto`
- 기본 출력: `<dev-dir>/visual/`(기본은 `.dev/{branch-slug}/visual/`)
- `--input`: 한 파일 또는 산출물 디렉터리. 생략하면 아래 입력 수집 계약을 적용한다.
- `--input-path`는 반복 가능하며 호출자가 이미 확인한 개별 산출물 경로를 전달한다. 이 옵션은 기본 수집을 제한하지 않는다. 파일마다 한 번씩 쓴다.
- `--dev-dir`: 현재 작업의 기록 디렉터리. 생략하면 Git은 `.dev/{브랜치명의 /를 -로 바꾼 값}/`, SVN은 `.dev/.active` 첫 줄의 작업 이름(없으면 `trunk`)으로 `.dev/{작업 이름}/`을 쓴다.
- `--output`: 프로젝트 안의 출력 디렉터리. 외부 경로를 쓰려면 사용자의 명시적 경로가 있어야 한다.
- `--project-root`: evidence 경로를 해석하고 가둘 명시적 프로젝트 루트. 검증기·렌더러에 항상 같은 `PROJECT_ROOT`를 전달한다.
- `--map-dir`: `service` 뷰의 출력 폴더. 기본값은 `.dev/architecture/`.
- `--domain`: `service` 뷰에서 그 도메인만 다시 그린다. 생략하면 전 도메인을 그린다.
- `--changed-since`: `service` 뷰에서 `<ref>`와 HEAD의 공통 조상 이후 새로 생기거나 바뀐 구조를 `[신규]`·`[변경]`으로 표시한다. 자세한 내용은 아래 "아키텍처 맵" 절을 읽는다.
- `--labels`: `service` 뷰의 한국어 라벨 파일. 스캔 라벨과 정확히 일치하는 항목만 바꾼다.
- 잘못된 view나 backend는 허용 목록을 보여 주고 렌더링 전에 실패한다.

명시 요청이 없으면 자동 실행하지 않는다. 직접 호출 외에 “시각화 포함”, “구조를 그림으로 보여줘”, “변경 영향도를 시각화해줘”도 명시 요청으로 본다.

## 하네스 적응

이 문서는 파일 읽기·검색·명령 실행이라는 기능으로 절차를 서술한다. 하네스의 도구 이름을 계약으로 고정하지 않는다.

- Codex에서는 설치된 [공통 실행 규약](../gx-work/references/codex-runtime.md)을 먼저 읽고, 이어서 이 스킬의 [Codex 적응 노트](references/codex-runtime.md)를 적용한다.
- 모든 번들 파일은 이 `SKILL.md` 또는 그 지시가 적힌 파일을 기준으로 한 상대경로로 찾는다. cwd, 개발 저장소 위치, 캐시 절대경로를 플러그인 루트로 간주하지 않는다.
- Windows에서는 Markdown·JSON을 UTF-8로 읽고 쓴다.

## 뷰 라우터

view가 없는 자연어 요청은 다음 키워드로 정규화한다.

- `변경 영향도` → `impact`
- `구조`·`전체 구조`·`아키텍처` → `service`; `서비스 관계` → `service`
- `작업 흐름` → `progress`; 그 밖의 `흐름`(`결제 흐름`·`호출 흐름`·`처리 흐름`) → `service`(기능 선택 화면에서 진입점별 흐름을 본다)
- `호출 순서` → `sequence`
- `진행` → `progress`; `상태` → `progress`
- `추적` → `trace`; `요구사항` → `trace`

일반적인 “시각화 포함”에 view 키워드가 없으면 함께 요청한 일로 고른다: `계획`·`설계` → `service`, `리뷰`·`변경 확인` → `impact`, `그 외` → `progress`. 작업 기록(`state.md`)에는 단계(phase) 값이 없으므로 단계로 고르지 않는다. 서로 다른 view를 가리키는 단서가 함께 있거나, `그 외`인데 현재 작업의 `state.md`가 없어 모호하면 사용자에게 view를 질문하고 답을 기다린다.

| view | 답할 질문 | 수집 그룹 | 지원 범위 |
|---|---|---|---|
| `trace` | 요구사항이 기능·데이터·테스트까지 연결됐는가? | `prd`, `design`, `DE-08`, `DE-13` | 1차 필수 |
| `progress` | 작업의 목표·현재 진행·검증 상태는 무엇인가? | `state`, `decisions`, `plan` | 1차 필수 |
| `impact` | 변경이 무엇을 추가·삭제·변경·이동했는가? | `diff`, `codemap`, `design` | 1차 필수 |
| `service` | 서비스·화면·API·테이블 관계는 무엇인가? | 코드 스캔(진입점 체인), 프로젝트 context | 1차 필수 |
| `sequence` | 명시된 요청의 호출 순서는 무엇인가? | `design`, 명시된 호출 근거 | 후속 범위 |

`sequence`는 후속 범위다. Archify sequence 스키마가 요구하는 `participants`·`messages` 변환기가 없어 Archify를 건너뛰고 mermaid → static으로 렌더한다.

입력 근거가 부족하면 런타임 관계를 상상해서 완성하지 말고 `missing_inputs`를 보고한다. 상세 파일 후보와 IR 변환 규칙은 [GX 산출물 매핑](references/gx-mapping.md)을, 코드 근거 기반 진입점 체인 추출 규칙은 [진입점 체인 추출 규칙](references/entrypoint-rules.md)을 읽는다.

## 입력 수집 계약

`service` 뷰는 이 수집을 쓰지 않는다 — 코드를 직접 스캔한다(아래 "아키텍처 맵" 절).

`collect_inputs(project_root, dev_dir, view) -> {"files": [...], "missing_inputs": [...]}`

1. `project_root`와 `dev_dir`를 실제 존재하는 디렉터리로 해석하고, 읽을 수 있는 프로젝트 내부 경로만 허용한다.
2. `--input`이 있으면 그 파일 또는 디렉터리 안에서 선택한 view의 후보만 수집한다. 없으면 `dev_dir`, 프로젝트 `context/`, 프로젝트 루트의 명시 산출물 순으로 찾는다. 반복 `--input-path`가 있으면 명시 경로와 기본 탐색 결과를 합친다. service는 이 수집 절차 대신 전체 코드 스캔과 용어집을 사용한다.
3. 같은 논리 산출물의 후보가 여러 개면 `dev_dir`의 현재 작업 산출물을 우선하고, 선택한 실제 경로만 `files`에 넣는다.
4. 존재하고 읽을 수 있는 일반 파일만 프로젝트 루트 상대경로로 기록한다. `files`와 `missing_inputs`를 정렬하고 중복을 제거한다.
5. 충족되지 않은 필수 논리 그룹만 매핑 표의 안정된 그룹명으로 `missing_inputs`에 넣는다. 보조 그룹은 넣지 않고, `A 또는 B` 필수 그룹은 후보가 하나라도 있으면 충족이다. 누락 입력을 추정하거나 조용히 채우지 않는다.

누락이 있어도 근거가 충분한 부분 뷰는 만들 수 있다. 다만 누락 항목을 최종 report와 receipt에 그대로 보존하고, 없는 산출물의 ID·상태·관계를 생성하지 않는다.

## 실행 절차

`trace`·`progress`·`impact`·`sequence` 뷰의 절차다. `service` 뷰는 아래 "아키텍처 맵" 절의 명령 하나로 끝난다.

1. view와 옵션을 검증하고 입력을 수집한다. `impact`인데 `diff` 후보가 없으면 수집 전에 diff 근거를 만든다. 기준은 사용자가 말한 브랜치, 현재 작업 `state.md`의 `base`, config `conventions.baseBranch` 순으로 정하고, 정할 수 없으면 사용자에게 묻는다. Git은 `git diff --no-ext-diff <기준>...HEAD`로 커밋된 변경을 출력 폴더의 `impact.diff.txt`에 저장한다. 커밋하지 않은 변경도 포함하라는 요청이면 `git merge-base <기준> HEAD`로 구한 공통 조상과 작업 트리를 `git diff --no-ext-diff <공통 조상>`으로 비교하고, 추적하지 않는 새 파일은 `git ls-files --others --exclude-standard` 목록을 함께 적는다. SVN은 `svn diff` 결과를 저장한다. 저장한 파일을 `diff` 그룹 입력으로 쓴다. 변경 노드의 evidence는 바뀐 소스 파일의 실제 줄을 우선하고, 삭제된 내용처럼 현재 파일에 없는 근거만 `impact.diff.txt`의 줄을 쓴다.
2. [IR 계약](references/ir-contract.md)에 맞춰 `{view}.json`을 만든다. 공식 ID와 한국어 표시명을 보존하고, 텍스트는 실제 파일·라인, XLSX/PDF는 실제 파일·locator를 쓴다.
3. `scripts/validate_ir.py {view}.json --project-root <PROJECT_ROOT>`로 IR을 검증한다. renderer API와 CLI에도 같은 `project_root`를 전달한다. 실패하면 성공 HTML을 만들거나 이전 HTML을 재사용하지 않는다.
4. 이 네 뷰는 Archify 적용 대상이 아니다. `auto`·`archify` 요청도 어댑터가 `not_applicable`을 기록하고 Mermaid → static 폴백으로 보낸다. 이를 위해 Archify를 따로 설치·탐지하지 않는다. service의 Archify 설치·검증 절차는 [선택 어댑터 계약](references/archify-adapter.md)을 따른다.
5. 렌더 명령은 `python scripts/render_archify.py <OUTPUT_DIR>/{view}.json <OUTPUT_DIR> --project-root <PROJECT_ROOT>`다(`<OUTPUT_DIR>`는 `--output` 또는 기본 출력 폴더). `--archify-command`는 생략한다. 이 어댑터는 view 적용 여부를 먼저 판단한다. 명시적 override는 테스트용이며 셸을 거치는 명령 문자열은 깨질 수 있다([선택 어댑터 계약](references/archify-adapter.md#archify-명령-계약)). 명시한 `mermaid`·`static`은 `python scripts/render_fallback.py <OUTPUT_DIR>/{view}.json <OUTPUT_DIR> --backend <mermaid|static> --project-root <PROJECT_ROOT>`로 렌더링한다.
6. HTML이 존재하고 비어 있지 않으며 IR·receipt의 view와 경로가 일치하는지 확인한다.
7. 아래 출력 계약으로 결과를 보고한다. 전체 예시는 [trace 요청 예시](examples/trace-request.md)를 참고한다.

## 아키텍처 맵 (`service` 뷰)

service를 선택했으면 일반 산출물 수집·실행 대신 `Read("references/service-map.md")`의 전체 스캔·명령 인자 매핑·도메인별 검증/렌더·최종 보고를 수행한다. 전체 프로젝트를 스캔하고, 현재 run-manifest와 validation_status로 판정한다. Archify 실패 시 Mermaid→static 폴백을 보존하고 실제 backend·capability·누락/진단을 보고한다. 실패·보존된 결과를 이번 성공으로 표현하지 않는다. 이 참조의 service 출력 계약을 사용하며 아래 런타임 사실 제약·실패 계약도 적용한다.

## 런타임 사실 제약

런타임 사실을 추론하지 않는다.

- 정적 파일명, 함수명, API 문자열만으로 실제 배포 토폴로지·호출 순서·운영 영향도를 단정하지 않는다.
- 설치 여부, 실행 파일 경로, 버전, 명령 성공 여부는 실제 probe 또는 실행 receipt로만 기록한다.
- 소스나 산출물이 “예정”, “추정”, “가정”으로 표시한 내용은 사실 노드로 승격하지 않는다. IR에 꼭 필요하면 위치를 가장하지 않고 `inferred` 근거로 분리한다.
- 운영 비밀·토큰·개인정보를 label, HTML, receipt에 복사하지 않는다.

## 출력과 영수증 계약

`service` 뷰는 위 "아키텍처 맵" 절의 보고를 쓴다. 아래는 나머지 뷰의 계약이다.

기본 파일명은 `{view}.json`, `{view}.html`, `{view}.receipt.json`이다. 최종 report는 다음 필드를 모두 반환한다.

- `view`: 요청한 view
- `backend`: 실제 HTML을 만든 `archify|mermaid|static`, 실패 시 마지막 시도
- `html_path`: 성공 또는 폴백 산출물 경로, 실패 시 `null`
- `ir_path`: JSON IR 경로
- `receipt_path`: 검증·백엔드 시도 영수증 경로
- `validation_status`: `verified|fallback|failed`
- `missing_inputs`: 정렬된 누락 논리 입력 목록

저수준 receipt의 `valid|fallback|not_applicable|failed`는 [GX 산출물 매핑](references/gx-mapping.md)의 영수증 상태 표대로 report의 `verified|fallback|failed`로 정규화한다. `backend`는 요청값이 아니라 실제 HTML 생성자다. `archify`가 아니면 표시 능력도 적는다. `mermaid`는 `assets/mermaid.min.js`를 확보했을 때만 그림을 그리고 아니면 소스만, `static`은 노드·관계 표만 보여 준다.

## 실패 계약

- 한 요청에서 개발·리뷰와 함께 시각화를 요청했는데 시각화만 실패하면 `visualization_status: failed`, 실패 이유, receipt 경로를 보고하되 그 개발·리뷰·커밋 작업은 실패시키지 않는다.
- 사용자가 “시각화만” 요청했거나 이 스킬을 직접 호출했다면 실패 이유, 누락 입력, 마지막 진단, 재실행 명령을 반환하고 시각화 호출 자체를 실패로 끝낸다. HTML 경로를 성공처럼 제시하지 않는다.
- 폴백 HTML이 검증되면 `fallback`으로 성공 산출물을 반환하되 Archify 성공이라고 표현하지 않는다.
- 모든 백엔드가 실패하면 stale HTML을 제거하고 `failed` receipt를 남긴다.
