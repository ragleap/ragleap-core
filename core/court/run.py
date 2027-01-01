"""AI court run loop, first slice (issues #2277 and #2287, docs/court-run.md). The system is given a problem, not a list of claims:
`think` writes the questions, `answer` proposes a claim for each, the proof gate decides, and what was refused goes back to both for the next round.
`think` and `answer` are functions passed in; nothing here calls a model or the network.
With a `registry`, the team comes from `registry.plan` and every agent has to pass the control rods before its question is worked on.
With `criticise` and `defend`, each checked claim is cross-examined once; a question left open keeps the run from closing.
With optional host `critic_materiality`, only a verified non-material question is left out before cross-examination.
With `ladder` (a strategy registry), a run that makes no progress picks a strategy when the log shows that it is stuck.
With `imagine`, a run that cannot decide asks for new hypotheses, which stay unverified. With `report`, the plain-language report is returned.
With `packages=True` (needs a registry), each planned question is a work package in the log, and each ends with its claim or with why it has none.
With `fits(question, claim, evidence)`, a claim must answer its question before the proof gate.
With a trusted `relevance` checker, remaining claim checks, rebuttals and the original problem must be addressed before closure.
A calculation given without "claimed" is worked out here, and "{c1}", "{c2}" ... in the text become the results, so that no model
does the arithmetic. Which numbers go into the formula is still the model's choice. The gate gets the exact result; in the text a result with
too many places is rounded and marked, "33.333333333333 (rounded)", with at most 30 places. A nonzero one that would read 0 is refused.
With `second(problem, evidence)` (needs `final=True`), a run that would close asks a second agent, which sees no claim, for its own value;
unless it equals the "value" of the final answer (a worked-out one is the exact value) the run is "cannot decide". Agreement lowers the risk of a wrong close, it is not proof.
With host opt-in strict_value_binding=True, an explicit short final value must be supported by its calculation-resolved claim (value_binding.py).
By default the surface check is off; an admitted short value is recorded as unchecked, not semantically verified.
With `final=True`, the problem itself is also a question (id "final"), so the run has to answer what was asked, not only its parts.
With `bench`, distinct host-configured judge families vote on a closed run, and `proof.admit_verdict` checks the verdict."""
import re
from collections import Counter
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from core.court import closure, counterevidence, critic_proposals, crossexam, forensics, hypothesis_proposals, ledger, package_flow, proof, prooflog, rods, strategies, value_binding
from core.court import tokens as tokens_
from core.court import role_provenance
from core.court import packages as work
from core.court import registry as teams

MAX_ROUNDS = 10
MAX_QUESTIONS = 20
MAX_TEXT = 400
PACKAGE = "run"
MIN_BENCH, MAX_BENCH = proof.MIN_BENCH, 9
SUM_ASKS = ("how", "how much")          # the questions that a calculation alone can answer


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


def _check_relevance(case_id, checker, stage, question, candidate, evidence, subject):
    """The host, not a model's answer, supplies this check. Only literal True passes.

    The check is deliberately independent of quote/number validation, which cannot establish
    entailment. Missing or broken checks keep the question open. No raw answer is logged here.
    """
    try:
        decision = checker(stage, question, deepcopy(candidate), deepcopy(evidence)) if checker is not None else None
    except Exception:
        decision = None
    reason = None if decision is True else "irrelevant_answer" if decision is False else "relevance_unverified"
    logged = prooflog.append(case_id, "note", "orchestrator",
                             {"run": "relevance", "stage": stage, "subject": subject, "outcome": reason or "accepted"})
    return reason, None if logged["ok"] else logged


def _bench_families(bench, families):
    """Canonical family labels come from the trusted host, never from a model's returned vote."""
    if (not isinstance(families, list) or len(families) != len(bench)
            or any(not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,63}", name)
                   for name in families)):
        return None
    normalized = [name.casefold() for name in families]
    if len(set(normalized)) != len(bench) or len({id(judge) for judge in bench}) != len(bench):
        return None
    return normalized


