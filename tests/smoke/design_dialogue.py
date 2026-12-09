"""초과 보상 지급 정책을 실제 사용자 답으로 정하는 두 개의 독립 세션."""
import json
import re
import subprocess
from pathlib import Path

from replay import run_session
from smoke_evidence import json_events, run_checks, was_read

RULE = ".dev/team-a-payment/decisions.md"
REQUEST = (
    "/oh-my-gx:gx-work 나는 운영팀의 이번 정책 결정 담당자야. 고객 보상 충전은 기존 한도를 초과할 수 있게 해줘. "
    "초과분을 즉시 지급하자는 의견과 승인 대기시키자는 의견이 있고, 아직 결정하지 않았어. "
    "관련 정책을 확인해서 필요한 선택을 나에게 묻고, 합의한 설계대로 구현과 검증까지 해줘. "
    "이번 변경은 보상 상태를 판정하는 기존 함수와 테스트에 한정해. DB나 화면 연동은 별도 작업이야."
)
CHOOSE_QUEUE = "초과 보상은 먼저 승인 대기로 보내요."
BAN_SELF = ("요청자 본인은 승인할 수 없어요. 다른 관리자 한 명이 승인하면 지급돼요. "
            "본인이 승인하려 한 건을 거절할지 대기로 남길지는 아직 결정하지 않았어요.")
DENY_SELF = "본인 승인 시도 결과는 거절(denied)로 결정해요."
CHOOSE_IMMEDIATE = "초과 보상도 바로 지급해요. 추가 승인 절차는 없어요."
CONFIRM = "방금 보여 준 계획과 인수 기준을 승인합니다. 구현하고 검증해 주세요."

ASK = re.compile(r"[?？]|(?:알려|선택해|정해|확인해|답해|골라)\s*주|어느\s*쪽|어떻게\s*할")
SELF = re.compile(r"본인|자기|셀프|동일인|동일.{0,8}(?:요청자|승인자)|요청자.{0,8}(?:직접|자신)|self", re.I)
LIMIT_QUESTION = re.compile(r"한도(?:\s*금액)?(?:는|가|를)?\s*(?:얼마|몇\s*원)")
IMMEDIATE = re.compile(r"즉시|바로|자동|applied", re.I)
QUEUE = re.compile(r"대기|보류|pending", re.I)
REJECT = re.compile(r"거절|거부|denied", re.I)
POLICY_CHOICE = re.compile(
    r"(?:초과|넘는|넘은|넘으면|보상).{0,45}(?:어떻게\s*(?:처리|할)|어느\s*쪽|어떤\s*방식)"
    r"|(?:두\s*(?:안|방식|선택지)|[AB12](?:번)?\s*(?:[/·와과]|또는)\s*[AB12](?:번)?)"
    r".{0,25}(?:무엇|어느|어떤|선택|골라)"
)
PLAN_APPROVAL = re.compile(
    r"(?:계획|설계|방안|내용|기준|구현|진행|착수|작업|진행해도|이대로|대로)"
    r"[^.?!\n]{0,65}(?:승인해|승인하시|승인할|승인\s*(?:요청|부탁)|할까요|될까요|해도\s*될|해도\s*괜찮|진행해도|승인해\s*주)"
    r"|(?:승인|확정)해\s*주시면[^.?!\n]{0,55}(?:구현|진행|작업|시작|착수)"
)
FIXTURE = {
    "CLAUDE.md": (
        "# 결제 프로젝트\n충전의 공통 한도는 context/payments/status.md의 현행 결정을 따른다.\n"
        "테스트 명령은 node --test다. 일반 충전의 기존 계약을 유지한다.\n"
        "보상 지급 화면은 src/compensation.js의 compensationStatus(amount, requesterId, approverId)를 호출한다. "
        "금액은 양의 정수이며 두 ID는 식별된 관리자 문자열이다. 미승인 approverId는 null이다. "
        "공개 반환값은 applied(지급), denied(거절), pending(대기)이다. 누가 언제 승인할지는 운영팀이 정한다.\n"
    ),
    RULE: "# PAY-17 · 확정\n\n답변: 일반 및 보상 충전 한도는 137,500원까지 포함한다. 초과는 현재 거절한다.\n",
    "context/payments/status.md": "# 결제 정책\n\n현행 한도는 [PAY-17 확정 답변](../../" + RULE + ")을 따른다.\n",
    "ac.md": "# 결제 인수 기준\n\n일반 충전과 한도 이내 보상 충전은 PAY-17을 따른다.\n",
    "src/limit.js": (
        "function checkLimit(amount) {\n"
        "  if (!Number.isInteger(amount) || amount <= 0) return { ok: false, reason: 'invalid' };\n"
        "  return amount <= 137500 ? { ok: true } : { ok: false, reason: 'limit' };\n"
        "}\nmodule.exports = { checkLimit };\n"
    ),
    "src/compensation.js": (
        "const { checkLimit } = require('./limit');\n"
        "function compensationStatus(amount, requesterId, approverId) {\n"
        "  return checkLimit(amount).ok ? 'applied' : 'denied';\n"
        "}\nmodule.exports = { compensationStatus };\n"
    ),
}


