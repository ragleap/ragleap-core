"""AI court run loop, first slice (issues #2277 and #2287, docs/court-run.md). The system is given a problem, not a list of claims:
`think` writes the questions, `answer` proposes a claim for each, the proof gate decides, and what was refused goes back to both for the next round.
`think` and `answer` are functions passed in; nothing here calls a model or the network.
With a `registry`, the team comes from `registry.plan` and every agent has to pass the control rods before its question is worked on.
With `criticise` and `defend`, each checked claim is cross-examined once; a question left open keeps the run from closing.
With `ladder` (a strategy registry), a run that makes no progress picks a strategy when the log shows that it is stuck.
With `imagine`, a run that cannot decide asks for new hypotheses, which stay unverified. With `report`, the plain-language report is returned.
With `bench`, at least three judge functions vote on a closed run, and `proof.admit_verdict` decides whether the verdict is recorded."""
from collections import Counter
from datetime import datetime, timezone

from core.court import critic_proposals, crossexam, hypothesis_proposals, ledger, package_flow, proof, prooflog, rods, strategies
from core.court import tokens as tokens_
from core.court import registry as teams

MAX_ROUNDS = 10
MAX_QUESTIONS = 20
MAX_TEXT = 400
PACKAGE = "run"
MIN_BENCH, MAX_BENCH = proof.MIN_BENCH, 9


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


class _Team:
    """The planned agents of one run. An agent stays live until its claim passes, so the rods limit how many open questions are worked on."""

    def __init__(self, case_id, registry, templates, limits, tokens):
        self.case_id, self.registry, self.limits, self.tokens = case_id, registry, limits, tokens
        self.roles = {name: t["role"] for name, t in templates.items()}
        self.planned, self.owner, self.admitted = {}, {}, set()

    def plan(self, items):
        """Plan the new questions. Returns {question id: reason} for those that got no agent."""
        claims = [{"id": i["id"], "question": i["question"], "fields": i.get("fields", []), "tags": i.get("tags", []),
                   "evidence_types": i.get("evidence_types", []), "inputs": i.get("inputs", [])} for i in items]
        made = teams.plan({"id": self.case_id, "tokens": self.tokens, "claims": claims}, self.registry)
        if not made["ok"]:
            return {i["id"]: ["no_plan: " + made["error"]] for i in items}
        for entry in made["plan"]["agents"]:
            self.planned.setdefault(entry["agent"], entry)
        for qid in sorted((i["id"] for i in items), key=len, reverse=True):
            mine = [a for a in self.planned if a.startswith(qid + ".") and a not in self.owner.values()]
            if mine:
                self.owner[qid] = mine[0]
        return {i["id"]: ["no_agent"] for i in items if i["id"] not in self.owner}

    def admit(self, name):
        """None when the agent may work, else the reasons. A planned leader is admitted before its member."""
        if name in self.admitted:
            return None
        entry = self.planned[name]
        if entry["parent"] != rods.ORCHESTRATOR:
            refused = self.admit(entry["parent"])
            if refused:
                return refused
        records, request = _records(self.case_id), teams.spawn_request(entry)
        if records is None:
            return ["unreadable_case"]
        got = rods.admit_spawn(records, request, self.limits, self.roles, datetime.now(timezone.utc))
        if not got["ok"]:
            codes = got.get("codes") or [got["error"]]
            payload = rods.refusal_payload(request, codes)
            if payload["ok"]:
                prooflog.append(self.case_id, "refusal", "orchestrator", payload["payload"])
            return ["refused: " + c for c in codes]
        written = prooflog.append(self.case_id, "spawn", "orchestrator", rods.spawn_payload(request)["payload"])
        if not written["ok"]:
            return [written["error"]]
        self.admitted.add(name)
        return None

    def done(self, name):
        prooflog.append(self.case_id, "note", "orchestrator", {"done": name})

    def finish(self):
        for name in sorted(self.admitted):
            self.done(name)


def _write(case_id, entries):
    for e in entries:
        got = prooflog.append(case_id, e["kind"], e["agent"], e["payload"], e["tokens"])
        if not got["ok"]:
            return got
    return None


def _next_way(case_id, ladder, registered, limits):
    records = _records(case_id)
    if records is None:
        return {"ok": False, "error": "unreadable_case"}
    got = strategies.next_strategy(records, ladder, registered, limits)
    failed = _write(case_id, got.get("entries", []))
    if failed:
        return failed
    if got["ok"] and got["outcome"] == "chosen":
        chosen = got["strategy"]
        got = dict(got, strategy=chosen["id"] if isinstance(chosen, dict) else chosen)
    return got


