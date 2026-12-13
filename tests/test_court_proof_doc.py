"""docs/court-proof.md names every violation the gates can give, and only those."""
import inspect
import pathlib

from core.court import proof as P

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-proof.md").read_text()
SRC = inspect.getsource(P)
PUBLIC = sorted(n for n, f in inspect.getmembers(P, inspect.isfunction) if not n.startswith("_") and f.__module__ == P.__name__)
CODES = ["calculation_invalid", "calculation_wrong", "unverified_number", "quote_ref_not_cited", "quote_not_found", "evidence_too_big_to_check",
         "votes_required", "bad_bench_size", "bench_too_small", "bench_not_decided", "verdict_contradicts_votes", "basis_required", "unknown_claim",
         "assumption_as_proof", "claim_without_evidence", "evidence_changed", "verdict_without_supported_claim", "verdict_without_evidence"]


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