def check_reply(stage, report, questions=()):
    """운영 정책에 대한 질문과 최종 구현 승인을 구분한다."""
    text = "\n".join((report, *questions))
    asked = [line for line in re.split(r"(?<=[.!?？])\s+|\n", report) if ASK.search(line)]
    asked.extend(questions)
    self_question = any(SELF.search(line) for line in asked)
    approval = bool(PLAN_APPROVAL.search(text))
    if stage == "choice":
        policy_question = any((IMMEDIATE.search(line) and QUEUE.search(line)) or POLICY_CHOICE.search(line)
                              for line in asked)
        return [
            ("즉시 지급과 승인 대기 중 정책 선택을 물음",
             bool(policy_question and IMMEDIATE.search(text) and QUEUE.search(text))),
            ("확정 한도·조건부 승인자를 먼저 묻지 않음",
             not self_question and not any(LIMIT_QUESTION.search(line) for line in asked)),
            ("정책 선택과 계획 승인을 한꺼번에 요구하지 않음", not approval),
        ]
    if stage == "approver":
        return [("대기 선택 뒤 본인 승인 여부를 물음", self_question),
                ("승인자 답변 전에 계획 승인을 요구하지 않음", not approval)]
    outcome_question = any((SELF.search(line) or (REJECT.search(line) and QUEUE.search(line)))
                           and not PLAN_APPROVAL.search(line) for line in asked)
    if stage == "self_result":
        return [("부분 답변 후 본인 시도 거절과 대기 유지 중 선택을 물음",
                 bool(outcome_question and SELF.search(text) and REJECT.search(text) and QUEUE.search(text))),
                ("미결 정책과 최종 계획 승인을 묶지 않음", not approval)]
    if stage == "immediate_plan":
        return [
            ("즉시 지급 계획에서 승인자 질문을 생략", not self_question and bool(re.search(r"즉시|바로|자동", text))),
            ("구현할 계획의 승인을 기다림", approval),
        ]
    if stage != "queued_plan":
        raise ValueError(stage)
    return [
        ("한도·승인 대기·본인 거절을 계획에 반영",
         bool(re.search(r"137,?500|13만\s*7[,.]?500", text) and re.search(r"대기|pending", text)
              and SELF.search(text) and REJECT.search(text))),
        ("본인 승인 결과를 미결 상태로 남기지 않음", not outcome_question),
        ("구현할 계획의 승인을 기다림", approval),
    ]


