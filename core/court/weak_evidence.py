"""Offline known-answer weak-evidence comparison (issue #1935)."""
import argparse
import json

from core.court import experiments

WEAK_VERDICTS = frozenset(("not proven", "cannot decide"))
STRONG_VERDICTS = frozenset(("proven", "likely"))


def compare(cases, executors, *, seed=1935):
    """Run each provided C6 executor on the same weak cases and seed."""
    checked = experiments.validate_cases(cases)
    if not checked["ok"]:
        return checked
    if any(case["expected"]["verdict"] not in WEAK_VERDICTS for case in checked["cases"]):
        return {"ok": False, "error": "not_a_weak_evidence_case"}
    if (not isinstance(executors, dict) or set(executors) != set(experiments.MODES)
            or not all(callable(executors[mode]) for mode in experiments.MODES)):
        return {"ok": False, "error": "expected_three_executors"}
    arms = {}
    for mode in experiments.MODES:
        report = experiments.run_experiment(checked["cases"], executors[mode], mode=mode, seed=seed)
        if not report["ok"]:
            return report
        overclaims = [row["case_id"] for row in report["cases"] if row["verdict"] in STRONG_VERDICTS]
        scored = report["summary"]["scored"]
        arms[mode] = {
            "false_accusation_rate": len(overclaims) / scored if scored else None,
            "false_accusations": len(overclaims),
            "false_accusation_case_ids": overclaims,
            "scored": scored,
            "total": report["summary"]["total"],
            "unscored_errors": report["summary"]["errors"],
            "experiment": report,
        }

    return {"ok": True, "kind": "court_weak_evidence_report", "version": 1, "seed": seed,
            "arms": arms}


def main(argv=None):
    """Run the offline abstention fixture under all three arm labels."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", help="maintainer-approved known-answer JSON file")
    parser.add_argument("--seed", type=int, default=1935)
    args = parser.parse_args(argv)
    loaded = experiments.load_cases(args.cases)
    report = loaded if not loaded["ok"] else compare(
        loaded["cases"], dict.fromkeys(experiments.MODES, experiments.cannot_decide_executor), seed=args.seed)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if report["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
