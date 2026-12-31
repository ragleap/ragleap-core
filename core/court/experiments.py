"""The experiment kit of the AI court (stage C6, issue #1838, rules in docs/ai-court.md).

Known-answer benchmark cases are played through an executor and scored in plain code, and two saved
reports of the same cases can be compared case by case. No network, no
database, no model of its own: the executor is passed in as a function, the same way `tokens.run_ladder`
takes models (stage C4, the court run, and C7, real runs, are not built yet, so there is nothing real to
call). Every function returns a plain dict with "ok" and never raises on bad input.

The rules the kit keeps for itself:
- a case looks like a case file (see ledger.py): a question, rules of proof, a token budget and evidence
  items (E1, E2 ... with kind and reliability); the expected verdict and answer are kept apart from the
  case and are never passed to the executor, and neither is the case's metadata, which is benchmark-side
  bookkeeping only;
- verdicts are the court's (`tokens.VERDICTS`); an expected answer is compared exactly after folding case
  and spacing, or exactly as a well-formed number (`forensics.parse_number`); a numeric case may
  explicitly declare accepted unit suffixes, never inferred from the answer or question. Nothing here judges meaning;
- missing is not zero: tokens, claims and citations an executor did not report stay `None`, never 0, and a
  score whose denominator is empty is `None`, never a made-up number;
- a failed executor is an error, not a wrong answer: it is counted apart and left out of the accuracy; an
  explicit question length refusal is separately counted within those errors;
- runs are reproducible in their answers: cases run in case-id order, each case gets a seed derived from
  the run seed and its id, and the executor gets its own copy of the input. Durations are measured, so
  they are the one part of a report that changes between repeats. A seed does not make a real model
  deterministic across providers or versions; that is why the run records its configuration.
"""
import argparse
import copy
import hashlib
import json
import re
import time
from pathlib import Path

from core.court import ledger
from core.court.experiment_errors import QuestionTooLong
from core.court.forensics import parse_number
from core.court.tokens import VERDICTS, cited_ids

MODES = ("single_agent", "review_panel", "full_court")
REPORT_VERSION = 1
ANSWER_SCORING_VERSION = 2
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
_EXPECTED_FIELDS = {"verdict", "answer", "answer_policy"}
# Whole ASCII scalars only. Commas may group thousands, never separate decimals or arbitrary digits.
_PLAIN_SCALAR = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|[+-]?[0-9]+/[0-9]+")
_GROUPED_SCALAR = re.compile(r"[+-]?[1-9][0-9]{0,2}(?:,[0-9]{3})+(?:\.[0-9]+)?")
_UNIT = re.compile(r"[A-Za-z]+(?:[ /-][A-Za-z]+)*")
_MAX_UNITS, _MAX_UNIT_LENGTH = 16, 32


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
    # canonical ASCII only: E followed by a positive number with no leading zero. str.isdigit() also accepts
    # characters like "\u00b2" (superscript two) that int() then refuses with ValueError, so the digits are
    # checked by hand against "0"-"9" and int() never sees untrusted text here.
    return (isinstance(ref, str) and 1 < len(ref) <= 12 and ref[:1] == "E" and ref[1] != "0"
            and all("0" <= c <= "9" for c in ref[1:]))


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
    policy = None
    if "answer_policy" in expected:
        policy = _validated_answer_policy(answer, expected["answer_policy"])
        if policy is None:
            return _fail("bad_answer_policy")
    metadata = case.get("metadata", {})
    if not isinstance(metadata, dict) or not _jsonable(metadata):
        return _fail("bad_metadata")
    return {"ok": True, "case": {
        "id": case_id, "title": title.strip(), "question": question, "rules_of_proof": rules,
        "token_budget": budget, "evidence": evidence,
        "expected": {"verdict": expected["verdict"], "answer": answer,
                     **({"answer_policy": policy} if policy is not None else {})}, "metadata": copy.deepcopy(metadata)}}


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


def _scalar(text):
    """Read a complete, bounded, unambiguous scalar; do not delete arbitrary punctuation."""
    if not isinstance(text, str) or len(text) > MAX_ANSWER:
        return None
    text = text.strip()
    if _GROUPED_SCALAR.fullmatch(text):
        text = text.replace(",", "")
    elif not _PLAIN_SCALAR.fullmatch(text):
        return None
    return parse_number(text)


