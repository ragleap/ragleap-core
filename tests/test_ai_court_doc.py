"""docs/ai-court.md is a design page: it must stay honest, safe for Jekyll, and consistent with the sub-agent limits in the code."""
import pathlib
import re

from core import subagents

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "ai-court.md").read_text()
SECTIONS = ["What it is for", "Target levels", "The case file", "The evidence ledger", "Roles", "How a case runs", "Verdicts",
            "Mathematics and other checks in code", "Tokens", "How many agents", "Observability", "Threats and answers",
            "Responsible use", "Not promised", "Stages"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_section_is_there_in_order():
    heads = re.findall(r"^## (.+)$", DOC, re.M)
    assert heads == SECTIONS


def test_it_says_it_is_design_only_and_not_a_claim_and_lists_what_is_not_promised():
    assert "Status: **design, plus stages C1, C2 and C3, the proof gates, the typed messages and the proof log" in DOC and "off by default (`COURT_ENABLED`)" in DOC and "plain functions that call each other but that nothing else calls yet" in DOC
    assert "not a security, legal or compliance claim" in DOC and "does not say the court solves cases" in DOC
    not_promised = DOC.split("## Not promised")[1].split("## Stages")[0]
    for text in ("Solving cases", "a guarantee against wrong verdicts", "results on a real case before the backtests exist"):
        assert text in not_promised


def test_the_verdict_types_and_the_wording_rule():
    for word in ("**Proven**", "**likely**", "**not proven**", "**cannot decide**"):
        assert word in DOC
    assert 'never "guilty" about a named real person' in DOC


def test_the_numbers_for_the_runner_match_the_code(monkeypatch):
    for name in ("SUBAGENT_MAX_CHILDREN", "SUBAGENT_MAX_PARALLEL", "SUBAGENT_TREE_TOKENS", "SUBAGENT_CHILD_TOKENS"):
        monkeypatch.delenv(name, raising=False)
    default = (subagents.max_children(), subagents.max_parallel(), subagents.tree_tokens(), subagents.child_tokens())
    for name in ("SUBAGENT_MAX_CHILDREN", "SUBAGENT_MAX_PARALLEL"):
        monkeypatch.setenv(name, "9999")
    top = (subagents.max_children(), subagents.max_parallel())
    assert default == (3, 2, 30000, 8000) and top == (5, 4)
    text = DOC.split("## How many agents")[1].split("## Observability")[0]
    assert "defaults to 3 and is at most 5" in text and "defaults to 2 and is at most 4" in text
    assert "defaults to 30000" in text and "to 8000" in text and "depth 1" in text


def test_the_checkers_are_code_and_the_ledger_rules_are_stated():
    assert "**plain code, no model**" in DOC and "never `eval`" in DOC
    assert "stored as **unsupported**" in DOC and "Append-only" in DOC and "Original files are never changed" in DOC


def test_the_stage_issues_named_in_the_page_are_the_ones_filed():
    stages = DOC.split("## Stages")[1]
    for ref in ("#1831", "#1832", "#1833", "#1834", "#1835", "#1836", "#1837", "#1838", "#1839", "#1840", "#1841", "#1842", "#1843",
                "#1844", "#1845", "#1846", "#1847", "#1848", "#1849"):
        assert ref in stages, ref
