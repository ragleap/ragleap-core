"""docs/court-registry.md says what core/court/registry.py does."""
import inspect
import json
import pathlib
import re

from core.court import registry as R
from core.court import rods

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-registry.md").read_text()
SRC = inspect.getsource(R)


def test_no_jekyll_tags_and_the_status_line():
    assert "{{" not in DOC and "{%" not in DOC
    assert "library only, nothing calls it yet" in DOC and "(issue #2085" in DOC


def test_every_public_function_has_its_own_heading():
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    public = sorted(n for n, f in inspect.getmembers(R, inspect.isfunction) if not n.startswith("_") and f.__module__ == R.__name__)
    assert public == ["plan", "spawn_request", "validate_registry"]
    assert "plan" in headings and "spawn_request" in headings and "`validate_registry(registry)`" in DOC


def test_every_error_code_in_the_code_is_in_the_page():
    for code in sorted(set(re.findall(r'_fail\("([a-z_]+)"', SRC)) | {"bad_registry"}):
        assert ("`%s`" % code) in DOC, code


def test_the_example_registry_in_the_page_is_valid_and_gives_a_plan():
    block = DOC.split("```json")[1].split("```")[0]
    registry = json.loads(block)
    assert R.validate_registry(registry)["ok"] is True
    out = R.plan({"id": "k", "tokens": 20000, "claims": [{"id": "c1", "question": "q", "fields": ["xenobotany"], "evidence_types": ["photo"]},
                                                         {"id": "c2", "question": "r", "fields": ["unlisted"]}]}, registry)
    assert out["ok"] is True and out["plan"]["unmatched"] == ["c2"]


def test_the_numbers_in_the_text_are_the_numbers_in_the_code():
    assert (R.VERSION, R.MAX_TEMPLATES, R.MAX_CHECKERS, R.MAX_PACKS, R.MAX_ITEMS, R.MAX_CLAIMS, R.MAX_CANDIDATES, R.MAX_NODES) == (1, 200, 200, 50, 50, 20, 4, 200000)
    assert (R.MAX_QUESTION, R.MAX_CASE_TOKENS, R.MAX_TOKENS) == (1900, 1_000_000_000, 1_000_000)
    for text in ("at most 200 templates, 200 checkers, 50 packs and 50 items", "(1 to 20)", "at most 1900 characters", "(200000 steps)", "1 to 1000000000",
                 "at most the four best fits", "10000 for each shared field, 100 for each shared evidence type and 1 for each shared tag",
                 "at most 24 characters, the other ids at most 32", "(1 to 3 different templates per claim, default 1)", "at most 24, no dot"):
        assert text.lower() in DOC.lower(), text
    assert R.CEILING == {"A": None, "B": "likely", "C": "cannot decide"} and rods.ROLES == ("leader", "specialist", "worker")
    assert "nothing for level `A`, `likely` for `B` and `cannot decide` for `C`" in DOC


def test_the_page_makes_no_claim_beyond_the_code():
    low = DOC.lower()
    for word in ("guilty", "certified", "production-ready", "proves that", "fbi", "secure"):
        assert word not in low, word
    assert "does not decide whether a claim is true" in DOC and "never guesses" in DOC
