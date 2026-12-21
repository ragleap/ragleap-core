"""docs/court-lessons.md says what core/court/lessons.py does: functions, targets, fields, limits, error codes and what is not built."""
import inspect
import pathlib
import re

from core.court import lessons as L

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-lessons.md").read_text()
SRC = inspect.getsource(L)
PUBLIC = sorted(n for n, f in inspect.getmembers(L, inspect.isfunction) if not n.startswith("_") and f.__module__ == L.__name__)
STATE_CODES = {"bad_state", "broken_chain", "bad_reason", "bad_time", "bad_head", "not_adopted"}


def test_no_jekyll_tags_and_no_long_dashes():
    assert "{{" not in DOC and "{%" not in DOC
    assert chr(0x2014) not in DOC and chr(0x2013) not in DOC and " -- " not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["adopt", "empty_state", "history", "quarantine", "rollback", "screen_private", "seal", "validate_lesson"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_every_error_code_in_the_code_is_in_the_page():
    codes = set(re.findall(r'_fail\("([a-z_]+)"', SRC)) | set(L.PRIVATE_CODES)
    part = DOC.split("## Error codes")[1].split("## What it does not do")[0]
    listed = {c for line in part.splitlines() if line.startswith("- ") for c in re.findall(r"`([a-z_]+)`", line.split(":")[0])}
    assert codes == listed, (codes - listed, listed - codes)


def test_every_code_adopt_can_quarantine_is_a_reason():
    codes = set(re.findall(r'_fail\("([a-z_]+)"', SRC)) - STATE_CODES
    assert codes == set(L.LESSON_CODES) | set(L.GATE_CODES)
    assert set(L.REASONS) == codes | set(L.PRIVATE_CODES) | set(L.CALLER_REASONS)
    for reason in L.CALLER_REASONS:
        assert f"`{reason}`" in DOC.split("## quarantine")[1].split("## history")[0], reason


def test_the_record_table_is_the_fields_in_the_code():
    rows = re.findall(r"^\| `([a-z_]+)` \| yes \|", DOC, re.MULTILINE)
    assert rows == list(L.FIELDS)
    for field in L.PROVENANCE_FIELDS + L.VALIDATION_FIELDS + L.APPROVAL_FIELDS + L.TEMPLATE_FIELDS:
        assert f"`{field}`" in DOC, field


def test_the_targets_and_the_protected_areas_are_the_ones_in_the_code():
    rows = re.findall(r"^\| `([a-z_]+)` \| `([a-z_.]+)` \|", DOC, re.MULTILINE)
    assert rows == [(kind, target) for kind in L.KINDS for target in L.TARGETS[kind]]
    never = DOC.split("What a lesson may never touch")[1].split("Checker levels")[0]
    assert re.findall(r"`([a-z_.]+)`", never.split("\n- ")[1]) == list(L.PROTECTED)
    named = re.findall(r"`([a-z_.]+)`", never.split("\n- ")[2])
    assert named[:9] == list(L.PROTECTED_FIELDS[:9]) and "rods.DEFAULTS" in never
    for area in ("safety_rules", "permissions", "approval_gate", "rods_limits", "proof_gates", "execution_logic"):
        assert area in L.PROTECTED


def test_the_patterns_are_the_ones_in_the_code_in_order():
    part = DOC.split("## screen_private")[1].split("## adopt")[0]
    assert re.findall(r"^- `([a-z_]+)`:", part, re.MULTILINE) == list(L.PATTERNS)
    assert "**This is a screen, not a guarantee.**" in part and "a screen, not a guarantee" in L.SCREEN_NOTE


def test_the_chain_problems_are_the_ones_in_the_code():
    part = DOC.split("## history")[1].split("## Limits")[0]
    found = [c for c in re.findall(r"`([a-z_]+)`", part.split("(the first break: ")[1].split(")")[0])]
    assert found == list(L.CHAIN_PROBLEMS)


def test_the_limits_table_is_the_constants_in_the_code():
    rows = dict(re.findall(r"^\| `([A-Z_]+)` \| (\d+) \|", DOC, re.MULTILINE))
    assert sorted(rows) == sorted(["MAX_LESSON", "MAX_CHAIN", "MAX_DEPTH", "MAX_NODES", "MAX_TEXT", "MAX_EVIDENCE", "MAX_CHECKS", "MAX_CASES",
                                   "MAX_VERSION", "ROLLBACK_ROOM"])
    for name, value in rows.items():
        assert int(value) == getattr(L, name), name
    assert L.MAX_INT == 10 ** 19 and "within 10 to the power 19" in DOC
    for text in ("1 to 40 characters", "1 to 20 distinct refs", "at most 400 characters", "1 to 50 checks", "1 to 100000 cases",
                 "1 to 57 letters", "from 1 to 1000000", "9 or more digits", "9 to 15 digits"):
        assert text in DOC, text


def test_the_page_says_what_is_not_built_and_what_belongs_to_antony():
    assert "library only, nothing calls it yet" in DOC and "(issue #2197, stage 0" in DOC and "issue #2079" in DOC
    assert "It shares nothing. There is no export, no import and no network code." in DOC
    decisions = DOC.split("## Decisions for Antony")[1]
    assert "whether instances ever share lessons" in decisions and 'any public claim about a "network"' in decisions
    principles = DOC.split("## Antony's principles")[1].split("## A lesson is data")[0]
    assert len(re.findall(r"^\d\. \*\*", principles, re.MULTILINE)) == 7


def test_the_page_makes_no_claim_beyond_the_code():
    low = DOC.lower()
    for word in ("guarantees", "certified", "production-ready", "proves that", "secure", "robust", "comprehensive", "seamless", "leverage",
                 "federated", "trusted network"):
        assert word not in low, word
