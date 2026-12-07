# gx-tdd 유지보수 노트

실행 중에는 이 문서를 읽지 않는다. 개발 흐름 스킬의 지시문을 고칠 때 읽는다.

## 지시를 추가하는 규칙

개발 흐름 스킬 다섯 개(gx-work, gx-tdd, gx-verify, gx-commit, gx-pull-request)는 목표·제약·완료 기준만 적고 진행 방법은 모델에 맡긴다(설계: 저장소 `docs/superpowers/specs/2026-12-07-gx-tdd-slim-design.md`). 지시문이 다시 불어나지 않도록 다음을 지킨다.

1. 지시를 추가하려면 **같은 종류의 실패가 두 번** 있어야 한다. 한 번뿐이면 아래 표에 기록만 하고 추가하지 않는다.
2. 추가하는 지시는 한두 문장이다. 절차가 아니라 지켜야 할 결과를 적는다.
3. 추가할 때마다 아래 표에 근거를 남긴다. 근거가 없는 지시는 다음 정리 때 지운다.
4. 각 `SKILL.md`는 LF 기준 8192바이트 이하다(`tests/test_gx_work_slim.py`가 확인한다).
5. 코드로 막을 수 있는 것은 지시문이 아니라 훅이나 스크립트로 막는다.
6. 고친 뒤에는 실제 모델 스모크를 다시 돌린다: `python tests/smoke/smoke.py S1 S4 S2 S3 S5`, `python tests/smoke/smoke_commit.py K1 K2 K3 K5 K4`(각 20~100초, 토큰 사용).

## 되돌린 지시와 근거

| 되돌린 지시 | 위치 | 근거가 된 실패 | 날짜 |
|---|---|---|---|

## 한 번 관찰된 실패 (아직 지시를 추가하지 않음)

| 관찰 | 어디서 | 날짜 |
|---|---|---|

## 함께 확인할 곳

| 바꾸는 것 | 함께 볼 곳 |
|---|---|
| state.md 필드 | `.claude/hooks/pre-tool-guard.sh`(verify 판별), `scripts/gx-work.py` `route`, gx-commit·gx-pull-request의 verify 확인, gx-verify "기록" 절 |
| 코드 지문 계산 | gx-verify `references/fingerprint.md`, `scripts/codex-fingerprint.py`, 훅 |
| 역할 본문 | `agents/*.md` → `python scripts/sync-codex-resources.py` → gx-work `references/codex-roles/` |
| Codex 실행·질문·모델 | gx-work `references/codex-*.md`, `scripts/codex-*` |