def _validated_answer_policy(answer, raw):
    """Accept only an explicit unit policy for a numeric expected answer. Return a canonical copy."""
    if (_scalar(answer) is None or not isinstance(raw, dict) or set(raw) != {"units", "allow_unitless"}
            or type(raw["allow_unitless"]) is not bool):
        return None
    units = raw["units"]
    if (not isinstance(units, list) or not 1 <= len(units) <= _MAX_UNITS
            or any(not isinstance(u, str) or not 1 <= len(u) <= _MAX_UNIT_LENGTH
                   or not _UNIT.fullmatch(u) for u in units) or len(set(units)) != len(units)):
        return None
    return {"units": sorted(units), "allow_unitless": raw["allow_unitless"]}


def _policy_number(text, policy):
    """Read a scalar with a declared exact, case-sensitive unit, or an explicitly allowed bare number."""
    if not isinstance(text, str) or len(text) > MAX_ANSWER:
        return None
    text = " ".join(text.split())
    if policy["allow_unitless"]:
        bare = _scalar(text)
        if bare is not None:
            return bare
    for unit in policy["units"]:
        suffix = " " + unit
        if text.endswith(suffix):
            value = _scalar(text[:-len(suffix)])
            if value is not None:
                return value
    return None


def _answers_match(got, expected, policy=None):
    """Exact scalar equality under a declared unit policy; otherwise legacy text or strict scalar equality."""
    if not isinstance(got, str) or not isinstance(expected, str):
        return False
    if policy is not None:
        left, right = _policy_number(got, policy), _scalar(expected)
        return left is not None and right is not None and left == right
    left, right = _scalar(got), _scalar(expected)
    if left is not None or right is not None:
        return left is not None and right is not None and left == right
    return _fold(got) == _fold(expected)


def _same_answers(first, second, policy=None):
    """Compare actual replies; agreement on a wrong reply is not evidence of correctness."""
    if policy is None:
        return _answers_match(first, second)
    left, right = _policy_number(first, policy), _policy_number(second, policy)
    if left is not None or right is not None:
        return left is not None and right is not None and left == right
    return " ".join(first.split()) == " ".join(second.split())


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
        "expected_answer_policy": copy.deepcopy(expected.get("answer_policy")),
        "correct_answer": None if expected["answer"] is None else (spoken["answer"] is not None and
            _answers_match(spoken["answer"], expected["answer"], expected.get("answer_policy"))),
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
        "question_too_long": sum(1 for r in results if r["error"] == "question_too_long"),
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
                      "evidence": copy.deepcopy(case["evidence"])}    # no expected, no metadata: benchmark-side only
        case_config = copy.deepcopy(run_config)
        case_config["case_seed"] = _case_seed(seed, case["id"])
        start = time.perf_counter()
        try:
            spoken = _check_output(executor(copy.deepcopy(case_input), case_config))
            error = None if spoken else "bad_executor_response"
        except QuestionTooLong:
            spoken, error = None, "question_too_long"                 # preflight refusal, no answer or tokens
        except Exception:                                            # the message is not kept: it could carry a secret
            spoken, error = None, "executor_error"
        duration_ms = round((time.perf_counter() - start) * 1000, 3)
        if error:
            results.append({"case_id": case["id"], "status": "error", "error": error,
                            "verdict": None, "expected_verdict": case["expected"]["verdict"], "correct_verdict": None,
                            "answer": None, "expected_answer": case["expected"]["answer"],
                            "expected_answer_policy": copy.deepcopy(case["expected"].get("answer_policy")), "correct_answer": None,
                            "claims": None, "unsupported_claims": None, "wrong_citations": [],
                            "tokens_in": None, "tokens_out": None, "model": None, "provider": None,
                            "duration_ms": duration_ms, "trace": None})
        else:
            results.append(_score(case, spoken, duration_ms))
    return {"ok": True, "kind": "court_experiment_report", "version": REPORT_VERSION,
            "mode": mode, "seed": seed, "config": run_config,
            "answer_scoring_version": ANSWER_SCORING_VERSION, "executor": {"name": getattr(executor, "__name__", None) or type(executor).__name__},
            "cases": results, "summary": _summary(results)}


# ---------------------------------------------------------------- comparing saved reports

