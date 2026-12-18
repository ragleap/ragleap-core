"""Offline known-answer weak-evidence comparison (issue #1935)."""
import argparse
import json

from core.court import experiments

WEAK_VERDICTS = ("not proven", "cannot decide")                    # tuples: a verdict need not be hashable
STRONG_VERDICTS = ("proven", "likely")


def _said_strong(output):
    """Whether a raw answer's verdict is a strong word once case, spacing and trailing full stops are ignored."""
    try:
        verdict = output.get("verdict") if isinstance(output, dict) else None
        return isinstance(verdict, str) and " ".join(verdict.split()).casefold().rstrip(". ") in STRONG_VERDICTS
    except Exception:                                              # unreadable: the kit decides what the row becomes
        return False


class _Listener:
    """Pass an executor's answers to the kit untouched and remember which case ids got a strong verdict word."""

    def __init__(self, executor):
        self.executor = executor
        self.__name__ = getattr(executor, "__name__", None) or type(executor).__name__    # the name the kit records
        self.strong_ids = set()

    def __call__(self, case_input, config):
        case_id = case_input["id"]                                 # read first: the executor may change its copy
        output = self.executor(case_input, config)
        if _said_strong(output):
            self.strong_ids.add(case_id)
        return output


def _rate_note(claims, scored):
    """What the refused strong claims mean for the rate, or None if there are none."""
    if not claims:
        return None
    refused = "%d refused answer%s that said `proven` or `likely`" % (claims, "" if claims == 1 else "s")
    if not scored:
        return "There is no rate: nothing was scored. The run had %s." % refused
    return "The rate is an optimistic bound: it leaves out %s." % refused


def compare(cases, executors, *, seed=1935):
    """Run each provided C6 executor on the same weak cases and seed.

    The rate covers scored answers only. Answers the kit refused are counted apart when their verdict
    said `proven` or `likely`; nothing else is read from them and none of their text is kept."""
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
        listener = _Listener(executors[mode])
        report = experiments.run_experiment(checked["cases"], listener, mode=mode, seed=seed)
        if not report["ok"]:
            return report
        overclaims = [row["case_id"] for row in report["cases"] if row["verdict"] in STRONG_VERDICTS]
        refused = [row["case_id"] for row in report["cases"]
                   if row["status"] == "error" and row["case_id"] in listener.strong_ids]
        scored = report["summary"]["scored"]
        arms[mode] = {
            "false_accusation_rate": len(overclaims) / scored if scored else None,
            "false_accusation_rate_note": _rate_note(len(refused), scored),
            "false_accusations": len(overclaims),
            "false_accusation_case_ids": overclaims,
            "scored": scored,
            "total": report["summary"]["total"],
            "unscored_errors": report["summary"]["errors"],
            "unscored_strong_claims": len(refused),
            "unscored_strong_claim_case_ids": refused,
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
