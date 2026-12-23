"""AI court run loop, first slice (issues #2277 and #2287, docs/court-run.md). The system is given a problem, not a list of claims:
`think` writes the questions, `answer` proposes a claim for each, the proof gate decides, and what was refused goes back to both for the next round.
`think` and `answer` are functions passed in; nothing here calls a model or the network."""
from core.court import ledger, package_flow, proof, prooflog

MAX_ROUNDS = 10
MAX_QUESTIONS = 20
MAX_TEXT = 400
PACKAGE = "run"


def _text(value):
    return isinstance(value, str) and 0 < len(value.strip()) <= MAX_TEXT


def _records(case_id):
    out, after = [], 0
    while True:
        page = prooflog.read(case_id, after=after)
        if not page["ok"] or not page["records"]:
            return out if page["ok"] else None
        out += page["records"]
        after = page["records"][-1]["seq"]


def _call(function, *args):
    try:
        return function(*args)
    except Exception:
        return None


def run_case(case_id, problem, think, answer, rounds=3):
    """`think(problem, evidence, feedback)` gives a list of {"id", "question"}. `answer(question, evidence, reasons)` gives
    {"text", "evidence", "quotes", "calculations"}, or {"missing": text} when it cannot. `feedback` maps a question id to why it is open.
    Returns {"ok": True, "state": "closed" | "cannot decide", "claims", "open", "rounds"}. A round that changes nothing ends the run."""
    if not (_text(problem) and callable(think) and callable(answer) and type(rounds) is int and 0 < rounds <= MAX_ROUNDS):
        return {"ok": False, "error": "bad_request"}
    listed = ledger.list_evidence(case_id, include_content=True)
    if not listed["ok"]:
        return listed
    evidence = listed["evidence"]
    questions, claims, reasons, done, last = {}, {}, {}, 0, None
    for number in range(1, rounds + 1):
        proposed = _call(think, problem, [dict(e) for e in evidence], dict(reasons))
        added = []
        for item in proposed if isinstance(proposed, list) else []:
            if (isinstance(item, dict) and _text(item.get("id")) and _text(item.get("question"))
                    and item["id"] not in questions and len(questions) < MAX_QUESTIONS):
                questions[item["id"]] = item["question"]
                added.append(item["id"])
        noted = prooflog.append(case_id, "note", "orchestrator", {"run": "think", "round": number, "added": added})
        if not noted["ok"]:
            return noted
        done = number
        for qid, question in questions.items():
            if qid in claims:
                continue
            got = _call(answer, question, [dict(e) for e in evidence], list(reasons.get(qid, [])))
            if not isinstance(got, dict) or not _text(got.get("text")):
                need = got.get("missing") if isinstance(got, dict) else None
                reasons[qid] = ["missing: " + need.strip()] if _text(need) else ["no_answer"]
                continue
            result = proof.admit_claim(case_id, got["text"], got.get("evidence", []), got.get("calculations", []), got.get("quotes", []),
                                       agent="advocate")
            logged = prooflog.log_gate_result(case_id, "advocate", result["ref"] if result["ok"] else qid[:100], result)
            if not logged["ok"]:
                return logged
            if result["ok"]:
                claims[qid] = result["ref"]
                reasons.pop(qid, None)
            else:
                reasons[qid] = [str(v.get("code")) for v in result.get("violations", [])] or [str(result.get("error"))]
        state = (len(questions), len(claims), repr(sorted(reasons.items())))
        if (questions and len(claims) == len(questions) and not added) or state == last:
            break
        last = state
    return _finish(case_id, questions, claims, reasons, done)


def _finish(case_id, questions, claims, reasons, rounds):
    open_ = [{"id": q, "question": text, "why": reasons.get(q, ["no_answer"])} for q, text in questions.items() if q not in claims]
    refs = list(claims.values())
    closed = False
    if refs and not open_:
        noted = prooflog.append(case_id, "note", "orchestrator", {"package": PACKAGE, "conclusion": "every question has a checked claim", "basis": refs})
        if not noted["ok"]:
            return noted
        listed, records = ledger.list_claims(case_id), _records(case_id)
        if not listed["ok"] or records is None:
            return {"ok": False, "error": "unreadable_case"}
        checked = package_flow.package_closure({"id": PACKAGE, "claims": refs}, listed["claims"], records)
        if not checked["ok"]:
            return checked
        closed = checked["closed"]
        open_ = [{"id": r["claim"], "question": "", "why": [r["code"]]} for r in checked["reasons"]]
    return {"ok": True, "state": "closed" if closed else "cannot decide", "claims": refs, "open": open_, "rounds": rounds}
