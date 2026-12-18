"""docs/court-replication.md says what core/court/replication.py does: functions, outcomes, error codes, limits."""
import inspect
import pathlib
import re

from core.court import replication as R

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-replication.md").read_text()
SRC = inspect.getsource(R)
PUBLIC = sorted(n for n, f in inspect.getmembers(R, inspect.isfunction) if not n.startswith("_") and f.__module__ == R.__name__)
CODES = ["bad_executor", "bad_report", "case_mismatch"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_is_described():
    assert PUBLIC == ["agreement", "main", "replicate"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    assert "replicate" in headings and "agreement" in headings and "Command line" in headings
    assert "python -m core.court.replication" in DOC


def test_error_codes_match_in_both_directions():
    for code in CODES:
        assert f"`{code}`" in DOC, code
    assert set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC)) == set(CODES)


def test_the_outcomes_and_fields_are_the_ones_in_the_code():
    for outcome in R.KNOWN_ANSWER_OUTCOMES:
        assert f"`{outcome}`" in DOC, outcome
    for field in ("same_verdict", "same_cited_evidence", "known_answer", "disagreement_case_ids", "errors_first", "errors_second", "same_model"):
        assert f"`{field}`" in DOC and f'"{field}"' in SRC, field


def test_the_page_says_what_it_does_not_cover():
    assert "Nothing in\nthe product calls it yet" in DOC or "Nothing in the product calls it yet" in DOC
    assert "missing is not zero" in DOC
    assert "never counted as agreement" in DOC
    assert "waits for C11 (#1846)" in DOC