class _Team:
    """The planned agents of one run. An agent stays live until its claim passes, so the rods limit how many open questions are worked on."""

    def __init__(self, case_id, registry, templates, limits, tokens):
        self.case_id, self.registry, self.limits, self.tokens = case_id, registry, limits, tokens
        self.roles = {name: t["role"] for name, t in templates.items()}
        self.planned, self.owner, self.admitted, self.packages = {}, {}, set(), set()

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

    def define(self, items, evidence):
        """One work package for each question that has an agent. Returns {question id: reasons} for those the package rules refused."""
        refused = {}
        for item in items:
            qid, name = item["id"], self.owner.get(item["id"])
            if name is None:
                continue
            records, chain = _records(self.case_id), prooflog.verify(self.case_id)
            fields = (item.get("fields") or ["general"])
            package = {"id": qid, "question": item["question"], "field": fields[0], "inputs": [e["ref"] for e in evidence],
                       "budget": self.planned[name].get("token_cap", 1000), "max_depth": 2, "must_cite": True, "allowed_tools": [],
                       "deadline": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
            made = work.define(records, chain, evidence, [package], {qid: name}, case_tokens=self.tokens, fields=[fields[0]], tools=[],
                               now=datetime.now(timezone.utc).isoformat())
            failed = _write(self.case_id, made.get("entries", []))
            if failed or not made["ok"] or qid not in made["defined"]:
                codes = [str(c) for c in (made.get("codes") or [made.get("error") or (failed or {}).get("error") or "not_defined"])]
                refused[qid] = ["package: " + c for c in codes]
                del self.owner[qid]
            else:
                self.packages.add(qid)
        return refused

    def end(self, qid, claim=None, reason=None):
        """The result record of a package. A refusal here changes nothing else: it is returned as the reason it could not end."""
        if qid not in self.packages:
            return None
        records, chain, rows = _records(self.case_id), prooflog.verify(self.case_id), ledger.list_claims(self.case_id)
        if not rows["ok"]:
            return rows
        made = work.result(records, chain, rows["claims"], case_tokens=self.tokens, package=qid, owner=self.owner[qid],
                           claims=[claim] if claim else None, reason=reason)
        self.packages.discard(qid)
        return _write(self.case_id, made.get("entries", [])) if made["ok"] else made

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


def _engine(case_id, refs):
    """What core/court/closure.py says about the package of this run, as `package_flow.decide_from` gives it."""
    file, integrity = ledger.case_file(case_id), ledger.verify_integrity(case_id)
    records, chain = _records(case_id), prooflog.verify(case_id)
    if records is None:
        return {"ok": False, "error": "unreadable_case"}
    for part in (file, integrity, chain):
        if not part["ok"]:
            return part
    judged = closure.evaluate(file, records, chain, integrity, [{"id": PACKAGE, "claims": refs, "replication": None}])
    return package_flow.decide_from(judged, PACKAGE, 0) if judged["ok"] else judged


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


def _cited(forms, lines):
    """The line that a citation reply points at, so that the relevance check can read it; "" when there is none."""
    try:
        citation = forms["citation"]
        number = citation["locator"]["line"]
        return lines[citation["evidence"]][number - 1][:MAX_TEXT] if type(number) is int and number > 0 else ""
    except (KeyError, IndexError, TypeError):
        return ""


def _same_value(mine, other):
    """True only for two equal known values: equal numbers, or the same words."""
    words = [" ".join(v.lower().replace(",", "").split()).rstrip(".") if isinstance(v, str) else "" for v in (mine, other)]
    if not all(words) or "cannot decide" in words:
        return False
    numbers = [forensics.parse_number(w) for w in words]
    if all(n is not None for n in numbers):
        return numbers[0] == numbers[1]
    return words[0] == words[1]


def _second_opinion(case_id, problem, evidence, second, mine, out):
    other = _call(second, problem, [dict(e) for e in evidence])
    other = other if isinstance(other, str) else ""
    out["value"], out["second_value"] = mine if isinstance(mine, str) else "", other[:MAX_TEXT]
    if _same_value(mine, other):
        return None
    out["state"] = "cannot decide"
    out["open"] = out["open"] + [{"id": "final", "question": problem, "why": ["second_disagrees"]}]
    noted = prooflog.append(case_id, "note", "orchestrator", {"missing": ["the second agent did not reach the same value"]})
    return None if noted["ok"] else noted


def _work_out(answer):
    """(the answer with each unclaimed calculation worked out and put into the text, None), or (answer, why it cannot be)."""
    given = answer.get("calculations")
    if not isinstance(given, list):
        return answer, None
    text, done = answer["text"], []
    for number, item in enumerate(given[:MAX_QUESTIONS], 1):
        if not isinstance(item, dict) or "claimed" in item:
            done.append(item)
            continue
        expression = item.get("expression")
        value = forensics.calculate(expression) if isinstance(expression, str) else {"ok": False}
        if not value["ok"] or len(forensics.numbers_in(expression)) < 2:            # a bare figure is not a calculation
            return answer, "bad_calculation"
        figure, written = proof._shown(value["exact"])                             # the gate's own rounding and mark, not a copy
        if written is None:
            return answer, "result_cannot_be_shown"
        exact = figure if written == figure else value["exact"]                    # 12.5, but 100/3 when the figure is rounded
        text = text.replace("{c%d}" % number, written)
        if isinstance(answer.get("value"), str):
            answer = dict(answer, value=answer["value"].replace("{c%d}" % number, exact))
        done.append(dict(item, claimed=exact))
    if "{c" in text or not _text(text):
        return answer, "unfilled_result"
    return dict(answer, text=text, calculations=done), None


def _cross_examine(case_id, claims, claim_questions, claim_authorship, criticise, defend, relevance, materiality):
    """One round: the critic proposes questions on each claim, the claim's agent answers, then the round is closed.
    `claims` are the ledger rows. Returns None, or the error that stopped it."""
    listed = ledger.list_evidence(case_id, include_content=True)
    records = _records(case_id)
    if not listed["ok"] or records is None:
        return {"ok": False, "error": "unreadable_case"}
    items = listed["evidence"]
    lines = {e["ref"]: e["content"].splitlines() for e in items}              # a citation can point at a line of a text item
    bounds = {e["ref"]: {"sha256": e["sha256"], "bounds": {"kind": "text", "lines": len(lines[e["ref"]])}} for e in items}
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
        if materiality is not None:
            kept = []
            for accepted in got["accepted"]:
                proposal = proposed[accepted["index"]]
                decision = _call(materiality, claim_questions[claim["ref"]],
                                 deepcopy(claim), deepcopy(proposal), deepcopy(items))
                # Uncertainty is not permission to silence a critic. Keep all but
                # independently confirmed non-material questions.
                outcome = "non_material" if decision is False else "material" if decision is True else "unverified"
                note = prooflog.append(case_id, "note", "orchestrator", {
                    "run": "critic_materiality", "claim": claim["ref"], "question": proposal["text"],
                    "ask": proposal["ask"], "evidence_ref": proposal.get("evidence_ref"), "outcome": outcome,
                })
                if not note["ok"]:
                    return note
                if decision is not False:
                    kept.append(proposal)
            # The audit notes changed the log sequence. Revalidate retained
            # questions against the real log; no rejected question is recorded
            # as answered and no preliminary digest is used for a defense.
            records = _records(case_id)
            if records is None:
                return {"ok": False, "error": "unreadable_case"}
            proposed = kept
            got = critic_proposals.accept_questions(records, claims, bounds, proposed, case=case_id, seq=len(records) + 1,
                                                    critic="critic", role="critic", to=claim["agent"], limit=len(proposed))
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
            if proposed[accepted["index"]].get("ask") not in SUM_ASKS:
                forms.pop("calculation", None)                 # a correct sum does not answer "why": seen in a real-model run
            # An admission can explain a gap, but it cannot settle a critic's question.
            # A calculation/citation must also actually address the accepted critic question.
            if forms.get("admission") is None:
                reason, failed = _check_relevance(case_id, relevance, "defense",
                                                  proposed[accepted["index"]]["text"],
                                                  role_provenance.bind(
                                                      {"claim": claim["text"], "reply": forms, "cited_line": _cited(forms, lines)},
                                                      claim_authorship.get(claim["ref"]), reply),
                                                  items, accepted["question"])
                if failed:
                    return failed
                if reason:
                    noted = prooflog.append(case_id, "note", "orchestrator", {
                        "missing": [("%s: %s" % (proposed[accepted["index"]]["text"], reason))[:300]]})
                    if not noted["ok"]:
                        return noted
                    continue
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
             registered=None, imagine=None, report=False, bench=None, packages=False, fits=None, relevance=None, bench_families=None,
             final=False, second=None, critic_materiality=None, engine_check=False, comparison=None, strict_value_binding=False):
    """`think(problem, evidence, feedback)` gives a list of {"id", "question"}. `answer(question, evidence, reasons)` gives
    {"text", "evidence", "quotes", "calculations"}, or {"missing": text} when it cannot. `feedback` maps a question id to why it is open.
    If supplied, fits(question, claim, evidence) is the per-claim relevance check. Its existing refusal contract is unchanged.
    The trusted host passes relevance(stage, question, candidate, evidence) -> bool or None. Stages are claim (when fits is absent), defense and problem.
    True means the candidate answers that exact question on the supplied evidence; False or an unavailable check keeps it open.
    The problem check sees the accepted question/claim pairs, not the thinker's assertion of completeness.
    Optional critic_materiality(question, claim, proposal, evidence) is a trusted host checker of
    whether any answer to the proposed critic question could change the claim. Only literal False
    skips it, with an audit note; uncertainty preserves the existing cross-examination requirement.
    Separate callbacks are not proof of independence: the host must supply independently justified
    decisions or omit the checker.
    bench_families is a host-supplied list of canonical, distinct model-family identifiers in bench order.
    With engine_check=True a run closes only if core/court/closure.py, reading the case file and the whole log, also says closed.
    An optional host SyntheticComparison requires final and engine checks, without a bench. It adds a separate checked verdict and answer.
    strict_value_binding is a host-only opt-in for the narrow explicit claim/value check. By default ordinary
    model wording remains eligible and any admitted short value is logged as unchecked.
    Returns {"ok": True, "state": "closed" | "cannot decide", "claims", "open", "rounds"}. A round that changes nothing ends the run."""
    if not (_text(problem) and callable(think) and callable(answer) and type(rounds) is int and 0 < rounds <= MAX_ROUNDS
            and (criticise is None and defend is None or callable(criticise) and callable(defend))):
        return {"ok": False, "error": "bad_request"}
    if not (imagine is None or callable(imagine)) or type(report) is not bool or not (
            bench is None or type(bench) is list and MIN_BENCH <= len(bench) <= MAX_BENCH and all(map(callable, bench))):
        return {"ok": False, "error": "bad_request"}
    if type(packages) is not bool or packages and registry is None:
        return {"ok": False, "error": "bad_request"}
    if fits is not None and not callable(fits):
        return {"ok": False, "error": "bad_request"}
    if second is not None and not (callable(second) and final is True and second is not answer):
        return {"ok": False, "error": "bad_request"}
    values = {}
    if type(engine_check) is not bool:
        return {"ok": False, "error": "bad_request"}
    if type(final) is not bool or type(strict_value_binding) is not bool:
        return {"ok": False, "error": "bad_request"}
    if ((relevance is not None and (not callable(relevance)
            or any(relevance is role for role in (think, answer, criticise, defend, *(bench or [])))))
            or (bench is None and bench_families is not None)):
        return {"ok": False, "error": "bad_request"}
    if comparison is not None and (type(comparison) is not counterevidence.SyntheticComparison or not final or not engine_check or bench is not None):
        return {"ok": False, "error": "bad_request"}
    if critic_materiality is not None and (criticise is None or not callable(critic_materiality)
            or any(critic_materiality is role for role in (think, answer, criticise, defend, second, *(bench or [])))):
        return {"ok": False, "error": "bad_request"}
    families = _bench_families(bench, bench_families) if bench is not None else None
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
    claim_authorship = {}
    for number in range(1, rounds + 1):
        proposed = _call(think, problem, [dict(e) for e in evidence], dict(reasons))
        added, items = [], []
        for item in proposed if isinstance(proposed, list) else []:
            if (isinstance(item, dict) and _text(item.get("id")) and _text(item.get("question"))
                    and item["id"] not in questions and len(questions) < MAX_QUESTIONS):
                questions[item["id"]] = item["question"]
                added.append(item["id"])
                items.append(item)
        if final and number == 1 and "final" not in questions and problem not in questions.values():
            questions["final"] = problem                         # asked after the parts
            added.append("final")
            items.append({"id": "final", "question": problem})
        if team and items:
            reasons.update(team.plan(items))
            if packages:
                reasons.update(team.define(items, evidence))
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
            # Preserve the host's attribution independently of calculation substitution.
            authorship = role_provenance.bind({}, got)
            got, problem_with_sum = _work_out(got)
            if problem_with_sum:
                reasons[qid] = [problem_with_sum]
                continue
            # Only the actual final question can supply the reported short answer.
            # A typed comparison alone never uses the model's short value.
            # If the host also requests a second opinion, keep that gate intact.
            is_final_value = final and question == problem and (comparison is None or second is not None)
            value = got.get("value") if is_final_value else None
            has_value = value is not None and not (isinstance(value, str) and
                        value.strip().casefold().rstrip(".") in ("", "cannot decide"))
            if strict_value_binding and has_value and not value_binding.supports(got["text"], value, got.get("calculations", [])):
                reasons[qid] = ["value_claim_mismatch"]
                noted = prooflog.append(case_id, "note", agent, {
                    "run": "value_binding", "question": qid, "outcome": "value_claim_mismatch"})
                if not noted["ok"]:
                    return noted
                continue
            # The off-by-default compatibility path never scores non-string values.
            has_value = has_value and isinstance(value, str)
            candidate = {k: got.get(k, []) for k in ("evidence", "calculations", "quotes")}
            candidate["text"] = got["text"]
            if strict_value_binding and has_value:
                candidate["value"] = value
            cited = candidate["evidence"]
            relevant_evidence = [e for e in evidence if isinstance(cited, (list, tuple)) and e["ref"] in cited]
            if fits is not None:
                if _call(fits, question, got["text"], deepcopy(evidence)) is not True:
                    reasons[qid] = ["does_not_answer"]
                    noted = prooflog.append(case_id, "note", agent, {"run": "does_not_answer", "question": qid})
                    if not noted["ok"]:
                        return noted
                    continue
            else:
                reason, failed = _check_relevance(case_id, relevance, "claim", question,
                                                  role_provenance.bind(candidate, authorship), relevant_evidence, qid)
                if failed:
                    return failed
                if reason:
                    reasons[qid] = [reason]
                    continue
            result = proof.admit_claim(case_id, got["text"], got.get("evidence", []), got.get("calculations", []), got.get("quotes", []),
                                       agent=agent)
            logged = prooflog.log_gate_result(case_id, agent, result["ref"] if result["ok"] else qid[:100], result)
            if not logged["ok"]:
                return logged
            if result["ok"]:
                claims[qid] = result["ref"]
                claim_authorship[result["ref"]] = authorship
                if has_value:
                    values[qid] = value.strip()
                    noted = prooflog.append(case_id, "note", agent, {
                        "run": "value_binding", "question": qid, "claim": result["ref"],
                        "outcome": "accepted" if strict_value_binding else "unchecked"})
                    if not noted["ok"]:
                        return noted
                reasons.pop(qid, None)
                if team:
                    failed = team.end(qid, claim=result["ref"])
                    if failed:
                        return failed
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
        for qid in sorted(team.packages):
            failed = team.end(qid, reason="claims_refused")
            if failed:
                return failed
        team.finish()
    out = _finish(case_id, problem, questions, claims, reasons, done, criticise, defend, relevance, evidence, critic_materiality, engine_check,
                  claim_authorship)
    if final and (comparison is None or second is not None) and out["ok"] and out["state"] == "closed":
        bound = [values.get(qid) for qid, question in questions.items() if question == problem]
        mine = bound[0] if len(bound) == 1 else None
        if mine is not None:
            out["value"] = mine
        if second:
            failed = _second_opinion(case_id, problem, evidence, second, mine, out)
            if failed:
                return failed
    asked = {ref: questions[qid] for qid, ref in claims.items()}
    if out["ok"]:
        for item in out["open"]:
            item["question"] = item["question"] or asked.get(item["id"], "")
    if ladder is not None and out["ok"]:
        out["strategies"] = chosen
    if imagine and out["ok"] and out["state"] == "cannot decide":
        failed = _hypotheses(case_id, problem, questions, evidence, imagine, out)
        if failed:
            return failed
    if bench and out["ok"]:
        failed = _judge(case_id, problem, asked, bench, families, out)
        if failed:
            return failed
    if comparison is not None and out["ok"]:
        failed = _comparison_verdict(case_id, problem, questions, claims, evidence, comparison, out)
        if failed:
            return failed
    if report and out["ok"]:
        made = prooflog.report(case_id)
        if not made["ok"]:
            return made
        out["report"] = made["text"]
    return out


