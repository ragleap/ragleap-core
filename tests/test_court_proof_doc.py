"""docs/court-proof.md names every violation the gates can give, and only those. No database needed."""
import ast
import inspect
import os
import pathlib
import re

from core.court import proof as P

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "court-proof.md").read_text()
AI_COURT = (ROOT / "docs" / "ai-court.md").read_text()
SRC = inspect.getsource(P)
PUBLIC = sorted(n for n, f in inspect.getmembers(P, inspect.isfunction) if not n.startswith("_") and f.__module__ == P.__name__)
CODES = ["calculation_invalid", "calculation_wrong", "unverified_number", "quote_ref_not_cited", "quote_not_found", "evidence_too_big_to_check",
         "votes_required", "bad_bench_size", "bench_too_small", "bench_not_decided", "verdict_contradicts_votes", "basis_required", "unknown_claim",
         "assumption_as_proof", "claim_without_evidence", "evidence_changed", "verdict_without_supported_claim", "verdict_without_evidence", "votes_not_counted"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_the_three_functions_and_the_motto_are_in_the_page():
    assert PUBLIC == ["admit_claim", "admit_verdict", "audit_case"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name
    assert "No assumption as proof. No calculation without verification. No conclusion without evidence." in DOC


def test_every_violation_code_in_the_code_is_in_the_page_and_the_other_way_round():
    in_code = {c for c in CODES if ('"%s"' % c) in SRC}
    assert in_code == set(CODES)
    for code in CODES:
        assert ("`%s`" % code) in DOC, code
    import re
    named_in_doc = set(re.findall(r"`([a-z_]+)`", DOC))
    for word in named_in_doc:
        if word.startswith(("calculation_", "quote_", "bench_", "verdict_")) or word in ("unverified_number", "votes_required", "basis_required", "unknown_claim", "assumption_as_proof", "claim_without_evidence", "evidence_changed", "evidence_too_big_to_check"):
            assert word in CODES, word


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (P.MAX_CHECKS, P.MIN_BENCH) == (20, 3)
    for text in ("At most 20 calculations and 20 quotes", "at least 3 judges", "5 million characters"):
        assert text in DOC, text
    from core.court import forensics
    assert forensics.MAX_TEXT == 5_000_000


def test_the_page_says_nothing_calls_it_yet_and_what_it_does_not_do():
    assert "Nothing calls them yet" in DOC and "They do not judge whether a claim is true." in DOC
    for error in ("blocked", "unknown_evidence", "bad_assumption", "bad_calculations", "bad_quotes"):
        assert ("`%s`" % error) in DOC or error in DOC


def test_2511_ac11_the_page_and_the_docstring_describe_a_rounded_result():
    from core.court import forensics
    for text in (DOC, P.admit_claim.__doc__):
        for phrase in ("(rounded)", "%d places" % forensics.MAX_PLACES):
            assert phrase in " ".join(text.split()), phrase
    assert "33.333333333333 (rounded)" in DOC and "`claimed` must be the exact value" in DOC


def _section(doc, heading):
    """The text under '## heading' up to the next '## ' heading."""
    start = doc.index("## %s\n" % heading) + len("## %s\n" % heading)
    nxt = doc.find("\n## ", start)
    return doc[start:] if nxt < 0 else doc[start:nxt]


# ---------------------------------------------------------------- what "supported" means (AC-5, AC-6)

def test_ac5_the_page_says_what_supported_means_and_what_it_does_not():
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    assert 'What "supported" means' in headings
    assert headings.index('What "supported" means') < headings.index("What the gates do not do")
    part = _section(DOC, 'What "supported" means')
    for text in ('A claim is "supported" when it cites evidence ids that exist in the case.',          # (i)
                 "It does not mean that the evidence proves the claim.",                                # (iii)
                 "A figure passes if it appears anywhere in any cited item",                            # (iv)
                 "Typed positions are checked against admitted bounds",
                 "A quotation written in the claim is checked only if it is listed in `quotes`.",       # (v)
                 "The status in the ledger does not record whether a claim came through the gate."):    # (vi)
        assert text in part, text
    assert "checked against that evidence" in part                                                     # (ii)
    assert "critics" in part and "bench" in part                                                       # (iii) whose judgement it is


def test_ac6_ai_court_page_carries_the_short_form_of_supported():
    short = '"Supported" means the claim cites evidence that exists; it does not mean the evidence proves the claim (see court-proof.md).'
    assert short in _section(AI_COURT, "The evidence ledger")


def test_decision4_ai_court_page_says_an_unknown_evidence_id_is_refused_not_stored():
    part = _section(AI_COURT, "The evidence ledger")
    assert "with an id that does not exist, is stored as" not in part
    assert not re.search(r"does not exist[^.;\n]*stored as", part), "an unknown evidence id is refused, not stored"
    assert re.search(r"does not exist[^.;\n]*refused|refused[^.;\n]*does not exist", part), "say that a claim citing an id that does not exist is refused"


# ---------------------------------------------------------------- the bench is taken on trust (AC-7)

def test_ac7_admit_verdict_says_the_bench_comes_from_the_caller_and_cannot_be_proven_independent():
    doc = P.admit_verdict.__doc__ or ""
    assert "#1836" in doc and "#1882" in doc and "independent" in doc
    part = _section(DOC, "admit_verdict")
    for text in ("The votes and the bench size come from the caller, and a judge is only a name.",
                 "it cannot prove that the judges were independent.", "#1836", "#1882"):
        assert text in part, text


def test_stored_votes_are_described_as_stored_as_given_not_as_exactly_the_counted_votes():
    sentence = "Every stored vote is one the bench counted; each is stored as given, extra keys and the verdict word included."
    assert sentence in _section(DOC, "admit_verdict")
    assert "exactly the votes" not in DOC
    doc = " ".join((P.admit_verdict.__doc__ or "").split())
    assert sentence in doc
    assert "exactly the votes" not in doc


# ---------------------------------------------------------------- the verdict record in the proof log (#1882)

def test_gate_log_ac15_the_page_says_what_the_gate_writes_to_the_proof_log():
    part = _section(DOC, "admit_verdict")
    for text in ("one `verdict` record", "in the same transaction as the verdict row", "both are saved or neither", "the verdict and its basis",
                 "The votes and the summary are not in it", "vote records belong to the court run (C4, #1836)", "A blocked or refused verdict writes no record", "must not append a second `verdict` record",
                 "On success the result carries `dissent`, `basis` and `log`", "`seq` and `digest`"):
        assert text in part, text
    assert "carries `dissent` and `basis`." not in DOC


def test_gate_log_ac15_the_docstring_says_it_too():
    doc = " ".join(P.admit_verdict.__doc__.split())
    for text in ("in the same transaction", "the verdict and its basis", '"log"'):
        assert text in doc, text


# ---------------------------------------------------------------- only the gates write to the ledger (AC-1, AC-2)

WRITERS = {"add_claim", "record_verdict"}
ALLOWED = {"core/court/ledger.py", "core/court/proof.py"}
SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "site-packages", "__pycache__", ".tox", ".mypy_cache", ".pytest_cache"}
REVIEWED_CALLERS = {}  # file path (from the repository root) -> reason it may call the ledger writers directly


def _writer_refs(source, path):
    """(path, line) for every reference to a ledger writer in this source: x.add_claim, add_claim, an import of it, a star import from the ledger, or the string "add_claim"."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        return []                                    # the compile check in CI covers syntax
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in WRITERS:
            hits.append((path, node.lineno))
        elif isinstance(node, ast.Name) and node.id in WRITERS:
            hits.append((path, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            star_from_ledger = node.module is not None and (node.module == "ledger" or node.module.endswith(".ledger"))
            hits.extend((path, node.lineno) for a in node.names if a.name in WRITERS or (a.name == "*" and star_from_ledger))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in WRITERS:
            hits.append((path, node.lineno))
    return hits


def _python_files():
    for dirpath, dirnames, filenames in os.walk(ROOT):
        rel_dir = pathlib.Path(dirpath).relative_to(ROOT)
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not (rel_dir == pathlib.Path(".") and d == "tests")
                       and not (pathlib.Path(dirpath, d) / "pyvenv.cfg").exists()]
        for name in filenames:
            if name.endswith(".py"):
                yield (rel_dir / name).as_posix()


def _callers():
    hits = []
    for rel in _python_files():
        if rel in ALLOWED or rel in REVIEWED_CALLERS:
            continue
        try:
            source = (ROOT / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        hits.extend(_writer_refs(source, rel))
    return hits


def _message(hits):
    where = ", ".join("%s:%d" % h for h in hits)
    return ("%s refers to ledger.add_claim / ledger.record_verdict. Court code must go through proof.admit_claim / proof.admit_verdict, "
            "which run the proof rules. If a direct call is really needed, list the file in REVIEWED_CALLERS in tests/test_court_proof_doc.py "
            "with a reason." % where)


def test_ac1_only_the_proof_gates_call_the_ledger_writers():
    walked = set(_python_files())
    assert {"core/court/proof.py", "core/court/experiments.py"} <= walked, "the walk must reach the court code"
    hits = _callers()
    assert not hits, _message(hits)


def test_ac1_the_finder_catches_every_form_and_passes_a_module_that_only_uses_ledger_constants():
    forms = {"attribute": "from core.court import ledger as L\nL.add_claim('c', 'x')\n",
             "name": "def f(add_claim):\n    return add_claim('c', 'x')\n",
             "import": "from core.court.ledger import record_verdict as rv\nrv('c', 'proven')\n",
             "string": "from core.court import ledger\ngetattr(ledger, \"add_claim\")('c', 'x')\n",
             "star import": "from core.court.ledger import *\n",
             "relative star import": "from .ledger import *\n"}
    for form, source in forms.items():
        assert _writer_refs(source, "core/court/bad.py"), form
    plain_import = _writer_refs("from core.court.ledger import add_claim\n", "core/court/bad.py")
    assert plain_import == [("core/court/bad.py", 1)]
    assert _writer_refs("from core.court import ledger\nfrom core.court.tokens import *\n", "core/court/ok.py") == []
    experiments = (ROOT / "core" / "court" / "experiments.py").read_text()
    assert "ledger" in experiments and _writer_refs(experiments, "core/court/experiments.py") == []


def test_ac2_the_allow_list_is_empty_and_the_message_says_where_and_what_to_do():
    assert REVIEWED_CALLERS == {}
    hits = _writer_refs("x = 1\nfrom core.court import ledger\nledger.record_verdict('c', 'proven')\n", "core/court/run.py")
    msg = _message(hits)
    assert "core/court/run.py:3" in msg
    assert "go through proof.admit_claim / proof.admit_verdict" in msg
    assert "REVIEWED_CALLERS" in msg
