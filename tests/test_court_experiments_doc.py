"""docs/court-experiments.md describes every public part of core/court/experiments.py, and the example output on the page is what the bundled run really produces."""
import inspect
import json
import pathlib

from core.court import experiments as x

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "court-experiments.md").read_text(encoding="utf-8")
PUBLIC = sorted(n for n, o in inspect.getmembers(x) if not n.startswith("_") and getattr(o, "__module__", None) == x.__name__
                and (inspect.isfunction(o) or inspect.isclass(o)))


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_public_function_has_a_section_and_nothing_else_does():
    heads = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    named = sorted({n for h in heads for n in h.replace(" and ", " ").split() if n in PUBLIC})
    assert named == PUBLIC, (named, PUBLIC)
    assert PUBLIC == ["cannot_decide_executor", "compare_reports", "load_cases", "main", "run_experiment", "validate_case", "validate_cases"]


def test_the_example_on_the_page_is_the_bundled_fixture_run():
    loaded = x.load_cases(ROOT / "benchmarks" / "court_cases.json")
    assert loaded["ok"]
    summary = x.run_experiment(loaded["cases"], x.cannot_decide_executor, seed=1838)["summary"]
    shown = json.loads(DOC.split("A genuine run")[1].split("```json\n")[1].split("```")[0])
    for key, value in shown.items():
        assert summary[key] == value, key
    assert "1 of 5 verdicts and 0 of 4 answers" in DOC


def test_the_page_states_the_limits_and_the_missing_is_not_zero_rule():
    for text in ("no network, no database, and no model of its own", "never passed to the executor",
                 "Missing is not zero", "counted apart and left out of the accuracy",
                 "The court run (C4, #1836) and real runs (C7, #1839) are not built yet",
                 "A seed does not make a real model deterministic", "never sees the case's `metadata`"):
        assert text in DOC, text
    assert x.MODES == ("single_agent", "review_panel", "full_court") and x.REPORT_VERSION == 1
    assert "`single_agent`, `review_panel` or `full_court`" in DOC