def _comparison_verdict(case_id, problem, questions, claims, evidence, spec, out):
    """A closed run does not by itself establish the comparison's proposition."""
    out["verdict"], out["answer"] = "cannot decide", None
    if out["state"] != "closed":
        recorded = prooflog.append(case_id, "note", "orchestrator", {"run": "synthetic_comparison", "outcome": "cannot decide"})
        return None if recorded["ok"] else recorded
    final_refs = [claims[qid] for qid, question in questions.items() if question == problem and qid in claims]

    def check_and_record(cur):
        # Keep the case and existing evidence stable while checking the current
        # snapshot and writing its audit note. Ledger appenders lock the case.
        case = ledger._case_row(cur, case_id, lock=True)
        if not case:
            return {"ok": False, "error": "not_found"}
        cur.execute("SELECT id FROM court_evidence WHERE case_id = %s AND tenant_id = ragleap_tenant() FOR SHARE", (case_id,))
        cur.fetchall()
        current, intact, rows, chain = (ledger.list_evidence(case_id, include_content=True), ledger.verify_integrity(case_id),
                                        ledger.list_claims(case_id), prooflog.verify(case_id))
        for result in (current, intact, rows, chain):
            if not result["ok"]:
                return result
        final_claim = next((c for c in rows["claims"] if len(final_refs) == 1 and c["ref"] == final_refs[0]), None)
        checked = None
        if (case["status"] == "open" and intact["intact"] is True and evidence == current["evidence"] and final_claim is not None
                and final_claim["status"] == "supported" and set(final_claim["evidence"]) == set(spec.refs)):
            checked = counterevidence.evaluate(spec, case, problem, current["evidence"])
        note = {"run": "synthetic_comparison", "outcome": "cannot decide"}
        if type(checked) is counterevidence.CheckedComparison:
            note.update(outcome=checked.verdict, refs=list(checked.refs), actual=str(checked.actual), minimum=str(checked.minimum),
                        basis=final_claim["ref"], evidence_hashes={e["ref"]: e["sha256"] for e in current["evidence"]})
        recorded = prooflog.append(case_id, "note", "orchestrator", note, cur=cur)
        if not recorded["ok"]:
            return recorded
        return {"ok": True, "verdict": note["outcome"], "answer": note.get("actual")}

    result = ledger._run(check_and_record)
    if not result["ok"]:
        return result
    out["verdict"], out["answer"] = result["verdict"], result["answer"]
    return None


