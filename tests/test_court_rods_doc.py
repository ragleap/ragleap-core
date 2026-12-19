"""docs/court-rods.md says what core/court/rods.py does: functions, refusal codes, limits."""
import inspect
import pathlib
import re

from core.court import rods as R

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-rods.md").read_text()
SRC = inspect.getsource(R)
PUBLIC = sorted(n for n, f in inspect.getmembers(R, inspect.isfunction) if not n.startswith("_") and f.__module__ == R.__name__)


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading_except_limits():
    assert PUBLIC == sorted(["admit_spawn", "check_progress", "counters", "fuse", "limits", "live_state", "near_duplicate_flags", "package_gain",
                             "refusal_payload", "spawn_payload"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        if name != "limits":
            assert name in headings, name
    assert "`limits(**overrides)`" in DOC


def test_every_refusal_code_is_in_the_page_and_the_page_lists_no_other():
    listed = re.findall(r"^- `([a-z_]+)`", DOC.split("The refusal codes:")[1].split("Other answers are")[0], re.M)
    assert sorted(listed) == sorted(R.REFUSALS) == sorted(set(R.REFUSALS))
    for code in R.REFUSALS:
        assert ('"%s"' % code) in SRC
    for other in re.findall(r'_fail\("([a-z_]+)"', SRC):
        assert ("`%s`" % other) in DOC, other


def test_the_limits_table_is_the_limits_in_the_code():
    rows = {a: (b, c) for a, b, c in re.findall(r"^\| `([a-z_]+)` \| (\d+) \| (\d+) \|", DOC, re.M)}
    assert sorted(rows) == sorted(R.DEFAULTS)
    for name, (default, highest) in rows.items():
        assert (int(default), int(highest)) == (R.DEFAULTS[name], R.HIGHEST[name]), name


def test_the_numbers_in_the_text_are_the_numbers_in_the_code():
    assert (R.MAX_RECORDS, R.MAX_TEXT, R.MAX_INPUTS, R.MAX_TEMPLATES, R.MAX_FLAGS) == (5000, 2000, 50, 200, 20)
    for text in ("more than 5000", "at most 2000 characters", "at most 50 inputs", "At most 200 templates", "(at most 20)", "at least 4/5 of its words", "1 to 64 letters",
                 "last 60 seconds", "`orchestrator` is the name"):
        assert text in DOC, text
    assert R.NEAR.numerator == 4 and R.NEAR.denominator == 5 and R.ORCHESTRATOR == "orchestrator" and R.ROLES == ("leader", "specialist", "worker")


def test_the_page_makes_no_claim_beyond_the_code():
    low = DOC.lower()
    for word in ("guilty", "certified", "production-ready", "proves that", "fbi", "secure"):
        assert word not in low, word
    assert "library only, nothing calls it yet" in DOC and "(issue #2100" in DOC
