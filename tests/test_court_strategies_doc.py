"""docs/court-strategies.md says what core/court/strategies.py does: functions, signals, order, limits and error codes."""
import inspect
import pathlib
import re

from core.court import strategies as S

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-strategies.md").read_text()
SRC = inspect.getsource(S)
PUBLIC = sorted(n for n, f in inspect.getmembers(S, inspect.isfunction) if not n.startswith("_") and f.__module__ == S.__name__)


def test_no_jekyll_tags_and_no_long_dashes():
    assert "{{" not in DOC and "{%" not in DOC
    assert chr(0x2014) not in DOC and chr(0x2013) not in DOC and " -- " not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["next_strategy", "stuck_signals", "validate_registry", "validate_strategy"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_every_error_code_in_the_code_is_in_the_page():
    codes = set(re.findall(r'_fail\("([a-z_]+)"', SRC))
    part = DOC.split("## Error codes")[1].split("## What it does not do")[0]
    listed = {c for line in part.splitlines() if line.startswith("- ") for c in re.findall(r"`([a-z_]+)`", line.split(":")[0])}
    assert codes <= listed, codes - listed
    assert listed - codes == {"bad_limit", "unknown_limit"}           # the rods' own codes, passed on


def test_the_record_table_is_the_fields_in_the_code():
    rows = re.findall(r"^\| `([a-z_]+)` \| (yes|no) \|", DOC, re.MULTILINE)
    assert [r[0] for r in rows] == list(S.FIELDS)
    assert sorted(r[0] for r in rows if r[1] == "yes") == sorted(S.REQUIRED)
    for word in S.CHANGES + S.COSTS + S.NEED_KINDS:
        assert f"`{word}`" in DOC, word


def test_the_signal_table_is_the_signals_in_the_code_in_order():
    rows = re.findall(r"^\| `([a-z_]+)` \| ", DOC.split("## The stuck signals")[1].split("## The order")[0], re.MULTILINE)
    assert rows == list(S.SIGNALS)


def test_the_skip_and_stop_reasons_are_in_the_page_in_order():
    stops = DOC.split("The rods' reasons to stop, in this order:")[1].split("\n")[0]
    assert [c for c in re.findall(r"`([a-z_]+)`", stops) if c not in ("max_tokens", "max_seconds")] == list(S.STOPS)
    skips = DOC.split("`skipped` lists every strategy")[1].split("\n")[0]
    assert re.findall(r"`([a-z_]+)`", skips) == list(S.SKIPS)


def test_the_limits_table_is_the_constants_in_the_code():
    rows = dict(re.findall(r"^\| `([A-Z_]+)` \| (\d+) \|", DOC, re.MULTILINE))
    assert sorted(rows) == sorted(["MAX_RECORDS", "MAX_STRATEGIES", "MAX_NEEDS", "MAX_REGISTERED", "MAX_USES", "MAX_SHOWN", "MAX_TRIED", "MAX_CHECKED",
                                   "MAX_CUT", "REPEATED"])
    for name, value in rows.items():
        assert int(value) == getattr(S, name), name


def test_the_numbers_in_the_text_are_the_numbers_in_the_code():
    assert (S.MAX_STRATEGIES, S.MAX_NEEDS, S.MAX_USES, S.MAX_NAME, S.MAX_TEXT, S.MAX_DEPTH, S.MAX_NODES) == (100, 20, 3, 80, 400, 8, 10_000)
    for text in ("At most 100 strategies", "at most 20 ids", "1 to 3 (default 1)", "at most 80 characters", "at most 400 characters",
                 "1 to 40 characters", "at least 2 `verdict` records", "at most 100 strategies times 3 uses", "deeper than 8 levels",
                 "more than 10000 values", "past the 200", "at most 50", "cut to 300 characters"):
        assert text in DOC, text
    assert S.MAX_RECORDS == 5000 and "| 5000 |" in DOC


def test_the_page_makes_no_claim_beyond_the_code():
    low = DOC.lower()
    for word in ("guilty", "certified", "production-ready", "proves that", "secure", "robust", "comprehensive", "seamless", "leverage"):
        assert word not in low, word
    assert "library only, nothing calls it yet" in DOC and "(issue #2157" in DOC and "issue #1842" in DOC
