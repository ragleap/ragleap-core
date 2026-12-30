"""AI court package flow: when a package may be split, when it must stop, and when fusion may start (issue #2058, part of the nth agentic system #2079).

The criteria that make a package closed are also evaluated, from the case file and the whole proof log with the hash chain recomputed, by core/court/closure.py;
this module is the orchestration side (decide, decide_from, may_split, fusion_status) and keeps its own light check over log records that a caller has already read.

Plain code, standard library only, no model, no network, no database. Pure functions over what a caller has already read: the claims of the case
as the ledger gives them (core/court/ledger.py `list_claims`) and the records of the proof log (core/court/prooflog.py `read`). Nothing here decides
whether a claim is TRUE: closure is defined on coverage (every figure checked, every claim cited with a locator, every critic question answered,
the conclusion resting on claims that passed the gates, and an independent replication where the case requires it), never on an accuracy number.
A package that cannot close inside its budget STOPS with `cannot decide` and the exact list of what is missing; the stop is a record, never silent.
Every function returns a dict with "ok" and never raises.

Log conventions (a record is a dict with "kind" and "payload"):
- `check` {"checker": "numbers" | "quote", "subject": "C1", "ok": true, "detail": {...}} with no tokens: what prooflog.log_gate_result writes for an answer
  of the proof gate. `numbers` has `checked`, the count of figures; `quote` has `ref`, `start` and `end`, and is the locator of that evidence item;
- the cross-examination records of core/court/crossexam.py (questions, answers, admissions, `unanswered` notes): the id of a question is the
  `digest` of its message; an answer, an admission or an `unanswered` note counts only with a claim of the package, and it settles only the question
  with the same id and claim that comes before it in the log;
- `note` {"package": id, "conclusion": text, "basis": [claim refs]}: the conclusion of a package (the latest of that package counts);
- `note` {"package": id, "replication": "agree" | "disagree"}: the result of an independent replication (the latest of that package counts);
- `note` {"package": id, "closure": "closed" | "stopped", "missing": [...]}: written by the orchestrator from `decide`.
"""
import re