def _cross_examine(case_id, claims, criticise, defend):
    """One round: the critic proposes questions on each claim, the claim's agent answers, then the round is closed.
    `claims` are the ledger rows. Returns None, or the error that stopped it."""
    listed = ledger.list_evidence(case_id, include_content=True)
    records = _records(case_id)
    if not listed["ok"] or records is None:
        return {"ok": False, "error": "unreadable_case"}
    items = listed["evidence"]
    bounds = {e["ref"]: {"sha256": e["sha256"], "bounds": None} for e in items}
    opened = crossexam.next_round(records, 1)
    if not opened["ok"]:
        return opened
    failed = _write(case_id, opened["entries"])
    for claim in claims:
        if failed:
            return failed
        records = _records(case_id)
        if records is None:
            return {"ok": False, "error": "unreadable_case"}
        proposed = _call(criticise, claim["text"], [dict(e) for e in items])
        if not isinstance(proposed, list):
            return {"ok": False, "error": "critic_failed"}              # silence from a broken critic must not look like approval
        proposed = [dict(q, claim=claim["ref"]) if isinstance(q, dict) else q for q in proposed[:critic_proposals.MAX_BATCH]]
        got = critic_proposals.accept_questions(records, claims, bounds, proposed, case=case_id, seq=len(records) + 1, critic="critic",
                                                role="critic", to=claim["agent"], limit=len(proposed))
        if not got["ok"]:
            return got
        failed = _write(case_id, got["entries"])
        for accepted in got["accepted"]:
            if failed:
                return failed
            reply = _call(defend, proposed[accepted["index"]]["text"], claim["text"], [dict(e) for e in items])
            if not isinstance(reply, dict):
                continue
            forms = {k: reply[k] for k in ("citation", "calculation", "admission", "text") if k in reply}
            records = _records(case_id)
            if records is None:
                return {"ok": False, "error": "unreadable_case"}
            given = crossexam.answer(records, bounds, question=accepted["question"], agent=claim["agent"], role="advocate", **forms)
            if given["ok"]:
                failed = _write(case_id, given["entries"])
    records = _records(case_id)
    if failed or records is None:
        return failed or {"ok": False, "error": "unreadable_case"}
    closed = crossexam.expire(records)
    return _write(case_id, closed["entries"]) if closed["ok"] else closed


def run_case(case_id, problem, think, answer, rounds=3, registry=None, limits=None, tokens=60_000, criticise=None, defend=None, ladder=None,
             registered=None, imagine=None, report=False, bench=None):
    """`think(problem, evidence, feedback)` gives a list of {"id", "question"}. `answer(question, evidence, reasons)` gives
    {"text", "evidence", "quotes", "calculations"}, or {"missing": text} when it cannot. `feedback` maps a question id to why it is open.
    Returns {"ok": True, "state": "closed" | "cannot decide", "claims", "open", "rounds"}. A round that changes nothing ends the run."""
    if not (_text(problem) and callable(think) and callable(answer) and type(rounds) is int and 0 < rounds <= MAX_ROUNDS
            and (criticise is None and defend is None or callable(criticise) and callable(defend))):
        return {"ok": False, "error": "bad_request"}
    if not (imagine is None or callable(imagine)) or type(report) is not bool or not (
            bench is None or type(bench) is list and MIN_BENCH <= len(bench) <= MAX_BENCH and all(map(callable, bench))):
        return {"ok": False, "error": "bad_request"}
    team = None
    if registry is not None:
        checked, lim = teams.validate_registry(registry), limits if limits is not None else rods.limits()["limits"]
        if not checked["ok"]:
            return checked
        team = _Team(case_id, registry, checked["registry"]["templates"], lim, tokens)
    if ladder is not None:
        if team is None:
            return {"ok": False, "error": "ladder_needs_registry"}       # the stuck signals are about agents
        checked = strategies.validate_registry(ladder)
        if not checked["ok"]:
            return checked
    chosen = []
    listed = ledger.list_evidence(case_id, include_content=True)
    if not listed["ok"]:
        return listed
    evidence = listed["evidence"]
    questions, claims, reasons, done, last = {}, {}, {}, 0, None
    for number in range(1, rounds + 1):
        proposed = _call(think, problem, [dict(e) for e in evidence], dict(reasons))
        added, items = [], []
        for item in proposed if isinstance(proposed, list) else []:
            if (isinstance(item, dict) and _text(item.get("id")) and _text(item.get("question"))
                    and item["id"] not in questions and len(questions) < MAX_QUESTIONS):
                questions[item["id"]] = item["question"]
                added.append(item["id"])
                items.append(item)
        if team and items:
            reasons.update(team.plan(items))
        noted = prooflog.append(case_id, "note", "orchestrator", {"run": "think", "round": number, "added": added})
        if not noted["ok"]:
            return noted
        done = number
        for qid, question in questions.items():
            if qid in claims:
                continue
            agent = "advocate"
            if team:
                agent = team.owner.get(qid)
                if agent is None:
                    continue
                refused = team.admit(agent)
                if refused:
                    reasons[qid] = refused
                    continue
            got = _call(answer, question, [dict(e) for e in evidence], list(reasons.get(qid, [])))
            if not isinstance(got, dict) or not _text(got.get("text")):
                need = got.get("missing") if isinstance(got, dict) else None
                reasons[qid] = ["missing: " + need.strip()] if _text(need) else ["no_answer"]
                continue
            result = proof.admit_claim(case_id, got["text"], got.get("evidence", []), got.get("calculations", []), got.get("quotes", []),
                                       agent=agent)
            logged = prooflog.log_gate_result(case_id, agent, result["ref"] if result["ok"] else qid[:100], result)
            if not logged["ok"]:
                return logged
            if result["ok"]:
                claims[qid] = result["ref"]
                reasons.pop(qid, None)
                if team:
                    team.done(agent)
            else:
                reasons[qid] = [str(v.get("code")) for v in result.get("violations", [])] or [str(result.get("error"))]
        state = (len(questions), len(claims), repr(sorted(reasons.items())))
        if questions and len(claims) == len(questions) and not added:
            break
        if ladder is not None:
            if state == last and number < rounds:
                step = _next_way(case_id, ladder, registered or {}, team.limits)
                if not step["ok"] or step["outcome"] == "exhausted":
                    break
                if step["outcome"] == "chosen":
                    chosen.append(step["strategy"])
                    for qid in questions:
                        if qid not in claims:
                            reasons[qid] = reasons.get(qid, []) + ["strategy: " + step["strategy"]]
        elif state == last:
            break
        last = state
    if team:
        team.finish()
    out = _finish(case_id, questions, claims, reasons, done, criticise, defend)
    if ladder is not None and out["ok"]:
        out["strategies"] = chosen
    if imagine and out["ok"] and out["state"] == "cannot decide":
        failed = _hypotheses(case_id, problem, questions, evidence, imagine, out)
        if failed:
            return failed
    if bench and out["ok"]:
        failed = _judge(case_id, problem, bench, out)
        if failed:
            return failed
    if report and out["ok"]:
        made = prooflog.report(case_id)
        if not made["ok"]:
            return made
        out["report"] = made["text"]
    return out


