"""Offline known-answer coverage for the first court run loop (#2287, #2293).

The scorer is intentionally separate from run_case: a closed package means its own questions were checked,
not that the thinker found every required sub-problem. The rubric belongs to the evaluator, never an agent.
This counts exact, predeclared text aliases and required evidence; it does not judge arbitrary language.
"""
from core.court import ledger, run

MAX_TARGETS = run.MAX_QUESTIONS
MAX_ALIASES = 20


def _fail(code):
    return {"ok": False, "error": code}


def _normal(text):
    if not isinstance(text, str) or len(text) > ledger.MAX_TEXT or not text.strip():
        return None
    return " ".join(text.split()).casefold()


def _refs(values, prefix, limit):
    return (isinstance(values, list) and len(values) <= limit
            and all(ledger._ref_ok(ref, prefix) for ref in values)
            and len(set(values)) == len(values))


def score(rubric, result, claims):
    """Score only the refs returned by run_case against a synthetic, independently authored rubric.

    A target has an id, one or more accepted text aliases and nonempty required evidence ids.
    Extra evidence is allowed. Only a supported ledger claim with the required citations counts.
    Each target can contribute once; other returned claims are classified and counted as useless
    for this rubric. Missing or malformed execution/ledger data is an error, not a zero score.
    No case is mutated, no database is read, and no model is called.
    """
    if not isinstance(rubric, list) or not 0 < len(rubric) <= MAX_TARGETS:
        return _fail("bad_rubric")
    aliases, targets = {}, {}
    for target in rubric:
        if not isinstance(target, dict) or set(target) != {"id", "answers", "evidence"}:
            return _fail("bad_rubric")
        ident, answers, evidence = target["id"], target["answers"], target["evidence"]
        if (not isinstance(ident, str) or not 0 < len(ident) <= 64
                or not ident.isascii() or not all(c.isalnum() or c in "-_" for c in ident)
                or ident in targets or not isinstance(answers, list)
                or not 0 < len(answers) <= MAX_ALIASES
                or not evidence or not _refs(evidence, "E", ledger.MAX_REFS)):
            return _fail("bad_rubric")
        targets[ident] = set(evidence)
        for text in answers:
            key = _normal(text)
            if key is None or key in aliases:
                return _fail("bad_rubric")
            aliases[key] = ident
    if (not isinstance(result, dict) or result.get("ok") is not True
            or result.get("state") not in ("closed", "cannot decide")
            or not _refs(result.get("claims"), "C", run.MAX_QUESTIONS)):
        return _fail("bad_run")
    selected = result["claims"]
    if result["state"] == "closed" and not selected:
        return _fail("bad_run")
    if not isinstance(claims, list) or len(claims) > ledger.MAX_LIST:
        return _fail("bad_ledger")
    rows = {}
    for row in claims:
        if not isinstance(row, dict) or not ledger._ref_ok(row.get("ref"), "C") or row["ref"] in rows:
            return _fail("bad_ledger")
        rows[row["ref"]] = row
    if any(ref not in rows for ref in selected):
        return _fail("missing_claim")
    covered, useless = {}, []
    for ref in selected:
        row = rows[ref]
        text, refs, status = _normal(row.get("text")), row.get("evidence"), row.get("status")
        if (text is None or not _refs(refs, "E", ledger.MAX_REFS)
                or status not in ("supported", "unsupported", "assumption")):
            return _fail("bad_ledger")
        ident = aliases.get(text)
        if status != "supported":
            reason = "not_supported"
        elif ident is None:
            reason = "unexpected_text"
        elif not targets[ident].issubset(refs):
            reason = "missing_required_evidence"
        elif ident in covered:
            reason = "duplicate_target"
        else:
            covered[ident] = ref
            continue
        useless.append({"ref": ref, "reason": reason})
    missed = sorted(set(targets) - set(covered))
    return {
        "ok": True, "kind": "court_known_claim_coverage", "version": 1,
        "run_state": result["state"], "expected": len(targets), "covered": len(covered),
        "covered_claims": dict(sorted(covered.items())), "missed": len(missed),
        "missed_targets": missed, "returned": len(selected), "useless": len(useless),
        "useless_claims": useless,
        "coverage": len(covered) / len(targets),
        "precision": len(covered) / len(selected) if selected else None,
    }
