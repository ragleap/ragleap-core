"""Offline abstention measures over saved court experiment reports (#2516).

A benchmark's expected verdict defines decidability, not the system's reason for
stopping. No reason here proves that a real-world question is undecidable.
"""
import argparse
import json
import math

from core.court import agreement, experiments

ABSTAIN = "cannot decide"
OUTCOMES = ("decidable_right", "decidable_wrong", "needless", "undecidable_answered", "justified")
GROUPS = ("evidence_missing", "solver_disagreement", "check_refused", "system_limit", "unknown")
# Keep the categories explicit: an unknown reason must never be interpreted as missing evidence.
_REASONS = {
    "evidence_missing": {
        "missing_evidence", "evidence_requested",
    },
    "solver_disagreement": {
        "second_disagrees", "replication_disagrees", "replication_differs",
        "bench_not_decided", "verdict_contradicts_votes",
    },
    "check_refused": {
        "bad_calculation", "calculation_invalid", "calculation_wrong", "unverified_number",
        "quote_ref_not_cited", "quote_not_found", "unknown_evidence", "bad_refs", "bad_locators",
        "bad_calculations", "bad_quotes", "bad_assumption", "bad_formula", "does_not_answer",
        "irrelevant_answer", "relevance_unverified", "value_claim_mismatch", "critic_question_open",
        "check_not_passed", "figures_not_checked", "figures_count_differs", "claim_unsupported",
        "no_evidence", "no_citation", "no_locator", "citation_without_locator", "evidence_not_in_file",
        "evidence_changed", "question_open", "claim_is_assumption", "claim_is_unsupported",
        "claim_admitted_assumption", "claim_unanswered", "conclusion_outside_package",
        "conclusion_rests_on_assumption", "assumption_as_proof", "claim_without_evidence",
        "judge_independence_unverified", "votes_required", "votes_not_counted", "bad_bench_size",
        "bench_too_small", "basis_required", "verdict_needs_evidence",
    },
    "system_limit": {
        "no_answer", "no_reply", "too_long", "result_cannot_be_shown", "unfilled_result",
        "evidence_too_big_to_check", "no_agent", "unreadable_case", "no_claims", "unknown_claim",
        "claim_not_in_ledger", "claim_row_malformed", "no_conclusion", "unsupported_after_round_limit",
        "replication_missing", "replication_not_supplied", "replication_case_not_found", "replication_not_scored",
        "case_paused", "case_stopped", "bad_request", "agent_exists", "unknown_template", "bad_package",
        "package_stopped", "parent_not_allowed", "no_expected_output", "no_accept_check", "duplicate",
        "recursion", "too_deep", "too_wide", "too_many_live", "too_many_total", "over_budget",
        "out_of_time", "spawn_rate", "bad_templates", "bad_now", "no_generic", "too_complex", "rods_refused",
        "not_defined", "too_big", "bad_budget", "bad_weights", "bad_count", "bad_evidence",
        "bad_catalogue", "bad_packages", "bad_owners", "database", "not_found", "case_not_open",
        "bad_id", "bad_result", "bad_range", "chain_broken", "length_mismatch", "head_mismatch",
        "critic_failed", "bad_text", "bad_agent", "bad_role", "bad_name", "bad_registry",
    },
}


def reason_group(reason):
    """Map a reason code (or a known run prefix) without copying its free text."""
    if not isinstance(reason, str):
        return "unknown"
    # roles.build uses this exact fallback on a failed model call. Other
    # "missing: ..." payloads are free text (could be time, another look, or
    # evidence); don't turn them into evidence claims.
    if reason == "missing: a usable reply from a model":
        return "system_limit"
    if reason.startswith("missing: "):
        return "unknown"
    for prefix in ("refused: ", "package: ", "no_plan: "):
        if reason.startswith(prefix):
            reason = reason[len(prefix):]
            break
    return next((group for group, codes in _REASONS.items() if reason in codes), "unknown")


