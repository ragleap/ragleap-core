"""docs/court-custody.md says what core/court/custody.py does: functions, operations, error and problem codes."""
import inspect
import pathlib
import re

from core.court import custody as C

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-custody.md").read_text()
SRC = inspect.getsource(C)
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)
CODES = ["bad_original", "bad_copies", "bad_copy", "unknown_field", "bad_copy_id", "duplicate_copy_id", "bad_parent", "bad_operation",
         "bad_actor", "bad_text", "bad_sha256", "bad_time", "bad_contents", "unknown_copy", "cycle", "unknown_parent"]
PROBLEMS = ["unknown_parent", "parent_not_earlier", "dated_before_parent", "hash_mismatch"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_is_described():
    assert PUBLIC == ["digest", "lineage", "verify_chain"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    assert "verify_chain" in headings and "lineage" in headings
    assert "`digest(text)`" in DOC


def test_error_codes_match_in_both_directions():
    for code in CODES:
        assert f"`{code}`" in DOC, code
    assert set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC)) == set(CODES)


def test_problem_codes_match_in_both_directions():
    for code in PROBLEMS:
        assert f"`{code}`" in DOC, code
    assert set(re.findall(r'"code": "([a-z_]+)"', SRC)) == set(PROBLEMS)


def test_the_operations_and_limits_are_the_ones_in_the_code():
    for op in C.OPERATIONS:
        assert f"`{op}`" in DOC, op
    assert C.MAX_COPIES == 500 and "more than 500" in DOC


def test_the_page_says_what_it_does_not_do():
    assert "Nothing calls it yet" in DOC
    assert "never calls evidence real or fake" in DOC
    assert "a check that could not run is never\ncounted as passed" in DOC or "a check that could not run is never counted as passed" in DOC
    assert "are not part of this slice" in DOC
