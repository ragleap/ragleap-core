"""docs/court-package-flow.md says what core/court/package_flow.py does."""
import inspect
import pathlib
import re

from core.court import package_flow as C

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-package-flow.md").read_text()
SRC = inspect.getsource(C)


def test_no_jekyll_tags_and_the_status_line():
    assert "{{" not in DOC and "{%" not in DOC
    assert "library only, nothing calls it yet" in DOC and "(issue #2058" in DOC


def test_every_public_function_has_its_own_heading():
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    public = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)
    assert public == ["decide", "decide_from", "fusion_status", "may_split", "package_closure"]
    for name in public:
        assert name in headings, name


def test_every_reason_and_every_error_is_in_the_page_and_in_the_code():
    for reason in C.REASONS:
        assert ("`%s`" % reason) in DOC and ('"%s"' % reason) in SRC, reason
    for code in sorted(set(re.findall(r'_fail\("([a-z_]+)"', SRC))):
        assert ("`%s`" % code) in DOC, code
    for word in ("atomic_unit", "already_closed", "checker_call", "cannot decide"):
        assert ("`%s`" % word in DOC or word in DOC) and ('"%s"' % word) in SRC, word
    assert C.SIDES == ("advocates", "critics", "bench") and C.UNITS == ("checker_call", "citation", "work")
    for side in C.SIDES:
        assert ("`%s`" % side) in DOC


def test_the_numbers_in_the_text_are_the_numbers_in_the_code():
    assert (C.MAX_RECORDS, C.MAX_CLAIMS, C.MAX_PACKAGES, C.MAX_MISSING) == (10000, 200, 200, 50)
    for text in ("at most 200 claims in a package and at most 10000 records", "1 to 64 letters", "(1 to 200 per side", "(at most 50 lines"):
        assert text in DOC, text


def test_the_page_makes_no_claim_beyond_the_code():
    low = DOC.lower()
    for word in ("certified", "production-ready", "proves that", "fbi", "secure"):
        assert word not in low, word
    for text in ("never on an accuracy number", "Nothing here decides whether a claim is true", "It never says guilty or proven", "Nothing here claims that a closed package is correct"):
        assert text in DOC, text
