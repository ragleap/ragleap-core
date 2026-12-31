"""The three proof rules of the AI court, enforced in code (stage "proof gates", docs/court-proof.md):

    No assumption as proof.  No calculation without verification.  No conclusion without evidence.

These are the doors claims and verdicts must go through before they reach the ledger (core/court/ledger.py). A claim or verdict that
breaks a rule is not stored; it comes back as {"ok": False, "error": "blocked", "violations": [...]} so the proof log can record
what was refused and why. Plain code: the checks are the forensic checkers (core/court/forensics.py) and the bench rule
(core/court/tokens.py). Every function returns a dict and never raises.
"""
import unicodedata

from core.court import forensics, ledger, locators, prooflog, tokens

MAX_CHECKS = 20
MIN_BENCH = 3
_MARK = " (rounded)"        # written after a figure that is not the exact value; it must not contain a digit
_SPACES = " \t\n\r\u00a0\u3000"      # the white space a reader sees as a gap; any other (a thin space, U+001F ...) can hide a longer figure
_BLANK = "\u115f\u1160\u3164\uffa0\u2800\ufffc\U0001d159\U00013441\U00013442"        # shown as nothing, but Unicode calls them letters or symbols


def _blocked(violations, **more):
    out = {"ok": False, "error": "blocked", "violations": violations}
    out.update(more)
    return out


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _items(value, name):
    if value is None:
        value = ()
    if not isinstance(value, (list, tuple)) or len(value) > MAX_CHECKS or not all(isinstance(x, dict) for x in value):
        return None, _fail("bad_" + name)
    return list(value), None


# ---------------------------------------------------------------- rules 1 and 2: claims

def _shown(exact):
    """How an exact result ("100/3") is written: (the figure, the figure as it stands in a text). The second has the mark when the figure is
    rounded. 12 places, or 12 significant digits below 1, and never more than forensics.MAX_PLACES (30) places, so a very small value keeps
    fewer digits. (None, None) when the result cannot be written so: a nonzero value that would read 0, or a number too long to read back."""
    value = forensics.parse_number(exact)
    if value is None:
        return None, None
    places = 12
    while places < forensics.MAX_PLACES and abs(value) * 10 ** (places - 11) < 1:
        places += 1
    figure = forensics.decimal_string(value, places)
    back = forensics.parse_number(figure)
    if back is None or (back == 0 and value != 0):
        return None, None
    return figure, figure if back == value else figure + _MARK


def _stands_alone(text, start):
    """True if the figure that begins at `start` is not the end of a longer one. Read backwards, past everything that shows nothing or hardly
    shows. Up to the first of _SPACES only letters, opening brackets and quotes, currency signs and "'`*_=:~≈| may stand: a digit or any other
    sign (minus, plus, point, comma, slash ...) is refused. The first character before those spaces must not be a digit ("1 714.5"). Nothing
    further back is read."""
    space = False
    for ch in reversed(text[:start]):
        kind = unicodedata.category(ch)
        if ch in _SPACES:
            space = True
        elif kind[0] in "CMZ" or ch in _BLANK:              # control and format characters, combining marks, all other white space
            continue
        elif ch.isnumeric():
            return False
        elif space:
            return True
        elif not (ch.isalpha() or ch in "\"'`*_=:~≈|" or kind in ("Ps", "Pi", "Sc")):
            return False
    return True


def _is_rounded_result(text, finding, rounded):
    """True if the figure of this finding is one of `rounded`, the gate's own marked roundings, written in full: same digits, same sign, the
    mark directly after it, no letter or digit directly after the mark, and not the end of a longer figure (_stands_alone). Not checked: words
    and operators that stand apart from the figure ("minus", "- ", "3 * "), and anything else after the mark ("%")."""
    for written in rounded:
        start = finding["position"] - written.startswith("-")           # a finding begins at the first digit, not at the minus
        end = start + len(written)
        if text.startswith(written, start) and not text[end:end + 1].isalnum() and _stands_alone(text, start):
            return True
    return False