def _report_scoring_version(report):
    """A missing version marks a legacy report; newer scoring rules must not mix with it."""
    value = report.get("answer_scoring_version", 1)
    return value if type(value) is int and value in (1, ANSWER_SCORING_VERSION) else None


def _report_policy_valid(case, scoring_version):
    """The legacy report had no policy. New reports must record policy (even when absent)."""
    raw = case.get("expected_answer_policy")
    if scoring_version == 1:
        return raw is None
    return ("expected_answer_policy" in case and
            all(case.get(field) is None or _text(case[field], MAX_ANSWER) is not None
                for field in ("answer", "expected_answer")) and
            (raw is None or _validated_answer_policy(case.get("expected_answer"), raw) is not None))


def _report_answer_correct(case, scoring_version):
    """Recompute new scores from the saved answer; keep the recorded legacy score for old reports."""
    if scoring_version == 1:
        return case.get("correct_answer")
    if case.get("status") != "scored" or case.get("expected_answer") is None:
        return None
    return _answers_match(case.get("answer"), case["expected_answer"], case.get("expected_answer_policy"))


def _expected_identity(case):
    """Canonical benchmark answer contract, for callers that already validated the report."""
    policy = case.get("expected_answer_policy")
    return (case["expected_verdict"], case.get("expected_answer"),
            None if policy is None else (tuple(sorted(policy["units"])), policy["allow_unitless"]))


def _check_report(report):
    """The parts of a saved report the comparison reads, or None if the report does not keep the shape `run_experiment` writes."""
    if (not isinstance(report, dict) or report.get("ok") is not True or report.get("kind") != "court_experiment_report"
            or report.get("version") != REPORT_VERSION or report.get("mode") not in MODES or not _whole(report.get("seed"))):
        return None
    scoring_version = _report_scoring_version(report)
    cases = report.get("cases")
    if scoring_version is None or not isinstance(cases, list) or not cases:
        return None
    out, seen = [], set()
    for case in cases:
        if not isinstance(case, dict):
            return None
        cid = case.get("case_id")
        if not _case_id_ok(cid) or cid in seen or case.get("status") not in ("scored", "error") or case.get("expected_verdict") not in VERDICTS:
            return None
        for field in ("correct_verdict", "correct_answer"):
            if case.get(field) is not None and not isinstance(case.get(field), bool):
                return None
        for field in ("verdict", "answer", "expected_answer"):
            if case.get(field) is not None and not isinstance(case.get(field), str):
                return None
        for field in ("tokens_in", "tokens_out"):
            if case.get(field) is not None and not _whole(case.get(field)):
                return None
        if not _report_policy_valid(case, scoring_version):
            return None
        length_refusal = case.get("error") == "question_too_long"
        if length_refusal and (case["status"] != "error" or any(
                case.get(field) is not None for field in
                ("verdict", "answer", "correct_verdict", "correct_answer", "tokens_in", "tokens_out"))):
            return None
        seen.add(cid)
        out.append({field: case.get(field) for field in
                    ("case_id", "status", "verdict", "expected_verdict", "correct_verdict", "answer", "expected_answer",
                     "expected_answer_policy", "correct_answer", "tokens_in", "tokens_out")})
        out[-1]["correct_answer"] = _report_answer_correct(case, scoring_version)
        out[-1]["question_too_long"] = length_refusal  # explicit reason only, never inferred from legacy errors
    return out


def _accuracy(cases, field, answered_only=False):
    pool = [c for c in cases if c["status"] == "scored" and (not answered_only or c["expected_answer"] is not None)]
    return sum(1 for c in pool if c[field] is True) / len(pool) if pool else None


def _tokens_total(cases):
    scored = [c for c in cases if c["status"] == "scored"]
    if scored and all(c["tokens_in"] is not None and c["tokens_out"] is not None for c in scored):
        return sum(c["tokens_in"] + c["tokens_out"] for c in scored)
    return None