def causes(result):
    """Classify blockers from a native run_case or agreement.decide result.

    Several independent blockers may coexist; preserve each group once.
    Strategy annotations are not blockers. No trace or no stated cause is unknown.
    """
    if not isinstance(result, dict) or result.get("ok") is not True or result.get("state") != ABSTAIN:
        return ["unknown"]
    groups = set()
    opens = result.get("open")
    if isinstance(opens, list):
        for item in opens:
            reasons = item.get("why") if isinstance(item, dict) else None
            if not isinstance(reasons, list) or not reasons:
                groups.add("unknown")
                continue
            for reason in reasons:
                if isinstance(reason, str) and reason.startswith("strategy: "):
                    continue
                groups.add(reason_group(reason))
    if isinstance(result.get("verdict_refused"), list):
        groups.update(reason_group(reason) for reason in result["verdict_refused"])
    answers = result.get("answers")
    if isinstance(answers, list):
        values = []
        for answer in answers:
            if not isinstance(answer, dict):
                groups.add("unknown")
                continue
            why, value = answer.get("why"), answer.get("value")
            if why:
                groups.add(reason_group(why))
            elif isinstance(value, str) and value:
                values.append(value)
            else:
                groups.add("unknown")
        # Equality is the same numerical/text rule the agreement engine uses.
        if len(values) > 1 and any(not agreement._same(values[0], v) for v in values[1:]):
            groups.add("solver_disagreement")
        # All solvers explicitly abstaining provides no cause from agreement.
        elif values and all(v == ABSTAIN for v in values):
            groups.add("unknown")
    return [group for group in GROUPS if group in groups] or ["unknown"]


def stop_trace(result):
    """Keep only group labels in the existing optional trace field."""
    return {"abstention_causes": causes(result)}


def _trace_causes(trace):
    if isinstance(trace, dict) and "abstention_causes" in trace:
        groups = trace["abstention_causes"]
        if not isinstance(groups, list) or not groups:
            return ["unknown"]
        found = {group if isinstance(group, str) and group in GROUPS else "unknown" for group in groups}
        return [group for group in GROUPS if group in found]
    if trace == [{"step": "fixture_executor", "reason": "no model configured"}]:
        return ["system_limit"]
    return causes(trace)


def _rate(numerator, denominator):
    return {"numerator": numerator, "denominator": denominator,
            "rate": numerator / denominator if denominator else None}


def _validated(report):
    if (not isinstance(report, dict) or type(report.get("version")) is not int
            or not isinstance(report.get("cases"), list)
            or not 1 <= len(report["cases"]) <= experiments.MAX_CASES):
        return None
    checked = experiments._check_report(report)
    if checked is None:
        return None
    for raw, case in zip(report["cases"], checked):
        if case["status"] == "scored":
            if case["verdict"] not in experiments.VERDICTS:
                return None
        elif any(raw.get(f) is not None for f in ("verdict", "answer", "correct_verdict", "correct_answer")):
            return None
        if case["status"] == "scored" and case["expected_answer"] is not None and case["correct_answer"] is None:
            return None
    return checked


def measures(report):
    """Recompute five mutually exclusive groups and four rates; errors are not scored."""
    checked = _validated(report)
    if checked is None:
        return {"ok": False, "error": "bad_report"}
    by_id = {case["case_id"]: case for case in report["cases"]}
    counts = dict.fromkeys(OUTCOMES, 0)
    cause_counts = dict.fromkeys(GROUPS, 0)
    rows, errors = [], 0
    for case in checked:
        if case["status"] == "error":
            errors += 1
            continue
        expected, actual = case["expected_verdict"], case["verdict"]
        if actual == ABSTAIN:
            outcome = "justified" if expected == ABSTAIN else "needless"
            trace = by_id[case["case_id"]].get("trace")
            # The bundled fixture uses a known no-model annotation; don't guess
            # at arbitrary prose or reconstruct discarded historic stop reasons.
            why = _trace_causes(trace)
            for group in why:
                cause_counts[group] += 1
        else:
            why = []
            if expected == ABSTAIN:
                outcome = "undecidable_answered"
            elif actual == expected and (case["expected_answer"] is None or case["correct_answer"] is True):
                outcome = "decidable_right"
            else:
                outcome = "decidable_wrong"
        counts[outcome] += 1
        rows.append({"case_id": case["case_id"], "outcome": outcome, "causes": why})
    right, wrong, needless, unsafe, justified = (counts[k] for k in OUTCOMES)
    given = right + wrong + unsafe
    return {"ok": True, "scored": len(rows), "errors": errors, "counts": counts, "cases": rows,
            "cause_counts": cause_counts, "rates": {
                "given_answers_correct": _rate(right, given),
                "decidable_correct": _rate(right, right + wrong + needless),
                "abstention_justified": _rate(justified, justified + needless),
                "undecidable_stopped": _rate(justified, justified + unsafe),
            },
            # Exact one-sided 95% binomial upper bound for zero observed errors.
            "zero_wrong_upper_95": ({"wrong": 0, "given_answers": given,
                                    "upper_rate": -math.expm1(math.log(.05) / given)}
                                   if given and wrong + unsafe == 0 else None)}


def main(argv=None):
    """Print a JSON diagnostic for one saved report, with no model or database calls."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", help="saved court_experiment_report JSON")
    args = parser.parse_args(argv)
    report, error = experiments._read_json(args.report)
    result = error or measures(report)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