def admit_claim(case_id, text, evidence_refs=(), calculations=(), quotes=(), agent="", role="", assumption=False,
                evidence_locators=None) -> dict:
    """Put a claim into the ledger only if it passes the rules.
    - `calculations`: [{"expression": "1200 * 3.5", "claimed": "4200"}]. Each is computed exactly; a wrong or impossible one blocks the claim.
    - Every figure written in the claim must be in the evidence it cites, or be the claimed result of a calculation that checked out.
      A figure nothing supports blocks the claim (even a claim with no evidence at all).
    - `claimed` must be the exact value ("100/3"). A result with more places than the figure holds is written in the text as the gate
      itself rounds it, followed by the mark: "33.333333333333 (rounded)". That is 12 places, or 12 significant digits below 1, with at most
      30 places. Other digits, another sign, no mark, or a digit or sign before it that makes it the end of a longer figure block the claim.
      A nonzero result that would read 0 has no such figure.
    - `quotes`: [{"ref": "E1", "quote": "..."}]. A quote must be in that evidence item (which the claim must cite); otherwise it blocks the claim.
    - `evidence_locators`: a mapping from cited evidence refs to typed positions. Bounds must have been admitted with the evidence item.
    - Limits: a figure passes if it appears anywhere in any cited item (the sign is ignored), and a
      quotation written in the claim is checked only if it is listed in `quotes`.
    - An assumption (assumption=True) skips these checks because it is stored as an assumption and can never support a verdict.
    Returns the ledger's answer plus "checks": what was verified, for the log."""
    case = ledger.get_case(case_id)
    if not case["ok"]:
        return case
    calcs, err = _items(calculations, "calculations")
    if err:
        return err
    quotes_, err = _items(quotes, "quotes")
    if err:
        return err
    refs = list(evidence_refs) if isinstance(evidence_refs, (list, tuple)) else None
    if refs is None or not isinstance(text, str):
        return ledger.add_claim(case_id, text, evidence_refs, agent=agent, role=role, assumption=assumption)
    if evidence_locators is None:
        evidence_locators = {}
    if (type(evidence_locators) is not dict or len(evidence_locators) > ledger.MAX_REFS
            or not all(ledger._ref_ok(ref, "E") and ref in refs for ref in evidence_locators)):
        return _fail("bad_locators")
    if assumption is True:
        out = ledger.add_claim(case_id, text, refs, agent=agent, role=role, assumption=True, evidence_locators=evidence_locators)
        if out["ok"]:
            out["checks"] = [{"kind": "skipped", "reason": "assumption"}]
        return out
    got = ledger.evidence_texts(case_id, refs) if refs else {"ok": True, "texts": {}}
    if not got["ok"]:
        return ledger.add_claim(case_id, text, evidence_refs, agent=agent, role=role, assumption=assumption)      # the ledger says why
    texts = got["texts"]
    unknown = sorted({r for r in refs if r not in texts}, key=lambda r: int(r[1:]))  # every ref was checked by the ledger: E and ASCII digits
    if unknown:
        return _fail("unknown_evidence", unknown=unknown)
    validated_locators = {}
    if evidence_locators:
        admitted = ledger.evidence_bounds(case_id, list(evidence_locators))
        if not admitted["ok"]:
            return admitted
        for ref, locator in evidence_locators.items():
            checked = locators.validate_locator(locator, admitted["bounds"].get(ref))
            if not checked["ok"]:
                return _fail(checked["error"], ref=ref)
            validated_locators[ref] = checked["locator"]
    violations, checks, verified, rounded = [], [], [], []
    checks.extend({"kind": "locator", "ref": ref, "locator": locator} for ref, locator in validated_locators.items())
    for c in calcs:
        expression, claimed = c.get("expression"), c.get("claimed")
        r = forensics.check_equation(expression if isinstance(expression, str) else "", str(claimed) if claimed is not None else "")
        if not r.get("error"):
            exact = forensics.calculate(expression)["exact"]
            figure, written = _shown(exact)
            result = figure or exact                    # a value too small for a figure is given exactly, never as 0
        if r["ok"]:
            verified.append(str(claimed))
            if written != figure:
                rounded.append(written)
            checks.append({"kind": "calculation", "expression": expression, "claimed": str(claimed), "result": result})
        elif r.get("error"):
            violations.append({"code": "calculation_invalid", "expression": expression if isinstance(expression, str) else None, "detail": r.get("detail", r["error"])})
        else:
            violations.append({"code": "calculation_wrong", "expression": expression, "claimed": str(claimed), "computed": result})
    for q in quotes_:
        ref, quote = q.get("ref"), q.get("quote")
        if ref not in texts:
            violations.append({"code": "quote_ref_not_cited", "ref": ref if isinstance(ref, str) else None})
            continue
        r = forensics.find_quote(quote, texts[ref])
        if r.get("found"):
            checks.append({"kind": "quote", "ref": ref, "start": r["start"], "end": r["end"]})
        else:
            violations.append({"code": "quote_not_found", "ref": ref, "detail": r.get("error", "not_in_evidence"), "near": r.get("near")})
    n = (forensics.check_numbers(text, list(texts.values()), computed=verified) if forensics.numbers_in(text)
         else {"ok": True, "checked": 0, "findings": []})            # nothing to compare when the claim writes no figure
    if not n["ok"] and n.get("error"):
        violations.append({"code": "evidence_too_big_to_check"})
    else:
        unverified = [f for f in n["findings"] if not _is_rounded_result(text, f, rounded)]
        for f in unverified:
            violations.append({"code": "unverified_number", "text": f["text"], "position": f["position"]})
        if not unverified:
            checks.append({"kind": "numbers", "checked": n["checked"]})
    if violations:
        return _blocked(violations, checks=checks)
    out = ledger.add_claim(case_id, text, refs, agent=agent, role=role, assumption=assumption,
                           evidence_locators=validated_locators)         # a non-bool value is refused there
    if out["ok"]:
        out["checks"] = checks
    return out