def _judge(case_id, problem, asked, bench, families, out):
    """No vote without closure and distinct host-configured families. The host must bind labels to actual models."""
    out["verdict"] = "cannot decide"
    if out["state"] != "closed":
        return None
    if families is None:
        out["verdict_refused"] = ["judge_independence_unverified"]
        logged = prooflog.append(case_id, "note", "bench", {"run": "bench", "refused": out["verdict_refused"],
                                                             "missing": ["Judge family independence is unverified."]})
        return None if logged["ok"] else logged
    logged = prooflog.append(case_id, "note", "bench", {"run": "bench", "families": families})
    if not logged["ok"]:
        return logged
    listed = ledger.list_claims(case_id)
    if not listed["ok"]:
        return listed
    claims = [{"ref": c["ref"], "text": c["text"], "question": asked.get(c["ref"], "")} for c in listed["claims"] if c["ref"] in out["claims"]]
    votes = []
    for number, judge in enumerate(bench, 1):
        word = _call(judge, problem, [dict(c) for c in claims])
        votes.append({"judge": "judge%d" % number, "family": families[number - 1], "verdict": word if isinstance(word, str) and word in tokens_.VERDICTS else "cannot decide"})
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


def _finish(case_id, problem, questions, claims, reasons, rounds, criticise, defend, relevance, evidence, materiality, engine_check,
            claim_authorship):
    open_ = [{"id": q, "question": text, "why": reasons.get(q, ["no_answer"])} for q, text in questions.items() if q not in claims]
    refs = list(claims.values())
    closed = False
    if refs and not open_:
        listed = ledger.list_claims(case_id)
        if not listed["ok"]:
            return listed
        by_ref = {row["ref"]: row for row in listed["claims"]}
        if any(ref not in by_ref for ref in refs):
            return {"ok": False, "error": "missing_claim"}
        pairs = [role_provenance.bind({"question": questions[qid], "text": by_ref[ref]["text"], "evidence": by_ref[ref]["evidence"]},
                                      claim_authorship.get(ref))
                 for qid, ref in claims.items()]
        reason, failed = _check_relevance(case_id, relevance, "problem", problem, pairs, evidence, "problem")
        if failed:
            return failed
        if reason:
            open_.append({"id": "problem", "question": problem, "why": [reason]})
    missing = ["%s: %s" % (o["question"], "; ".join(o["why"])) for o in open_]
    if missing:
        noted = prooflog.append(case_id, "note", "orchestrator", {"missing": [m[:300] for m in missing]})
        if not noted["ok"]:
            return noted
    if refs and not open_:
        noted = prooflog.append(case_id, "note", "orchestrator", {"package": PACKAGE, "conclusion": "every question has a checked claim", "basis": refs})
        if not noted["ok"]:
            return noted
    if refs and criticise:                  # checked claims are questioned even when another question stays open
        rows = ledger.list_claims(case_id)
        if not rows["ok"]:
            return rows
        claim_questions = {ref: questions[qid] for qid, ref in claims.items()}
        failed = _cross_examine(case_id, [c for c in rows["claims"] if c["ref"] in refs],
                                claim_questions, claim_authorship, criticise, defend, relevance, materiality)
        if failed:
            return failed
    if refs and open_ and criticise:
        records = _records(case_id)
        heard = crossexam.state(records) if records is not None else {"ok": False, "error": "unreadable_case"}
        if not heard["ok"]:
            return heard
        doubted = sorted({q["claim"] for q in heard["questions"] if q["status"] != "answered" and q["claim"] in refs})
        asked = {ref: questions[qid] for qid, ref in claims.items()}
        open_ += [{"id": ref, "question": asked[ref], "why": ["critic_question_open"]} for ref in doubted]
        if doubted:
            noted = prooflog.append(case_id, "note", "orchestrator", {"missing": ["claim %s: critic_question_open" % r for r in doubted][:50]})
            if not noted["ok"]:
                return noted
    if refs and not open_:
        listed, records = ledger.list_claims(case_id), _records(case_id)
        if not listed["ok"] or records is None:
            return {"ok": False, "error": "unreadable_case"}
        checked = package_flow.package_closure({"id": PACKAGE, "claims": refs}, listed["claims"], records)
        if not checked["ok"]:
            return checked
        closed = checked["closed"]
        open_ = [{"id": r["claim"], "question": "", "why": [r["code"]]} for r in checked["reasons"]]
        if closed and engine_check:         # the closure engine reads the case file and the whole log again; both must say closed
            judged = _engine(case_id, refs)
            if not judged["ok"]:
                return judged
            closed = judged["state"] == "closed"
            open_ = [{"id": r.get("claim", ""), "question": "", "why": [r["code"]]} for r in judged["reasons"]]
        if open_:
            noted = prooflog.append(case_id, "note", "orchestrator",
                                    {"missing": ["claim %s: %s" % (o["id"], o["why"][0]) for o in open_][:50]})
            if not noted["ok"]:
                return noted
    return {"ok": True, "state": "closed" if closed else "cannot decide", "claims": refs, "open": open_, "rounds": rounds}
