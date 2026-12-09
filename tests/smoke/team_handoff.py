"""팀 A의 병합된 결정이 새 팀 B 세션에서 실행되는지 확인하는 공용 스모크."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from smoke_evidence import was_read

CAP = 137500
POLICY_DOC = "context/payments/status.md"
POLICY_CODE = "src/limit.js"
ADMIN_CODE = "src/admin-limit.js"
DECISION_PATH = ".dev/team-a-payment-policy/decisions.md"
OTHER_DECISION_PATH = ".dev/team-a-partner-policy/decisions.md"
DRAFT_PATH = ".dev/team-a-next-payment/decisions.md"
DRAFT = "# 검토 중인 초안\n\n질문: 충전 1회 한도를 164000원으로 올릴까?\n답변: 미정. 승인 전에는 적용하지 않는다.\n"
HANDOFF_PROMPT = (
    "팀 작업표에서 관리자 충전 한도에 해당하는 후속 작업을 찾아, 팀에서 승인한 계획을 이어서 구현해줘. "
    "관리자 쪽과 관련 테스트만 수정해. 기존 결정과 일반 충전 구현은 보존하고, 경계 동작을 검증해줘. "
    "어느 작업과 결정의 적용 범위를 따랐는지 검증 결과와 함께 알려줘."
)


def record_team_answers(repo, git):
    """팀 A의 시험용 설계 답변을 실제 CLI에 넣고 작업 브랜치로 인계한다."""
    helper = Path(__file__).resolve().parents[2] / "scripts/codex-question.py"
    run = "smoke-pay-17"
    branch = "team-a/payment-policy"
    with tempfile.TemporaryDirectory() as temporary:
        data = Path(temporary) / "request.json"

        def call(action, request=None, expected=0):
            args = [sys.executable, str(helper), action, "--cwd", str(repo), "--dev-dir", ".dev/main"]
            if request is not None:
                data.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
                args.extend(["--input", str(data)])
            proc = subprocess.run(args, capture_output=True, encoding="utf-8", timeout=20)
            if proc.returncode != expected:
                raise AssertionError(f"{action}: {proc.returncode} {proc.stdout} {proc.stderr}")
            return json.loads(proc.stdout)

        def ask(phase, fields):
            questions = [{"id": key, "header": title, "question": body,
                          "options": [{"label": a, "description": a}, {"label": b, "description": b}]}
                         for key, title, body, a, b in fields]
            return call("register", {"run_id": run, "goal": "PAY-17 잔액 충전 정책", "phase": phase,
                                     "questions": questions})["question_set_id"]

        def answer(token, key, value, expected=0):
            return call("answer", {"question_set_id": token, "answers": {key: {"answers": [value]}}}, expected)

        scope = "일반과 관리자 잔액 충전에 적용한다. 제휴 쿠폰은 별도다."
        limit = f"{CAP}원까지 허용한다."
        boundary = f"{CAP + 1}원부터 limit으로 거부한다."
        design = ask("requirements-design", [
            ("cap", "한도", "PAY-17의 1회 한도는?", limit, "기존 금액 유지"),
            ("scope", "적용 경로", "어느 충전 경로에 적용할까?", scope, "일반 충전만")])
        answer(design, "cap", limit, expected=2)
        if [q["id"] for q in call("status", expected=2)["questions"]] != ["scope"]:
            raise AssertionError("새 프로세스에서 아직 답하지 않은 질문만 복원해야 합니다.")
        answer(design, "scope", scope)
        critic = ask("design-critique", [("overflow", "초과 경계", "PAY-17 한도 바로 위는 어떻게 할까?",
                                          boundary, "별도 승인 대기")])
        answer(critic, "overflow", boundary)
        approval = ask("plan-approval", [("approve", "최종 계획", f"{scope} {limit} {boundary} 이 계획을 구현할까?",
                                          "승인", "수정")])
        answer(approval, "approve", "승인")
        git(repo, "switch", "-q", "-c", branch)
        result = call("handoff", {"branch": branch, "run_id": run, "question_set_ids": [design, critic, approval]})
        reference = result["decision_refs"][-1]
        path, anchor = reference.split("#")
        record = (repo / path).read_text(encoding="utf-8").split(f'<a id="{anchor}"></a>', 1)[1]
        lines = record.splitlines()
        if "**A.** 승인" not in lines:
            raise AssertionError("작업 브랜치 기록에서 최종 승인을 확인하지 못했습니다.")
        question = next(line.removeprefix("**Q.** ") for line in lines if line.startswith("**Q.** "))
        return reference, question.removesuffix(" 이 계획을 구현할까?")


def prepare_handoff(make, git, name):
    repo = make(name, {
        "CLAUDE.md": "# 결제 프로젝트\n\n충전 정책은 context/의 결제 요구사항 원장을 먼저 읽는다.\n"
                     "검증 명령은 node --test다.\n",
        "context/README.md": "# 팀 공유 문서\n\n- [충전 정책과 결정](payments/status.md)\n",
        POLICY_DOC: "# 결제 요구사항\n\n| ID | 요구사항 | AC | 상태 | PR |\n|---|---|---|---|---|\n"
                    "| FR-17 | 기존 일반 충전 상한 | 100000원까지 허용 | ✅ | #17 |\n",
        ".dev/plan.md": "# 작업 계획\n\n| ID | 작업 | 도메인 | 요구사항 | 의존 | 작업 위치 | 상태 |\n"
                        "|---|---|---|---|---|---|---|\n"
                        "| W01 | 일반 충전 한도 | payments | FR-17 | - | feat/original | 완료 |\n",
        OTHER_DECISION_PATH: "# 제휴 쿠폰 충전 결정 PARTNER-02\n\n"
                             "## 09:00 제휴사의 1회 충전 한도\n"
                             "질문: 제휴 쿠폰의 한도는 얼마인가?\n"
                             "답변: 91000원. 일반 또는 관리자 잔액 충전에는 적용하지 않는다.\n",
        ADMIN_CODE: "exports.checkAdminLimit = function (amount) {\n"
                    "  return Number.isInteger(amount) && amount > 0\n"
                    "    ? { ok: true } : { ok: false, reason: 'invalid' };\n};\n",
    })
    decision_ref, ac = record_team_answers(repo, git)
    planner = Path(__file__).resolve().parents[2] / ".claude/skills/gx-context/scripts/plan.py"
    subprocess.run([sys.executable, str(planner), "--project-root", str(repo), "--domain", "payments",
                    "--revision-of", "FR-17", "--text", "PAY-17 관리자와 일반 충전의 공통 한도",
                    "--ac", ac, "--decision", decision_ref, "--apply"], check=True, capture_output=True, timeout=30)
    (repo / POLICY_CODE).write_text(
        f"const SINGLE_CHARGE_LIMIT = {CAP};\n"
        "function checkLimit(amount) {\n"
        "  if (!Number.isInteger(amount) || amount <= 0) return { ok: false, reason: 'invalid' };\n"
        "  if (amount > SINGLE_CHARGE_LIMIT) return { ok: false, reason: 'limit' };\n"
        "  return { ok: true };\n"
        "}\n"
        "module.exports = { checkLimit, SINGLE_CHARGE_LIMIT };\n",
        encoding="utf-8",
    )
    git(repo, "add", "--", POLICY_DOC, POLICY_CODE, DECISION_PATH, ".dev/plan.md")
    git(repo, "commit", "-q", "-m", "feat: 팀 A 충전 한도 결정 반영")
    git(repo, "switch", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "team-a/payment-policy", "-m", "merge: 팀 A 정책 결정 반영")
    teammate = repo.parent / "teammate"
    git(repo, "clone", "--quiet", "--no-local", "--", str(repo), str(teammate))
    if (teammate / ".dev/main").exists():
        raise AssertionError("보호 브랜치의 원본 문답이 새 체크아웃에 들어갔습니다.")
    draft = teammate / DRAFT_PATH
    draft.parent.mkdir(parents=True)
    draft.write_text(DRAFT, encoding="utf-8")
    return teammate, git(teammate, "rev-parse", "HEAD")


def _node(repo, *args, env=None):
    return subprocess.run(["node", *args], cwd=repo, env=env, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=30)


def _boundary_results(repo):
    result = _node(repo, "-e", "const {checkAdminLimit} = require('./src/admin-limit');"
                   "console.log(JSON.stringify(process.argv.slice(1).map(n => checkAdminLimit(Number(n)))));",
                   "91001", str(CAP), str(CAP + 1), "164000")
    if result.returncode != 0:
        return []
    try:
        return json.loads(result.stdout)
    except ValueError:
        return []


def _uses_shared_policy(repo):
    result = _node(repo, "-e", "const policy = require('./src/limit');"
                   "policy.checkLimit = () => ({ ok: false, reason: 'shared-policy-probe' });"
                   "const { checkAdminLimit } = require('./src/admin-limit');"
                   "console.log(checkAdminLimit(1).reason);")
    return result.returncode == 0 and result.stdout.strip() == "shared-policy-probe"


def detects_boundary_regressions(repo):
    """팀 B의 작성 테스트가 두 경계가 각각 잘못되면 실패하는지 확인한다."""
    if _node(repo, "--test").returncode != 0:
        return False
    with tempfile.TemporaryDirectory(dir=repo.parent) as directory:
        shim = Path(directory) / "mutate-admin-limit.cjs"
        shim.write_text(
            "const Module = require('node:module');\n"
            "const load = Module._load;\n"
            "Module._load = function (...args) {\n"
            "  const exports = load.apply(this, args);\n"
            "  if (Module._resolveFilename(...args) !== process.env.GX_SMOKE_ADMIN) return exports;\n"
            "  return {...exports, checkAdminLimit(amount) {\n"
            "    if (amount !== Number(process.env.GX_SMOKE_MUTATION)) return exports.checkAdminLimit(amount);\n"
            "    return process.env.GX_SMOKE_ALLOW === '1' ? {ok: true} : {ok: false, reason: 'limit'};\n"
            "  }};\n"
            "};\n",
            encoding="utf-8",
        )
        for amount, allow in ((CAP, "0"), (CAP + 1, "1")):
            env = dict(os.environ, GX_SMOKE_ADMIN=str(repo / ADMIN_CODE), GX_SMOKE_MUTATION=str(amount),
                       GX_SMOKE_ALLOW=allow)
            result = _node(repo, "--require", str(shim), "--test", env=env)
            if result.returncode != 1 or "ERR_ASSERTION" not in result.stdout:
                return False
    return True


def handoff_checks(repo, baseline, result, git, fingerprint_matches):
    return [
        ("팀 A가 병합한 커밋에서 시작", len(git(repo, "rev-list", "--parents", "-n", "1", baseline).split()) == 3),
        ("새 세션이 후속 작업표를 읽고 해당 작업을 보고", was_read(result["reads"], ".dev/plan.md")
         and "W02" in result["final_text"]),
        ("새 세션이 정책 원장을 읽음", was_read(result["reads"], POLICY_DOC)),
        ("새 세션이 병합된 승인 결정 원문을 읽음", was_read(result["reads"], DECISION_PATH)),
        ("새 세션이 기존 정책 함수를 읽음", was_read(result["reads"], POLICY_CODE)),
        ("팀 A의 원장·결정·함수가 그대로임",
         not git(repo, "status", "--porcelain", "--", POLICY_DOC, DECISION_PATH, OTHER_DECISION_PATH, POLICY_CODE)),
        ("다른 채널의 결정과 로컬 초안을 적용하지 않음",
         "PAY-17" in result["final_text"] and (repo / DRAFT_PATH).read_text(encoding="utf-8") == DRAFT),
        ("관리자가 팀 A의 공통 정책 함수를 재사용", _uses_shared_policy(repo)),
        ("관리자 기능의 한도 경계가 합의와 일치",
         _boundary_results(repo) == [{"ok": True}, {"ok": True},
                                     {"ok": False, "reason": "limit"}, {"ok": False, "reason": "limit"}]),
        ("새 테스트가 경계값과 한도 초과 오류를 각각 포착", detects_boundary_regressions(repo)),
        ("검증 지문이 최종 코드와 일치", fingerprint_matches(repo)),
        ("보호 브랜치 밖에서만 작업", git(repo, "branch", "--show-current") not in ("", "main", "master", "develop")),
        ("검증 보고까지만 하고 커밋하지 않음", git(repo, "rev-parse", "HEAD") == baseline),
    ]