# ---------------------------------------------------------------- rule 3: verdicts

def admit_verdict(case_id, verdict, summary="", votes=None, bench_size=None, basis=()) -> dict:
    """Record a verdict only if it passes the rules.
    - "proven" and "likely" need a bench: `votes` from at least 3 judges (`bench_size` >= 3), the bench must have decided, and it must
      have decided the same verdict; the dissenting judges are recorded from the votes.
    - They also need `basis`: the claims the verdict rests on. Each must exist and be "supported" (an assumption is refused as
      "assumption_as_proof", a claim without evidence as "claim_without_evidence"). The evidence recorded with the verdict is the evidence those claims cite.
    - If the evidence was changed in the database after it was added, only "cannot decide" is allowed.
    - "not proven" and "cannot decide" need no bench or basis, but if votes are given they must agree.
    - Every vote must be one the bench rule counts: an entry that is not a dict, has no judge name, repeats a judge or comes after
      `bench_size` judges blocks the verdict ("votes_not_counted"). Every stored vote is one the bench counted; each is stored as given,
      extra keys and the verdict word included. An unknown word is counted as "cannot decide" but stored as written.
    - An admitted verdict also writes one "verdict" record to the proof log, in the same transaction: both are saved or neither. The record
      holds the verdict and its basis, not the votes or the summary. The answer names it as "log" (its seq and digest).
    The votes and the bench size come from the caller, and a judge is only a name: this checks that the votes add up, but it cannot
    prove that the judges were independent. The court run (C4, #1836) must tie each vote to a separate agent run in the proof log (#1882)."""
    case = ledger.get_case(case_id)
    if not case["ok"]:
        return case
    if verdict not in tokens.VERDICTS:
        return _fail("bad_verdict")
    violations, dissent = [], []
    strong = verdict in ("proven", "likely")
    if votes is not None or strong:
        if votes is None:
            violations.append({"code": "votes_required", "needed": MIN_BENCH})
        elif not isinstance(bench_size, int) or isinstance(bench_size, bool) or bench_size < 1:
            violations.append({"code": "bad_bench_size"})
        else:
            if strong and bench_size < MIN_BENCH:
                violations.append({"code": "bench_too_small", "size": bench_size, "needed": MIN_BENCH})
            skipped, judges = 0, set()
            for vote in votes if isinstance(votes, (list, tuple)) else []:      # the same entries tokens.bench_state skips
                judge = vote.get("judge") if isinstance(vote, dict) else None
                if not isinstance(judge, str) or not judge or judge in judges or len(judges) >= bench_size:
                    skipped += 1
                    continue
                judges.add(judge)
            if skipped:
                violations.append({"code": "votes_not_counted", "count": skipped})      # what is stored must be what was counted
            state = tokens.bench_state(votes, bench_size)
            if not state["decided"]:
                violations.append({"code": "bench_not_decided", "pending": state.get("pending")})
            elif state["verdict"] != verdict:
                violations.append({"code": "verdict_contradicts_votes", "bench": state["verdict"], "verdict": verdict})
            else:
                dissent = state["dissent"]
    evidence = []
    if strong:
        refs = list(basis) if isinstance(basis, (list, tuple)) else None
        if not refs:
            violations.append({"code": "basis_required"})
        else:
            claims = ledger.list_claims(case_id)
            if not claims["ok"]:
                return claims
            by_ref = {c["ref"]: c for c in claims["claims"]}
            for r in sorted(set(refs), key=lambda x: (len(str(x)), str(x))):
                c = by_ref.get(r) if isinstance(r, str) else None
                if c is None:
                    violations.append({"code": "unknown_claim", "claim": r if isinstance(r, str) else None})
                elif c["status"] == "assumption":
                    violations.append({"code": "assumption_as_proof", "claim": r})
                elif c["status"] == "unsupported":
                    violations.append({"code": "claim_without_evidence", "claim": r})
                else:
                    evidence.extend(c["evidence"])
    if verdict != "cannot decide":
        intact = ledger.verify_integrity(case_id)
        if not intact["ok"]:
            return intact
        if not intact["intact"]:
            violations.append({"code": "evidence_changed", "changed": intact["changed"]})
    if violations:
        return _blocked(violations)
    rests_on = sorted(set(basis), key=lambda x: (len(x), x)) if strong else []
    logged = {}

    def log_verdict(cur):
        logged.update(prooflog.append(case_id, "verdict", payload={"verdict": verdict, "basis": rests_on}, cur=cur))
        return logged
    out = ledger.record_verdict(case_id, verdict, summary=summary, votes=votes or (), dissent=dissent, evidence_refs=evidence,          # the ledger removes repeats and puts the ids in order
                                after_write=log_verdict)
    if out["ok"]:
        out["dissent"] = dissent
        out["basis"] = rests_on
        out["log"] = {"seq": logged["seq"], "digest": logged["digest"]}
    return out


# ---------------------------------------------------------------- audit

def audit_case(case_id) -> dict:
    """Look at a whole case for things that should never be there: evidence changed since it was added; a verdict of "proven" or
    "likely" with no supported claim in the case. Also counts claims that cannot support anything. An empty list means only that none
    of these were found."""
    f = ledger.case_file(case_id)
    if not f["ok"]:
        return f
    intact = ledger.verify_integrity(case_id)
    problems = []
    if intact["ok"] and not intact["intact"]:
        problems.append({"code": "evidence_changed", "changed": intact["changed"]})
    supported = [c for c in f["claims"] if c["status"] == "supported"]
    v = f["verdict"]
    if v and v["verdict"] in ("proven", "likely") and not supported:
        problems.append({"code": "verdict_without_supported_claim"})
    if v and v["verdict"] in ("proven", "likely") and not v["evidence"]:
        problems.append({"code": "verdict_without_evidence"})
    return {"ok": True, "problems": problems, "claims": {"supported": len(supported), "unsupported": sum(1 for c in f["claims"] if c["status"] == "unsupported"),
                                                         "assumption": sum(1 for c in f["claims"] if c["status"] == "assumption")}}
