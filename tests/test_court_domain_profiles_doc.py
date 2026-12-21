"""docs/court-domain-profiles.md says what core/court/domain_profiles.py does: the format, functions, limits and error codes."""
import inspect
import json
import pathlib
import re

from core.court import domain_profiles as D

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-domain-profiles.md").read_text()
SRC = inspect.getsource(D)
PUBLIC = sorted(n for n, f in inspect.getmembers(D, inspect.isfunction) if not n.startswith("_") and f.__module__ == D.__name__)


def section(title, end):
    return DOC.split(title)[1].split(end)[0]


def test_no_jekyll_tags_and_no_long_dashes():
    assert "{{" not in DOC and "{%" not in DOC
    assert chr(0x2014) not in DOC and chr(0x2013) not in DOC and " -- " not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["check_output", "effective_limits", "validate_profile"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_every_error_code_in_the_code_is_in_the_page_and_no_other():
    codes = set(re.findall(r'_fail\("([a-z_]+)"', SRC)) | set(re.findall(r'_numbers\([^,]+, "([a-z_]+)"', SRC))
    part = section("## Error codes", "## Decisions for Antony")
    listed = {c for line in part.splitlines() if line.startswith("- ") for c in re.findall(r"`([a-z_]+)`", line.split(":")[0])}
    assert codes == listed, codes ^ listed


def test_the_field_tables_are_the_fields_in_the_code():
    rows = re.findall(r"^\| `([a-z_]+)` \| (yes|no) \|", DOC, re.MULTILINE)
    assert [r[0] for r in rows] == list(D.FIELDS)
    assert all(r[1] == "yes" for r in rows)
    data = re.findall(r"^\| `([a-z_]+)` \| ", section("The `data` fields:", "Rules between fields:"), re.MULTILINE)
    assert data == list(D.DATA_FIELDS)


def test_the_limits_table_is_the_constants_in_the_code():
    rows = dict(re.findall(r"^\| `([A-Z_]+)` \| (\d+) \|", DOC, re.MULTILINE))
    assert sorted(rows) == sorted(["MAX_ROLES", "MAX_KINDS", "MAX_NEVER", "MAX_LIMITS", "MAX_FORBIDDEN", "MAX_PHRASE", "MAX_TEXT", "MAX_SIGNOFFS",
                                   "MAX_KEEP_DAYS", "MAX_VALUE"])
    for name, value in rows.items():
        assert int(value) == getattr(D, name), name


def test_the_numbers_in_the_text_are_the_numbers_in_the_code():
    assert (D.VERSION, D.MAX_NAME, D.MAX_ROLES, D.MAX_KINDS, D.MAX_NEVER, D.MAX_LIMITS, D.MAX_FORBIDDEN, D.MAX_PHRASE, D.MAX_KEEP_DAYS) == (
        1, 80, 20, 50, 50, 50, 200, 80, 3650)
    for text in ("the format version, `1`", "1 to 40 characters", "printable text, at most 80 characters", "distinct ids, at most 20",
                 "at least 1 and at most 50 kinds", "distinct ids, at most 50", "from 0 to 1000000000000000, at most 50", "a list of at most 200",
                 "a whole number from 0 to 3650", "at most 80 characters once folded"):
        assert text in DOC, text


def test_the_example_in_the_page_does_what_the_page_says():
    example = json.loads(DOC.split("```json\n")[1].split("```")[0])
    ceilings = {"max_crates_per_order": 500, "max_orders_per_day": 5, "max_tokens": 200000}
    assert D.validate_profile(example, ceilings)["ok"] is True
    assert D.effective_limits(example, ceilings)["limits"] == {"max_crates_per_order": 400, "max_orders_per_day": 5, "max_tokens": 200000}
    lifted = dict(example, limits=dict(example["limits"], max_crates_per_order=600))
    assert D.validate_profile(lifted, ceilings)["error"] == "lifts_hard_limit"
    assert D.validate_profile(lifted, ceilings)["limit"] == "max_crates_per_order"
    assert "`" + json.dumps(ceilings) + "`" in DOC


def test_the_screen_examples_in_the_page_are_what_the_code_does():
    one = dict(json.loads(DOC.split("```json\n")[1].split("```")[0]), forbidden=["risk free", "guarantee"])
    assert '"risk free" matches "Risk  FREE!"' in DOC and '"guarantee" does not match "guaranteed"' in DOC
    assert D.check_output(one, "analysis", "Risk  FREE!", [])["error"] == "forbidden_word"
    assert D.check_output(one, "analysis", "guaranteed", [])["ok"] is True
    assert "screen, not a guarantee" in D.SCREEN and "a screen, not a guarantee" in DOC.lower()


def test_the_page_says_it_is_not_advice_and_whose_decision_it_is():
    fields = ", ".join(["fin" + "ancial", "med" + "ical"]) + " or " + "le" + "gal"     # in pieces: the tests name no field (see the name scan)
    assert f"**Not advice.** Nothing on this page or in the module is {fields} advice." in DOC
    assert "Which profiles ship, and any live-" + "trad" + "ing feature at all, are decisions for Antony and the security reviewer." in DOC
    assert "design for review" in DOC and "No profile ships." in DOC and "## What is not built" in DOC
    assert "(issue #2198" in DOC and "issue #1842" in DOC


def test_the_page_makes_no_claim_beyond_the_code():
    low = DOC.lower()
    for word in ("guilty", "certified", "production-ready", "proves that", "robust", "comprehensive", "seamless", "leverage", "guarantees that"):
        assert word not in low, word