def _judge(case_id, problem, bench, out):
    """A run that is not closed is "cannot decide" without asking. A judge is only a name here: nothing proves that the judges are independent."""
    out["verdict"] = "cannot decide"
    if out["state"] != "closed":
        return None
    listed = ledger.list_claims(case_id)
    if not listed["ok"]:
        return listed
    claims = [{"ref": c["ref"], "text": c["text"]} for c in listed["claims"] if c["ref"] in out["claims"]]
    votes = []
    for number, judge in enumerate(bench, 1):
        word = _call(judge, problem, [dict(c) for c in claims])
        votes.append({"judge": "judge%d" % number, "verdict": word if isinstance(word, str) and word in tokens_.VERDICTS else "cannot decide"})
    word, count = Counter(v["verdict"] for v in votes).most_common(1)[0]
    if count * 2 <= len(votes):
        return None                                                      # no majority: nothing is put to the gate
    result = proof.admit_verdict(case_id, word, votes=votes, bench_size=len(votes), basis=out["claims"])
    if not result["ok"] and "violations" not in result:
        return result
    logged = prooflog.log_gate_result(case_id, "bench", "verdict", result)
    if not logged["ok"]:
        return logged
    if result["ok"]:
        out["verdict"] = word
    else:
        out["verdict_refused"] = [str(v.get("code")) for v in result["violations"]]
    return None


def _hypotheses(case_id, problem, questions, evidence, imagine, out):
    """Ask for ideas that are not among the questions. They are logged and returned as hypotheses; no gate reads them."""
    proposed = _call(imagine, problem, [dict(e) for e in evidence], [dict(o) for o in out["open"]])
    checked = hypothesis_proposals.validate_proposals(proposed, list(questions.values()))
    out["hypotheses"] = checked["proposals"] if checked["ok"] else []
    if not checked["ok"]:
        out["hypotheses_refused"] = checked["error"]
    for item in out["hypotheses"]:
        noted = prooflog.append(case_id, "note", "orchestrator", {"run": "hypothesis", "item": item})
        if not noted["ok"]:
            return noted
    return None


def _finish(case_id, questions, claims, reasons, rounds, criticise, defend):
    open_ = [{"id": q, "question": text, "why": reasons.get(q, ["no_answer"])} for q, text in questions.items() if q not in claims]
    refs = list(claims.values())
    closed = False
    if refs and not open_:
        noted = prooflog.append(case_id, "note", "orchestrator", {"package": PACKAGE, "conclusion": "every question has a checked claim", "basis": refs})
        if not noted["ok"]:
            return noted
        if criticise:
            rows = ledger.list_claims(case_id)
            if not rows["ok"]:
                return rows
            failed = _cross_examine(case_id, [c for c in rows["claims"] if c["ref"] in refs], criticise, defend)
            if failed:
                return failed
        listed, records = ledger.list_claims(case_id), _records(case_id)
        if not listed["ok"] or records is None:
            return {"ok": False, "error": "unreadable_case"}
        checked = package_flow.package_closure({"id": PACKAGE, "claims": refs}, listed["claims"], records)
        if not checked["ok"]:
            return checked
        closed = checked["closed"]
        open_ = [{"id": r["claim"], "question": "", "why": [r["code"]]} for r in checked["reasons"]]
    return {"ok": True, "state": "closed" if closed else "cannot decide", "claims": refs, "open": open_, "rounds": rounds}
