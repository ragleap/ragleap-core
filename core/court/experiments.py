"""The experiment kit of the AI court (stage C6, issue #1838, rules in docs/ai-court.md).

Known-answer benchmark cases are played through an executor and scored in plain code. No network, no
database, no model of its own: the executor is passed in as a function, the same way `tokens.run_ladder`
takes models (stage C4, the court run, and C7, real runs, are not built yet, so there is nothing real to
call). Every function returns a plain dict with "ok" and never raises on bad input.

The rules the kit keeps for itself:
- a case looks like a case file (see ledger.py): a question, rules of proof, a token budget and evidence
  items (E1, E2 ... with kind and reliability); the expected verdict and answer are kept apart from the
  case and are never passed to the executor;
- verdicts are the court's (`tokens.VERDICTS`); an expected answer is compared exactly after folding case
  and spacing, or exactly as a number (`forensics.parse_number`) when both sides are numbers; nothing here
  judges meaning;
- missing is not zero: tokens, claims and citations an executor did not report stay `None`, never 0, and a
  score whose denominator is empty is `None`, never a made-up number;
- a failed executor is an error, not a wrong answer: it is counted apart and left out of the accuracy;
- runs are reproducible in their answers: cases run in case-id order, each case gets a seed derived from
  the run seed and its id, and the executor gets its own copy of the input. Durations are measured, so
  they are the one part of a report that changes between repeats. A seed does not make a real model
  deterministic across providers or versions; that is why the run records its configuration.
"""
import argparse
import copy
import hashlib
import json
import time
from pathlib import Path

from core.court import ledger
from core.court.forensics import parse_number
from core.court.tokens import VERDICTS, cited_ids