MAX_RECORDS = 10000
MAX_CLAIMS = 200
MAX_PACKAGES = 200
MAX_TEXT = 400
MAX_MISSING = 50
SIDES = ("advocates", "critics", "bench")
UNITS = ("checker_call", "citation", "work")
REASONS = ("no_claims", "unknown_claim", "claim_unsupported", "no_evidence", "figures_not_checked", "check_not_passed", "no_locator", "question_open",
           "unsupported_after_round_limit", "missing_evidence", "no_conclusion", "conclusion_outside_package", "conclusion_rests_on_assumption",
           "replication_missing", "replication_disagrees")
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,63}", re.ASCII)
_CLAIM = re.compile(r"C[0-9]{1,9}", re.ASCII)
_EVIDENCE = re.compile(r"E[0-9]{1,9}", re.ASCII)
_PACKAGE_KEYS = {"id", "claims", "unit", "replication"}


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _is(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _whole(value, low, high):
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


def _records(records):
    if not isinstance(records, (list, tuple)):
        return None, _fail("bad_records")
    if len(records) > MAX_RECORDS:
        return None, _fail("too_many_records")
    if not all(isinstance(r, dict) for r in records):
        return None, _fail("bad_records")
    return list(records), None


def _package(package):
    if not isinstance(package, dict) or not {"id", "claims"} <= set(package) <= _PACKAGE_KEYS or not _is(_ID, package["id"]):
        return None
    refs = package["claims"]
    if not isinstance(refs, (list, tuple)) or len(refs) > MAX_CLAIMS or not all(_is(_CLAIM, r) for r in refs) or len(set(refs)) != len(refs):
        return None
    unit, replication = package.get("unit", "work"), package.get("replication", "none")
    if unit not in UNITS or replication not in ("none", "required"):
        return None
    return {"id": package["id"], "claims": sorted(refs, key=lambda r: int(r[1:])), "unit": unit, "replication": replication}


def _claims(claims):
    """The claims by ref: {"C1": {"status": ..., "evidence": [...]}}, or None."""
    if not isinstance(claims, (list, tuple)) or len(claims) > MAX_CLAIMS:
        return None
    out = {}
    for c in claims:
        if not isinstance(c, dict) or not _is(_CLAIM, c.get("ref")) or c["ref"] in out or c.get("status") not in ("supported", "unsupported", "assumption"):
            return None
        evidence = c.get("evidence", [])
        if not isinstance(evidence, (list, tuple)) or len(evidence) > MAX_CLAIMS or not all(_is(_EVIDENCE, e) for e in evidence):
            return None
        out[c["ref"]] = {"status": c["status"], "evidence": sorted(set(evidence), key=lambda e: int(e[1:]))}
    return out


def _payload(rec):
    pay = rec.get("payload")
    return pay if isinstance(pay, dict) else {}


def _in(value, group):
    """`value in group` for a value of any type (a dict or list from the log is never a member and must not raise)."""
    return isinstance(value, str) and value in group


def _take_check(pay, tokens, numbers, locators, failed):
    """A check counts only in the form that prooflog.log_gate_result writes, read as closure.py reads it."""
    claim, checker, detail = pay["subject"], pay.get("checker"), pay.get("detail")
    if pay.get("ok") is not True:
        failed.add(claim)
    elif tokens == 0 and pay.keys() == {"checker", "subject", "ok", "detail"} and isinstance(detail, dict):
        if checker == "numbers" and detail.keys() == {"checked"} and _whole(detail["checked"], 0, 10 ** 9):
            numbers.setdefault(claim, set()).add(detail["checked"])
        elif (checker == "quote" and detail.keys() == {"ref", "start", "end"} and _is(_EVIDENCE, detail["ref"])
                and _whole(detail["start"], 0, 10 ** 9) and _whole(detail["end"], detail["start"] + 1, 10 ** 9)):
            locators.add((claim, detail["ref"]))


def _read_log(recs, wanted, package_id):
    """What the log says about the claims in `wanted`, the questions asked on them, and the conclusion and replication notes of the package `package_id`.
    A question is the pair (id, claim). An answer, an admission or an `unanswered` note counts only with a claim in `wanted`, and it settles only
    the question with its id and its claim that the log has already shown."""
    numbers, locators, failed, questions, unanswered, assumed, missing = {}, set(), set(), {}, set(), set(), {}
    conclusion, replication = None, None
    for rec in recs:
        pay, kind = _payload(rec), rec.get("kind")
        if kind == "check" and _in(pay.get("subject"), wanted):
            _take_check(pay, rec.get("tokens", 0), numbers, locators, failed)
        elif kind == "message" and pay.get("crossexam") == "question" and isinstance(pay.get("message"), dict):
            msg = pay["message"]
            if _in(msg.get("claim"), wanted) and isinstance(msg.get("digest"), str):
                questions.setdefault((msg["digest"], msg["claim"]), False)                     # False: open; asking it again changes nothing
        elif kind == "message" and pay.get("crossexam") in ("answer", "admission") and isinstance(pay.get("question"), str):
            if not _in(pay.get("claim"), wanted):
                continue
            key = (pay["question"], pay["claim"])
            if key in questions:
                questions[key] = True
            if pay["crossexam"] == "admission":
                if pay.get("type") == "assumption":
                    assumed.add(pay["claim"])
                elif pay.get("type") == "not_in_file":
                    items = pay.get("missing")
                    missing[key] = [str(m)[:MAX_TEXT] for m in items[:MAX_MISSING]] if isinstance(items, list) else []
        elif kind == "note" and pay.get("crossexam") == "unanswered" and isinstance(pay.get("question"), str):
            if _in(pay.get("claim"), wanted):
                key = (pay["question"], pay["claim"])
                if key in questions:
                    questions[key] = True
                unanswered.add(key)
        elif kind == "note" and "conclusion" in pay and _in(pay.get("package"), (package_id,)):
            conclusion = pay
        elif kind == "note" and "replication" in pay and _in(pay.get("package"), (package_id,)):
            replication = pay
    return {"numbers": numbers, "locators": locators, "failed": failed, "questions": questions, "unanswered": unanswered, "assumed": assumed,
            "missing": missing, "conclusion": conclusion, "replication": replication}


def _reasons(pkg, table, log):
    found = []

    def add(code, claim="", ref="", detail=""):
        found.append({"code": code, "claim": claim, "ref": ref, "detail": detail})
    if not pkg["claims"]:
        add("no_claims")
    for ref in pkg["claims"]:
        claim = table.get(ref)
        if claim is None:
            add("unknown_claim", ref)
            continue
        if claim["status"] == "unsupported":
            add("claim_unsupported", ref)
        if claim["status"] != "supported" or ref in log["assumed"]:
            continue
        if not claim["evidence"]:
            add("no_evidence", ref)
        if ref in log["failed"]:
            add("check_not_passed", ref)
        if ref not in log["numbers"]:
            add("figures_not_checked", ref)
        for ev in claim["evidence"]:
            if (ref, ev) not in log["locators"]:
                add("no_locator", ref, ev)
    mine = set(pkg["claims"])
    for (qid, claim), settled in sorted(log["questions"].items()):
        if not settled:
            add("question_open", claim, detail=qid)
    for qid, claim in sorted(log["unanswered"]):
        add("unsupported_after_round_limit", claim, detail=qid)
    for (qid, claim), items in sorted(log["missing"].items()):
        add("missing_evidence", claim, detail="; ".join(items) if items else qid)
    con = log["conclusion"]
    if con is None:
        add("no_conclusion")
    else:
        basis = con.get("basis")
        if not isinstance(basis, list) or not basis or not all(_is(_CLAIM, b) for b in basis):
            add("no_conclusion")
        else:
            for b in sorted(set(basis), key=lambda r: int(r[1:])):
                if b not in mine:
                    add("conclusion_outside_package", b)
                elif b in log["assumed"] or (b in table and table[b]["status"] == "assumption"):
                    add("conclusion_rests_on_assumption", b)
    if pkg["replication"] == "required":
        rep = log["replication"]
        if rep is None:
            add("replication_missing")
        elif rep["replication"] != "agree":
            add("replication_disagrees")
    found.sort(key=lambda r: (REASONS.index(r["code"]), r["claim"], r["ref"], r["detail"]))
    return found


def _prepare(package, claims, records):
    pkg = _package(package)
    if pkg is None:
        return None, None, None, _fail("bad_package")
    table = _claims(claims)
    if table is None:
        return None, None, None, _fail("bad_claims")
    recs, err = _records(records)
    if err:
        return None, None, None, err
    return pkg, table, recs, None


def package_closure(package, claims, records):
    """Is one work package closed? {"ok": True, "closed": bool, "reasons": [...], "assumptions": [...], "supported": [...]}.
    `package` is {"id", "claims": [refs], "unit": "work" | "checker_call" | "citation", "replication": "none" | "required"}.
    A package is closed only when all of these hold: every supported claim has its figures checked with no check that did not pass, and cites evidence with a
    checked locator; no critic question on its claims is open, unanswered or admitted as missing; its conclusion rests only on its own supported claims
    (an assumption is listed and may not be the basis); and, if required, an independent replication agrees. Each reason names the claim."""
    pkg, table, recs, err = _prepare(package, claims, records)
    if err:
        return err
    log = _read_log(recs, set(pkg["claims"]), pkg["id"])
    reasons = _reasons(pkg, table, log)
    mine = [r for r in pkg["claims"] if r in table]
    return {"ok": True, "closed": not reasons, "reasons": reasons,
            "assumptions": sorted((r for r in mine if table[r]["status"] == "assumption" or r in log["assumed"]), key=lambda r: int(r[1:])),
            "supported": [r for r in mine if table[r]["status"] == "supported" and r not in log["assumed"]]}


def may_split(package, claims, records):
    """May this package be split further? Never when it is one checker call or one citation, or when it is already closed."""
    pkg, table, recs, err = _prepare(package, claims, records)
    if err:
        return err
    if pkg["unit"] != "work":
        return {"ok": True, "split": False, "reason": "atomic_unit"}
    if not _reasons(pkg, table, _read_log(recs, set(pkg["claims"]), pkg["id"])):
        return {"ok": True, "split": False, "reason": "already_closed"}
    return {"ok": True, "split": True, "reason": "open"}


def _line(r):
    who = (r["claim"] + ": " if r["claim"] else "")
    return (who + r["code"].replace("_", " ") + (" " + r["ref"] if r["ref"] else "") + (" (" + r["detail"] + ")" if r["detail"] else ""))[:MAX_TEXT]


def decide(package, claims, records, budget_left):
    """The state of a package: `closed`, `open`, or `stop`. A package that is not closed and has no budget left (`budget_left` tokens, 0 or more) STOPS:
    the report says `cannot decide` and lists exactly what is missing. `payload` is the note to write to the log (the stop is never silent)."""
    pkg, table, recs, err = _prepare(package, claims, records)
    if err:
        return err
    if not _whole(budget_left, 0, 10 ** 12):
        return _fail("bad_budget")
    reasons = _reasons(pkg, table, _read_log(recs, set(pkg["claims"]), pkg["id"]))
    if not reasons:
        return {"ok": True, "state": "closed", "reasons": [], "payload": {"package": pkg["id"], "closure": "closed", "missing": []}}
    if budget_left > 0:
        return {"ok": True, "state": "open", "reasons": reasons, "payload": None}
    missing = [_line(r) for r in reasons][:MAX_MISSING]
    return {"ok": True, "state": "stop", "reasons": reasons, "report": {"verdict": "cannot decide", "missing": missing},
            "payload": {"package": pkg["id"], "closure": "stopped", "missing": missing}}


def decide_from(evaluation, package_id, budget_left):
    """The same three states as `decide`, taken from the answer of closure.evaluate, which reads the case file and the whole proof log
    and recomputes the hash chain. A package is closed only when that answer says so and lists no reason."""
    packages = evaluation.get("packages") if isinstance(evaluation, dict) and evaluation.get("ok") is True else None
    if not isinstance(packages, dict) or not _is(_ID, package_id) or not isinstance(packages.get(package_id), dict):
        return _fail("bad_evaluation")
    if not _whole(budget_left, 0, 10 ** 12):
        return _fail("bad_budget")
    result = packages[package_id]
    closed, reasons = result.get("closed"), result.get("reasons")
    if not isinstance(closed, bool) or not isinstance(reasons, list) or closed == bool(reasons) or not all(
            isinstance(r, dict) and isinstance(r.get("code"), str) for r in reasons):
        return _fail("bad_evaluation")
    if closed:
        return {"ok": True, "state": "closed", "reasons": [], "payload": {"package": package_id, "closure": "closed", "missing": []}}
    if budget_left > 0:
        return {"ok": True, "state": "open", "reasons": list(reasons), "payload": None}
    missing = [_line({key: value if isinstance(value, str) else "" for key, value in
                      (("code", r["code"]), ("claim", r.get("claim")), ("ref", r.get("ref")), ("detail", r.get("detail")))}) for r in reasons][:MAX_MISSING]
    return {"ok": True, "state": "stop", "reasons": list(reasons), "report": {"verdict": "cannot decide", "missing": missing},
            "payload": {"package": package_id, "closure": "stopped", "missing": missing}}


def fusion_status(sides, records):
    """Where fusion may start. A package is done when its latest `closure` note says closed or stopped; a side is ready when all its packages are done;
    the court is ready when all three sides (advocates, critics, bench) are ready. {"ok": True, "sides": {name: {"ready", "closed", "stopped", "waiting"}},
    "court_ready": bool}."""
    recs, err = _records(records)
    if err:
        return err
    if not isinstance(sides, dict) or set(sides) != set(SIDES):
        return _fail("bad_sides")
    latest = {}
    for rec in recs:
        pay = _payload(rec)
        if rec.get("kind") == "note" and pay.get("closure") in ("closed", "stopped") and isinstance(pay.get("package"), str):
            latest[pay["package"]] = pay["closure"]
    out, seen = {}, set()
    for name in SIDES:
        ids = sides[name]
        if not isinstance(ids, (list, tuple)) or not 1 <= len(ids) <= MAX_PACKAGES or not all(_is(_ID, i) for i in ids) or len(set(ids)) != len(ids) or seen & set(ids):
            return _fail("bad_sides", side=name)
        seen |= set(ids)
        done = {i: latest.get(i) for i in ids}
        out[name] = {"ready": all(done.values()), "closed": [i for i in ids if done[i] == "closed"], "stopped": [i for i in ids if done[i] == "stopped"],
                     "waiting": [i for i in ids if not done[i]]}
    return {"ok": True, "sides": out, "court_ready": all(s["ready"] for s in out.values())}
