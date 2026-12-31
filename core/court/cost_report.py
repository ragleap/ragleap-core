"""Cost measures over saved experiment reports (#2083 part 2, part of #2079).

Plain code, standard library only, and it only READS reports written by core/court/experiments.py (the reports are never
changed). Every number is recomputed from the per-case results, never from a summary stored in the file. Rules kept:
- missing is not zero: a total is None unless every scored case reported it, and a division by nothing is None;
- a "supported" claim is one that cites at least one evidence item. Whether the citation is RIGHT is not decided here;
  cases with a cited id that is not in the evidence are counted apart;
- compare() puts the token change next to the change in what was verified, so a saving that lost coverage is flagged,
  and a saving whose coverage cannot be measured is not called a saving.
Reports made with fake executors say nothing about real models.
"""
from core.court import experiments


def _whole(v):
    return type(v) is int and v >= 0


def _bool_or_none(v):
    return v is None or type(v) is bool


def _cases(report):
    """The per-case results this module reads, or None if the report does not keep the shape run_experiment writes."""
    if (not isinstance(report, dict) or report.get("ok") is not True or report.get("kind") != "court_experiment_report"
            or report.get("version") != experiments.REPORT_VERSION or report.get("mode") not in experiments.MODES):
        return None
    scoring_version = experiments._report_scoring_version(report)
    cases = report.get("cases")
    if scoring_version is None or not isinstance(cases, list) or not cases or len(cases) > experiments.MAX_CASES:
        return None
    seen = set()
    for c in cases:
        if not (isinstance(c, dict) and isinstance(c.get("case_id"), str) and c["case_id"] not in seen
                and c.get("status") in ("scored", "error") and isinstance(c.get("expected_verdict"), str)
                and _bool_or_none(c.get("correct_verdict")) and _bool_or_none(c.get("correct_answer"))
                and all(c.get(f) is None or _whole(c.get(f)) for f in ("tokens_in", "tokens_out", "unsupported_claims"))
                and (c.get("claims") is None or isinstance(c["claims"], list))
                and (c.get("wrong_citations") is None or isinstance(c["wrong_citations"], list))):
            return None
        if not experiments._report_policy_valid(c, scoring_version):
            return None
        claims, unsupported = c.get("claims"), c.get("unsupported_claims")
        if (claims is None) != (unsupported is None) or (claims is not None and unsupported > len(claims)):
            return None
        seen.add(c["case_id"])
    return cases


def _sum_if_all(scored, value):
    values = [value(c) for c in scored]
    return sum(values) if scored and all(v is not None for v in values) else None


def _per(total, count):
    return total / count if total is not None and count else None


def measures(report):
    cases = _cases(report)
    if cases is None:
        return {"ok": False, "error": "bad_report"}
    scored = [c for c in cases if c["status"] == "scored"]
    tokens = _sum_if_all(scored, lambda c: None if c["tokens_in"] is None or c["tokens_out"] is None
                         else c["tokens_in"] + c["tokens_out"])
    supported = _sum_if_all(scored, lambda c: None if c["claims"] is None else len(c["claims"]) - c["unsupported_claims"])
    verdicts = sum(1 for c in scored if c["correct_verdict"] is True)
    answers = sum(1 for c in scored if experiments._report_answer_correct(c, experiments._report_scoring_version(report)) is True)
    return {"ok": True, "cases": len(cases), "scored": len(scored), "errors": len(cases) - len(scored),
            "tokens": tokens, "supported_claims": supported,
            "unsupported_claims": _sum_if_all(scored, lambda c: c["unsupported_claims"]),
            "correct_verdicts": verdicts, "correct_answers": answers,
            "cases_with_wrong_citations": sum(1 for c in scored if c["wrong_citations"]),
            "tokens_per_supported_claim": _per(tokens, supported),
            "tokens_per_correct_verdict": _per(tokens, verdicts),
            "tokens_per_correct_answer": _per(tokens, answers)}


_COVERAGE = ("supported_claims", "correct_verdicts", "correct_answers")


def compare(before, after):
    """The token change next to the change in coverage. verdict is one of: saving, saving_with_loss,
    saving_coverage_unknown, cost_increase, no_change, unmeasurable."""
    b, a = measures(before), measures(after)
    for side, m in (("before", b), ("after", a)):
        if not m["ok"]:
            return {"ok": False, "error": "bad_report", "side": side}
    if experiments._report_scoring_version(before) != experiments._report_scoring_version(after):
        return {"ok": False, "error": "case_mismatch", "field": "answer_scoring_version"}
    bmap = {c["case_id"]: experiments._expected_identity(c) for c in before["cases"]}
    amap = {c["case_id"]: experiments._expected_identity(c) for c in after["cases"]}
    if bmap != amap:
        return {"ok": False, "error": "case_mismatch"}
    # Totals from different scored cases have no comparable denominator. Keep the single-report measures
    # for diagnosis, but do not turn a missing case into a saving (or a recovered case into an increase).
    bscored = {c["case_id"] for c in before["cases"] if c["status"] == "scored"}
    ascored = {c["case_id"] for c in after["cases"] if c["status"] == "scored"}
    deltas = {k: (a[k] - b[k] if bscored == ascored and a[k] is not None and b[k] is not None else None)
              for k in ("tokens",) + _COVERAGE}
    lost = [k for k in _COVERAGE if deltas[k] is not None and deltas[k] < 0]
    unknown = [k for k in _COVERAGE if deltas[k] is None]
    if deltas["tokens"] is None:
        verdict = "unmeasurable"
    elif deltas["tokens"] > 0:
        verdict = "cost_increase"
    elif deltas["tokens"] == 0:
        verdict = "no_change"
    elif lost:
        verdict = "saving_with_loss"
    elif unknown:
        verdict = "saving_coverage_unknown"
    else:
        verdict = "saving"
    return {"ok": True, "verdict": verdict, "lost": lost, "unknown": unknown, "deltas": deltas,
            "before": b, "after": a}