MODES = ("single_agent", "review_panel", "full_court")
REPORT_VERSION = 1
MAX_CASES = 1000
MAX_CASE_ID = 64
MAX_TITLE = ledger.MAX_TITLE
MAX_TEXT = ledger.MAX_TEXT
MAX_SOURCE = ledger.MAX_SOURCE
MAX_CONTENT = 50000
MAX_ANSWER = 500
MAX_CLAIMS = ledger.MAX_REFS
DEFAULT_CASES = Path(__file__).resolve().parents[2] / "benchmarks" / "court_cases.json"
_CASE_FIELDS = {"id", "title", "question", "rules_of_proof", "token_budget", "evidence", "expected", "metadata"}
_EVIDENCE_FIELDS = {"ref", "content", "kind", "source", "reliability"}
_EXPECTED_FIELDS = {"verdict", "answer"}


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _whole(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _text(value, limit, required=False):
    if not isinstance(value, str) or len(value) > limit:
        return None
    if required and not value.strip():
        return None
    return value


def _case_id_ok(value):
    return (isinstance(value, str) and 1 <= len(value) <= MAX_CASE_ID
            and (value[0].isalnum() and value[0].isascii())
            and all((c.isalnum() and c.isascii()) or c in "-_" for c in value))


def _ref_ok(ref):
    return isinstance(ref, str) and 1 < len(ref) <= 12 and ref[:1] == "E" and ref[1:].isdigit() and ref[1:] == str(int(ref[1:])) and int(ref[1:]) > 0


def _ref_sort(refs):
    def key(ref):
        return (0, int(ref[1:]), "") if _ref_ok(ref) else (1, 0, str(ref))
    return sorted(refs, key=key)


def _jsonable(value):
    try:
        json.dumps(value)
        return True
    except (TypeError, ValueError):
        return False


# ---------------------------------------------------------------- benchmark cases

def validate_case(case):
    """Check one benchmark case and return it normalised: {"ok": True, "case": ...} or {"ok": False, "error": code}.
    Evidence items without a ref are given the first unused E-number, in order. The caller's dict is not changed."""
    if not isinstance(case, dict):
        return _fail("bad_case")
    extra = sorted((k for k in case if k not in _CASE_FIELDS), key=str)
    if extra:
        return _fail("unexpected_field", field=str(extra[0]))
    case_id = case.get("id")
    if not _case_id_ok(case_id):
        return _fail("bad_case_id")
    title = _text(case.get("title"), MAX_TITLE, True)
    question = _text(case.get("question"), MAX_TEXT, True)
    if title is None or question is None:
        return _fail("bad_case_text")
    rules = _text(case.get("rules_of_proof", ""), MAX_TEXT)
    if rules is None:
        return _fail("bad_case_text")
    budget = case.get("token_budget", 0)
    if not _whole(budget) or budget > ledger.MAX_BUDGET:
        return _fail("bad_budget")
    raw_evidence = case.get("evidence", [])
    if not isinstance(raw_evidence, (list, tuple)) or len(raw_evidence) > ledger.MAX_LIST:
        return _fail("bad_evidence")
    evidence, used_refs, used_content = [], set(), set()
    for item in raw_evidence:
        if not isinstance(item, dict) or any(k not in _EVIDENCE_FIELDS for k in item):
            return _fail("bad_evidence")
        content = _text(item.get("content"), MAX_CONTENT, True)
        kind, reliability = item.get("kind", "document"), item.get("reliability", "unknown")
        source = _text(item.get("source", ""), MAX_SOURCE)
        if content is None or source is None or kind not in ledger.KINDS or reliability not in ledger.RELIABILITY:
            return _fail("bad_evidence")
        if content in used_content:
            return _fail("duplicate_evidence")
        ref = item.get("ref")
        if ref is not None and (not _ref_ok(ref) or ref in used_refs):
            return _fail("bad_evidence_ref")
        used_content.add(content)
        if ref is not None:
            used_refs.add(ref)
        evidence.append({"ref": ref, "content": content, "kind": kind, "source": source, "reliability": reliability})
    n = 1
    for item in evidence:                                    # refs the author left out take the first numbers still free
        if item["ref"] is None:
            while ("E%d" % n) in used_refs:
                n += 1
            item["ref"] = "E%d" % n
            used_refs.add(item["ref"])
    expected = case.get("expected")
    if not isinstance(expected, dict) or any(k not in _EXPECTED_FIELDS for k in expected):
        return _fail("bad_expected")
    if expected.get("verdict") not in VERDICTS:
        return _fail("bad_expected_verdict")
    answer = expected.get("answer")
    if answer is not None and _text(answer, MAX_ANSWER, True) is None:
        return _fail("bad_expected_answer")
    metadata = case.get("metadata", {})
    if not isinstance(metadata, dict) or not _jsonable(metadata):
        return _fail("bad_metadata")
    return {"ok": True, "case": {
        "id": case_id, "title": title.strip(), "question": question, "rules_of_proof": rules,
        "token_budget": budget, "evidence": evidence,
        "expected": {"verdict": expected["verdict"], "answer": answer}, "metadata": copy.deepcopy(metadata)}}


def validate_cases(cases):
    """Check a whole set of cases: no empty set, no case repeated. Returns the normalised cases in the order given."""
    if not isinstance(cases, (list, tuple)):
        return _fail("bad_cases")
    if not cases:
        return _fail("empty_cases")
    if len(cases) > MAX_CASES:
        return _fail("too_many_cases")
    out, seen = [], set()
    for i, case in enumerate(cases):
        checked = validate_case(case)
        if not checked["ok"]:
            checked["index"] = i
            return checked
        if checked["case"]["id"] in seen:
            return _fail("duplicate_case_id", id=checked["case"]["id"], index=i)
        seen.add(checked["case"]["id"])
        out.append(checked["case"])
    return {"ok": True, "cases": out}


def load_cases(path):
    """Read a benchmark file: a JSON list of cases, or {"cases": [...]}. Case text is data; it is never run as code."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, TypeError, ValueError):
        return _fail("bad_file")
    try:
        data = json.loads(text)
    except ValueError:
        return _fail("bad_json")
    if isinstance(data, dict):
        if set(data) != {"cases"}:
            return _fail("bad_cases")
        data = data["cases"]
    return validate_cases(data)


# ---------------------------------------------------------------- executors

def cannot_decide_executor(case_input, config):
    """A deterministic fixture, not a model: it answers "cannot decide" to every case and reports no tokens.
    It exists so the pipeline can be run and tested with nothing configured; real executors (stage C4 and
    C7) are passed in by the caller. The context arguments are accepted and ignored."""
    return {"verdict": "cannot decide", "claims": [], "trace": [{"step": "fixture_executor", "reason": "no model configured"}]}


def _check_output(output):
    """The executor's answer, normalised, or None if it does not keep the contract (see the docs)."""
    if not isinstance(output, dict) or output.get("verdict") not in VERDICTS:
        return None
    answer = output.get("answer")
    if answer is not None and _text(answer, MAX_ANSWER) is None:
        return None
    claims = output.get("claims")
    if claims is not None:
        if not isinstance(claims, (list, tuple)) or len(claims) > MAX_CLAIMS:
            return None
        checked = []
        for claim in claims:
            if not isinstance(claim, dict):
                return None
            text = _text(claim.get("text"), MAX_TEXT, True)
            refs = claim.get("evidence_refs", [])
            if text is None or not isinstance(refs, (list, tuple)) or len(refs) > ledger.MAX_REFS or not all(_ref_ok(r) for r in refs):
                return None
            checked.append({"text": text, "evidence_refs": _ref_sort(set(refs))})
        claims = checked
    tokens = {}
    for name in ("tokens_in", "tokens_out"):
        value = output.get(name)
        if value is not None and not _whole(value):
            return None
        tokens[name] = value
    for name in ("model", "provider"):
        if output.get(name) is not None and not isinstance(output.get(name), str):
            return None
    trace = output.get("trace")
    if trace is not None and not _jsonable(trace):
        return None
    return {"verdict": output["verdict"], "answer": answer, "claims": claims,
            "tokens_in": tokens["tokens_in"], "tokens_out": tokens["tokens_out"],
            "model": output.get("model"), "provider": output.get("provider"), "trace": trace}


def _fold(text):
    return " ".join(text.split()).casefold().rstrip(".")


def _answers_match(got, expected):
    """Exact after folding case and spacing; exact as numbers when both sides are numbers ("84" matches "84.0")."""
    if _fold(got) == _fold(expected):
        return True
    left, right = parse_number(_fold(got).replace(",", "")), parse_number(_fold(expected).replace(",", ""))
    return left is not None and right is not None and left == right


def _case_seed(seed, case_id):
    return int(hashlib.sha256(("%s:%s" % (seed, case_id)).encode("utf-8")).hexdigest()[:8], 16)


def _score(case, spoken, duration_ms):
    expected = case["expected"]
    evidence_refs = {e["ref"] for e in case["evidence"]}
    cited = set(cited_ids(spoken["answer"] or ""))
    if spoken["claims"] is not None:
        for claim in spoken["claims"]:
            cited.update(claim["evidence_refs"])
    claims_reported = spoken["claims"] is not None
    return {
        "case_id": case["id"], "status": "scored", "error": None,
        "verdict": spoken["verdict"], "expected_verdict": expected["verdict"],
        "correct_verdict": spoken["verdict"] == expected["verdict"],
        "answer": spoken["answer"], "expected_answer": expected["answer"],
        "correct_answer": None if expected["answer"] is None else (spoken["answer"] is not None and _answers_match(spoken["answer"], expected["answer"])),
        "claims": spoken["claims"],
        "unsupported_claims": sum(1 for c in spoken["claims"] if not c["evidence_refs"]) if claims_reported else None,
        "wrong_citations": _ref_sort(cited - evidence_refs),
        "tokens_in": spoken["tokens_in"], "tokens_out": spoken["tokens_out"],
        "model": spoken["model"], "provider": spoken["provider"],
        "duration_ms": duration_ms, "trace": spoken["trace"]}


def _summary(results):
    scored = [r for r in results if r["status"] == "scored"]
    answered = [r for r in scored if r["expected_answer"] is not None]
    both_tokens = [r for r in scored if r["tokens_in"] is not None and r["tokens_out"] is not None]
    all_claims = bool(scored) and all(r["claims"] is not None for r in scored)

    def total(field):
        return sum(r[field] for r in scored) if scored and all(r[field] is not None for r in scored) else None

    correct = sum(1 for r in scored if r["correct_verdict"])
    return {
        "total": len(results), "scored": len(scored), "errors": len(results) - len(scored),
        "correct_verdicts": correct, "verdict_accuracy": correct / len(scored) if scored else None,
        "answer_total": len(answered), "correct_answers": sum(1 for r in answered if r["correct_answer"]),
        "answer_accuracy": (sum(1 for r in answered if r["correct_answer"]) / len(answered)) if answered else None,
        "claims_reported_cases": sum(1 for r in scored if r["claims"] is not None),
        "unsupported_claims": sum(r["unsupported_claims"] for r in scored) if all_claims else None,
        "wrong_citations": sum(len(r["wrong_citations"]) for r in scored) if all_claims else None,
        "tokens_in_total": total("tokens_in"), "tokens_out_total": total("tokens_out"),
        "tokens_total": (sum(r["tokens_in"] + r["tokens_out"] for r in scored)
                         if scored and len(both_tokens) == len(scored) else None),
        "tokens_reported_cases": len(both_tokens),
        "duration_ms_total": round(sum(r["duration_ms"] for r in results), 3)}


# ---------------------------------------------------------------- the runner

def run_experiment(cases, executor, mode="single_agent", seed=0, config=None):
    """Play every case through `executor` in case-id order and score it. `executor(case_input, config)` returns a dict
    with at least "verdict"; `case_input` holds the case without its expected verdict or answer, and `config` holds
    the run configuration plus a per-case "case_seed" derived from `seed`. One bad case never stops the run."""
    checked = validate_cases(cases)
    if not checked["ok"]:
        return checked
    if mode not in MODES:
        return _fail("bad_mode")
    if not _whole(seed):
        return _fail("bad_seed")
    if not callable(executor):
        return _fail("bad_executor")
    extra = config if config is not None else {}
    if not isinstance(extra, dict) or not _jsonable(extra):
        return _fail("bad_config")
    run_config = copy.deepcopy(extra)
    run_config.update({"mode": mode, "seed": seed})                    # the run's own mode and seed cannot be overridden
    results = []
    for case in sorted(checked["cases"], key=lambda c: c["id"]):
        case_input = {"id": case["id"], "title": case["title"], "question": case["question"],
                      "rules_of_proof": case["rules_of_proof"], "token_budget": case["token_budget"],
                      "evidence": copy.deepcopy(case["evidence"]), "metadata": copy.deepcopy(case["metadata"])}
        case_config = copy.deepcopy(run_config)
        case_config["case_seed"] = _case_seed(seed, case["id"])
        start = time.perf_counter()
        try:
            spoken = _check_output(executor(copy.deepcopy(case_input), case_config))
            error = None if spoken else "bad_executor_response"
        except Exception:                                            # the message is not kept: it could carry a secret
            spoken, error = None, "executor_error"
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        if error:
            results.append({"case_id": case["id"], "status": "error", "error": error,
                            "verdict": None, "expected_verdict": case["expected"]["verdict"], "correct_verdict": None,
                            "answer": None, "expected_answer": case["expected"]["answer"], "correct_answer": None,
                            "claims": None, "unsupported_claims": None, "wrong_citations": [],
                            "tokens_in": None, "tokens_out": None, "model": None, "provider": None,
                            "duration_ms": duration_ms, "trace": None})
        else:
            results.append(_score(case, spoken, duration_ms))
    return {"ok": True, "kind": "court_experiment_report", "version": REPORT_VERSION,
            "mode": mode, "seed": seed, "config": run_config,
            "executor": {"name": getattr(executor, "__name__", None) or type(executor).__name__},
            "cases": results, "summary": _summary(results)}


def run_comparison(cases, executors, seed=0, config=None):
    """The same cases under several modes: `executors` maps a mode ("single_agent", "review_panel", "full_court") to
    its executor. Reports come back in MODES order, each with the same seed. Which executor stands behind a mode is
    the caller's choice; until C4 and C7 this is the comparison papers are written with, not a court."""
    if not isinstance(executors, dict) or not executors or any(m not in MODES for m in executors):
        return _fail("bad_mode")
    if not _whole(seed):
        return _fail("bad_seed")
    reports = []
    for mode in MODES:
        if mode not in executors:
            continue
        report = run_experiment(cases, executors[mode], mode=mode, seed=seed, config=config)
        if not report["ok"]:
            return report
        reports.append(report)
    return {"ok": True, "kind": "court_experiment_comparison", "version": REPORT_VERSION, "seed": seed, "reports": reports}


def main(argv=None):
    """Run the bundled cases through the fixture executor and print (or write) the JSON report. Exit 0 when the run
    happened, 2 when the cases or the configuration could not be used; a low score is a result, not a failure."""
    parser = argparse.ArgumentParser(description="AI court C6 experiment kit: play known-answer cases through an executor.")
    parser.add_argument("cases", nargs="?", default=str(DEFAULT_CASES), help="benchmark JSON file (default: the bundled cases)")
    parser.add_argument("--mode", default="single_agent", choices=MODES)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output", help="write the report here instead of standard output")
    args = parser.parse_args(argv)
    loaded = load_cases(args.cases)
    report = loaded if not loaded["ok"] else run_experiment(loaded["cases"], cannot_decide_executor, mode=args.mode, seed=args.seed)
    text = json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    if not report["ok"]:
        print(text, end="")
        return 2
    if args.output:
        try:
            Path(args.output).write_text(text, encoding="utf-8")
        except OSError:
            print(json.dumps(_fail("bad_file"), sort_keys=True))
            return 2
    else:
        print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
