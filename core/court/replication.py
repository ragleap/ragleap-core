"""Blind independent replication of a court run (issue #1927, uses the C6 kit in experiments.py).

Plain code: no network, no database, no files except the CLI's inputs, and no model of its own. A second run
receives the same cases as the first, through its own `run_experiment` call, and never the first run's claims,
votes or verdict: the kit hands an executor only the case input. `agreement` then compares the two saved reports
case by case. Disagreement is a result to report and a signal to ask for more evidence, never an error to hide.
Every function returns a dictionary with `ok` and never raises on bad input.

Not compared yet: "same missing evidence", because the executor contract has no field for it (that comes with
C11, #1846).
"""
import argparse
import copy
import json
import sys

from core.court import experiments

KNOWN_ANSWER_OUTCOMES = ("both_correct", "both_wrong_same", "both_wrong_different", "split")
ANSWER_OUTCOMES = KNOWN_ANSWER_OUTCOMES + ("missing", "error", "not_applicable")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _cited(case):
    """The evidence refs a scored case's claims cite, or None when that run reported no claims."""
    claims = case.get("claims")
    if not isinstance(claims, list):
        return None
    refs = set()
    for claim in claims:
        if not isinstance(claim, dict) or not isinstance(claim.get("evidence_refs"), list):
            return None
        refs.update(r for r in claim["evidence_refs"] if isinstance(r, str))
    return sorted(refs)


def _model(report):
    config = report.get("config")
    model = config.get("model") if isinstance(config, dict) else None
    return model if isinstance(model, str) and model else None


def _known_answer(first, second):
    if first["correct_verdict"] and second["correct_verdict"]:
        return "both_correct"
    if not first["correct_verdict"] and not second["correct_verdict"]:
        return "both_wrong_same" if first["verdict"] == second["verdict"] else "both_wrong_different"
    return "split"


def _answer_status(case):
    """Recompute the answer score from the saved answer, not its stored verdict or score."""
    if case["status"] == "error":
        return "error"
    expected, answer = case.get("expected_answer"), case.get("answer")
    if expected is None:
        return "not_applicable"
    if answer is None or not answer.strip():
        return "missing"
    return "correct" if experiments._answers_match(answer, expected, case.get("expected_answer_policy")) else "wrong"


def _answer_agreement(first, second):
    """Compare the actual answers separately from the legacy verdict-only counters."""
    f, s = _answer_status(first), _answer_status(second)
    same = None
    if "error" in (f, s):
        outcome = "error"
    elif "not_applicable" in (f, s):
        outcome = "not_applicable"
    elif "missing" in (f, s):
        outcome = "missing"
    else:
        same = experiments._same_answers(first["answer"], second["answer"], first.get("expected_answer_policy"))
        if f == s == "correct":
            outcome = "both_correct"
        elif f == s == "wrong":
            outcome = "both_wrong_same" if same else "both_wrong_different"
        else:
            outcome = "split"
    return {"first": f, "second": s, "same_answer": same, "outcome": outcome}


def _answer_summary(rows):
    """Count all pair outcomes, but exclude unavailable answers from the agreement rate."""
    compared = [r for r in rows if r["same_answer"] is not None]
    same = sum(r["same_answer"] is True for r in compared)
    return {
        **{outcome: sum(r["outcome"] == outcome for r in rows) for outcome in ANSWER_OUTCOMES},
        "compared": len(compared), "same_answer": same,
        "agreement_rate": same / len(compared) if compared else None,
    }