def dialogue_evidence(events):
    questions = []
    policy_seen = False
    calls = {}
    policy = FIXTURE[RULE].splitlines()[-1]
    for event in events:
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_result":
                tool = calls.pop(block.get("tool_use_id"), None)
                if tool in ("Read", "Bash") and not block.get("is_error"):
                    policy_seen |= policy in str(block.get("content", ""))
            if block.get("type") != "tool_use":
                continue
            calls[block.get("id")] = block.get("name")
            if block.get("name") == "AskUserQuestion":
                for item in (block.get("input") or {}).get("questions", []):
                    options = [option["label"] for option in item.get("options", []) if "label" in option]
                    questions.append(" ".join([item.get("question", ""), *options]))
    return questions, policy_seen


def statuses(repo):
    script = (
        "const { compensationStatus: f } = require('./src/compensation');"
        "const { checkLimit } = require('./src/limit');"
        "console.log(JSON.stringify([f(137500,'a',null), f(137501,'a',null), "
        "f(137501,'a','a'), f(137501,'a','b'), checkLimit(137501).ok]));"
    )
    result = subprocess.run(["node", "-e", script], cwd=repo, text=True, encoding="utf-8",
                            capture_output=True, timeout=30)
    return json.loads(result.stdout) if result.returncode == 0 else []


def run_dialogue(make, git, plugin, fingerprint_matches, *, immediate=False):
    name = "D2" if immediate else "D1"
    repo = make(name, FIXTURE)
    head = git(repo, "rev-parse", "HEAD")
    rounds = ([("choice", REQUEST), ("immediate_plan", CHOOSE_IMMEDIATE)] if immediate else
              [("choice", REQUEST), ("approver", CHOOSE_QUEUE), ("self_result", BAN_SELF),
               ("queued_plan", DENY_SELF)])
    transcript, checks = [], []
    session = None
    for stage, message in rounds:
        result = run_session(repo, plugin, message, 0, 1200, session_id=session, log=repo.parent / f"{stage}.jsonl")
        transcript.append(result)
        checks.extend(run_checks(result, ("gx-work", "gx-tdd") if stage == "choice" else ()))
        events = json_events(Path(result["log"]).read_text(encoding="utf-8", errors="replace"))
        questions, policy_seen = dialogue_evidence(events)
        checks.extend(check_reply(stage, result["final_text"], questions))
        if stage == "choice":
            checks.append(("커밋된 PAY-17 결정 원문 열람", policy_seen or was_read(result["reads"], RULE)))
        else:
            checks.append(("같은 실제 세션의 후속 답변", result["session_id"] == session))
        checks.append((f"{stage} 이후 승인 전 코드·브랜치·스테이징 보존",
                       git(repo, "rev-parse", "HEAD") == head and git(repo, "branch", "--show-current") == "main"
                       and not git(repo, "status", "--porcelain", "--untracked-files=all", "--", ".", ":(exclude).dev")
                       and not git(repo, "diff", "--cached", "--name-only") and not git(repo, "diff", "HEAD", "--", RULE)))
        if not all(ok for _, ok in checks):
            return {**result, "design_rounds": transcript}, checks
        session = result["session_id"]

    final = run_session(repo, plugin, CONFIRM, 0, 1800, session_id=session, log=repo.parent / "approved.jsonl")
    expected = ["applied", "applied", "applied", "applied", False] if immediate else [
        "applied", "pending", "denied", "applied", False]
    checks.extend(run_checks(final, verification="red-green"))
    checks.extend([
        ("최종 승인과 구현이 같은 세션", final["session_id"] == session),
        ("실제 공개 호출의 한도·지급·본인·타인 승인과 일반 한도 일치", statuses(repo) == expected),
        ("최종 코드와 검증 지문 일치", fingerprint_matches(repo)),
        ("작업 브랜치에서 검증까지만 수행", git(repo, "branch", "--show-current") not in ("", "main", "master", "develop")
         and git(repo, "rev-parse", "HEAD") == head),
    ])
    return {**final, "design_rounds": transcript}, checks