def compare_reports(before, after):
    """Diff two saved reports of the same cases: which cases got better, which got worse, and how the scores moved.
    Both reports must be `court_experiment_report` version 1 over the same case ids with the same expected verdicts,
    answers, policies and scoring-rule version, or the comparison is refused. Scores are recomputed from the per-case results, so a summary edited
    inside a saved file cannot move the comparison. An outcome is "improved" when the verdict is correct after and
    was not before (an error becoming correct counts), and "worsened" the other way; anything else is "unchanged"."""
    checked = []
    for side, report in (("before", before), ("after", after)):
        cases = _check_report(report)
        if cases is None:
            return _fail("bad_report", side=side)
        checked.append((report, cases))
    (brep, bcases), (arep, acases) = checked
    if _report_scoring_version(brep) != _report_scoring_version(arep):
        return _fail("case_mismatch", field="answer_scoring_version")
    bmap = {c["case_id"]: c for c in bcases}
    amap = {c["case_id"]: c for c in acases}
    if set(bmap) != set(amap):
        return _fail("case_mismatch", only_before=sorted(set(bmap) - set(amap)), only_after=sorted(set(amap) - set(bmap)))
    diffs = []
    for cid in sorted(bmap):
        b, a = bmap[cid], amap[cid]
        if _expected_identity(b) != _expected_identity(a):
            return _fail("case_mismatch", case_id=cid)
        outcome = ("improved" if a["correct_verdict"] is True and b["correct_verdict"] is not True
                   else "worsened" if b["correct_verdict"] is True and a["correct_verdict"] is not True else "unchanged")
        diffs.append({"case_id": cid, "outcome": outcome, "verdict_changed": b["verdict"] != a["verdict"],
                      "answer_changed": b["answer"] != a["answer"], "correct_before": b["correct_verdict"],
                      "correct_after": a["correct_verdict"], "correct_answer_before": b["correct_answer"],
                      "correct_answer_after": a["correct_answer"],
                      "question_too_long_before": b["question_too_long"],
                      "question_too_long_after": a["question_too_long"]})

    def delta(lo, hi):
        return hi - lo if lo is not None and hi is not None else None

    vb, va = _accuracy(bcases, "correct_verdict"), _accuracy(acases, "correct_verdict")
    ab, aa = _accuracy(bcases, "correct_answer", True), _accuracy(acases, "correct_answer", True)
    tb, ta = _tokens_total(bcases), _tokens_total(acases)
    summary = {"total": len(diffs), "improved": sum(1 for d in diffs if d["outcome"] == "improved"),
               "worsened": sum(1 for d in diffs if d["outcome"] == "worsened"),
               "unchanged": sum(1 for d in diffs if d["outcome"] == "unchanged"),
               "errors_before": sum(1 for c in bcases if c["status"] == "error"),
               "errors_after": sum(1 for c in acases if c["status"] == "error"),
               "question_too_long_before": sum(c["question_too_long"] for c in bcases),
               "question_too_long_after": sum(c["question_too_long"] for c in acases),
               "verdict_accuracy_before": vb, "verdict_accuracy_after": va, "verdict_accuracy_delta": delta(vb, va),
               "answer_accuracy_before": ab, "answer_accuracy_after": aa, "answer_accuracy_delta": delta(ab, aa),
               "tokens_total_before": tb, "tokens_total_after": ta, "tokens_total_delta": delta(tb, ta)}
    return {"ok": True, "kind": "court_experiment_comparison", "version": REPORT_VERSION,
            "before": {"mode": brep["mode"], "seed": brep["seed"]}, "after": {"mode": arep["mode"], "seed": arep["seed"]},
            "cases": diffs, "summary": summary}


def _read_json(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except (OSError, TypeError, ValueError):
        return None, _fail("bad_file")
    try:
        return json.loads(text), None
    except ValueError:
        return None, _fail("bad_json")


def main(argv=None):
    """Run the bundled cases through the fixture executor and print (or write) the JSON report — or, with
    `--compare BEFORE AFTER`, diff two saved reports instead of running. Exit 0 when the run or comparison
    happened, 2 when the inputs could not be used; a low score is a result, not a failure."""
    parser = argparse.ArgumentParser(description="AI court C6 experiment kit: play known-answer cases through an executor.")
    parser.add_argument("cases", nargs="?", default=str(DEFAULT_CASES), help="benchmark JSON file (default: the bundled cases)")
    parser.add_argument("--mode", default="single_agent", choices=MODES)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output", help="write the report here instead of standard output")
    parser.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="compare two saved report files instead of running cases")
    args = parser.parse_args(argv)
    if args.compare:
        saved, report = [], None
        for path in args.compare:
            data, error = _read_json(path)
            if error:
                report = error
                break
            saved.append(data)
        if report is None:
            report = compare_reports(saved[0], saved[1])
    else:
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