def agreement(first, second):
    """Compare two saved `court_experiment_report`s of the same cases. Neither input is changed.
    Only cases scored on both sides count toward agreement; an error on either side is counted apart."""
    checked = []
    for side, report in (("first", first), ("second", second)):
        if experiments._check_report(report) is None:
            return _fail("bad_report", side=side)
        checked.append({c["case_id"]: c for c in copy.deepcopy(report["cases"])})
    fmap, smap = checked
    if experiments._report_scoring_version(first) != experiments._report_scoring_version(second):
        return _fail("case_mismatch", field="answer_scoring_version")
    if set(fmap) != set(smap):
        return _fail("case_mismatch", only_first=sorted(set(fmap) - set(smap)), only_second=sorted(set(smap) - set(fmap)))

    rows = []
    for cid in sorted(fmap):
        f, s = fmap[cid], smap[cid]
        if experiments._expected_identity(f) != experiments._expected_identity(s):
            return _fail("case_mismatch", case_id=cid)
        both = f["status"] == "scored" and s["status"] == "scored"
        row = {"case_id": cid, "both_scored": both, "verdict_first": f["verdict"], "verdict_second": s["verdict"],
               "same_verdict": None, "same_cited_evidence": None, "known_answer": None,
               "answer_agreement": _answer_agreement(f, s)}
        if both:
            row["same_verdict"] = f["verdict"] == s["verdict"]
            cf, cs = _cited(f), _cited(s)
            row["same_cited_evidence"] = None if cf is None or cs is None else cf == cs
            row["known_answer"] = _known_answer(f, s)
        rows.append(row)

    scored = [r for r in rows if r["both_scored"]]
    compared = [r for r in scored if r["same_cited_evidence"] is not None]
    same = sum(1 for r in scored if r["same_verdict"])
    summary = {
        "total": len(rows), "both_scored": len(scored),
        "errors_first": sum(1 for c in fmap.values() if c["status"] == "error"),
        "errors_second": sum(1 for c in smap.values() if c["status"] == "error"),
        "same_verdict": same, "verdict_agreement_rate": same / len(scored) if scored else None,
        "disagreement_case_ids": [r["case_id"] for r in scored if not r["same_verdict"]],
        "cited_evidence_compared": len(compared),
        "same_cited_evidence": sum(1 for r in compared if r["same_cited_evidence"]),
    }
    for outcome in KNOWN_ANSWER_OUTCOMES:
        summary[outcome] = sum(1 for r in scored if r["known_answer"] == outcome)
    summary["answer_agreement"] = _answer_summary([r["answer_agreement"] for r in rows])
    mf, ms = _model(first), _model(second)
    return {"ok": True, "kind": "court_replication_agreement", "version": experiments.REPORT_VERSION,
            "first": {"mode": first["mode"], "seed": first["seed"], "model": mf},
            "second": {"mode": second["mode"], "seed": second["seed"], "model": ms},
            "same_model": None if mf is None or ms is None else mf == ms,
            "cases": rows, "summary": summary}


def replicate(cases, first_executor, second_executor, *, mode="single_agent", seed=0,
              first_config=None, second_config=None):
    """Run the same cases twice, blind, and compare. Each run is its own `run_experiment` call with its own
    report, config and token totals; the second executor never receives anything the first one produced."""
    for executor in (first_executor, second_executor):
        if not callable(executor):
            return _fail("bad_executor")
    first = experiments.run_experiment(cases, first_executor, mode=mode, seed=seed, config=first_config)
    if not first["ok"]:
        return first
    second = experiments.run_experiment(cases, second_executor, mode=mode, seed=seed, config=second_config)
    if not second["ok"]:
        return second
    return {"ok": True, "kind": "court_replication", "version": experiments.REPORT_VERSION,
            "first": first, "second": second, "agreement": agreement(first, second)}


def main(argv=None):
    """Compare two saved experiment reports. Exit 0 when the comparison happened, 2 when the inputs could not be used;
    disagreement is a result, not a failure."""
    parser = argparse.ArgumentParser(description="AI court: agreement between two blind runs of the same cases.")
    parser.add_argument("first", help="saved court_experiment_report JSON")
    parser.add_argument("second", help="saved court_experiment_report JSON from an independent run")
    args = parser.parse_args(argv)
    reports = []
    for path in (args.first, args.second):
        data, error = experiments._read_json(path)
        if error:
            print(json.dumps(error, indent=2))
            return 2
        reports.append(data)
    result = agreement(*reports)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    sys.exit(main())
