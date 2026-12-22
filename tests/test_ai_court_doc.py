"""docs/ai-court.md is a design page: it must stay honest, safe for Jekyll, and consistent with the sub-agent limits in the code."""
import pathlib
import re

from core import subagents

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "ai-court.md").read_text()
SECTIONS = ["What it is for", "Target levels", "The case file", "The evidence ledger", "Roles", "How a case runs", "The n-agent method", "Verdicts",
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
                "#1844", "#1845", "#1846", "#1847", "#1848", "#1849", "#2058"):
        assert ref in stages, ref


# ---------------------------------------------------------------- the n-agent method (#2058)

def _method():
    found = re.search(r"^## The n-agent method\n(.*?)(?=^## )", DOC, re.S | re.M)
    assert found, "no section The n-agent method"
    return " ".join(found.group(1).split())


def test_the_method_has_its_five_steps_in_order():
    part = _method()
    steps = ["**Fission.**", "**Three sides.**", "**Cross-examination.**", "**Fusion.**", "**When splitting stops.**"]
    places = [part.find(step) for step in steps]
    assert -1 not in places and places == sorted(places), dict(zip(steps, places))


def test_the_method_says_what_is_built_and_what_is_not():
    part = _method()
    built, _, missing = part.partition("Not built:")
    assert "Built as libraries that no court run calls yet:" in built and missing
    assert "Some of these libraries use each other, and `replication.py` has a command line of its own." in missing
    for name in ("orchestrator.py", "registry.py", "packages.py", "rods.py", "crossexam.py", "closure.py", "strategies.py", "proof.py", "prooflog.py", "replication.py"):
        assert "`%s`" % name in built, name
    missing = missing.split(". ")[0]
    for name in ("fusion (#1925)", "the court run (#1836)", "any model call"):
        assert name in missing, name
    assert "work packages" in built and "work packages" not in missing


def test_the_table_of_what_is_built_fits_the_files_and_the_top_of_the_page_points_to_it():
    court = pathlib.Path(__file__).resolve().parent.parent / "core" / "court"
    built, _, _ = _method().partition("Not built:")
    names = re.findall(r"`([a-z_]+\.py)`", built)
    assert len(names) == 10 and all((court / name).is_file() for name in names), names
    assert "packages.py" in names and not (court / "fusion.py").exists()       # fusion is the plan of #1925
    top = DOC.split("## What it is for")[0]
    assert "Nothing else on this page is built yet" not in top
    assert 'the table of what is built and what is not is in the section "The n-agent method".' in top


def test_the_method_links_to_the_two_pages_and_explains_one_answer():
    part = _method()
    assert "court-crossexam.md" in part and "court-closure.md" in part
    assert '"Advocates may answer once" means one answer for each question; the number of rounds is limited.' in part
    assert "Critics attack; advocates may answer once." in DOC           # step 4 of "How a case runs" is as it was


def test_the_method_names_the_five_closure_conditions_of_the_code():
    from core.court import closure
    part = _method()
    places = [part.find("| `%s` |" % name) for name in closure.CONDITIONS]
    assert len(places) == 5 and -1 not in places and places == sorted(places), dict(zip(closure.CONDITIONS, places))


def test_the_method_marks_the_rules_that_no_code_enforces():
    part = _method()
    for sentence in ("A package that cannot close within its budget stops with \"cannot decide\" and the exact list of what is missing. "
                     "Two functions return a record of this stop, and the caller writes it to the proof log. "
                     "`packages.result` returns a result with the outcome `no_result` and the reason `budget`, without the list of what is missing. "
                     "`package_flow.decide` returns the payload of a note with the list, at most 50 lines. Neither writes to the log. "
                     "`resume.run_package` keeps a state `stopped` of its own, for a package whose step failed "
                     "too often, which is another rule. A stop by a person is a `human` record that `rods.py` reads.",
                     "A closed package is never split further. A package of one checker call or one citation is never split further either. `package_flow.may_split` answers both questions; no code enforces the answer.",
                     "Fusion of a side starts when all its packages are closed or stopped. No code enforces that yet (#1925)."):
        assert sentence in part, sentence


def test_the_method_does_not_call_coverage_or_agreement_accuracy():
    assert "Verification coverage and replication agreement are not accuracy." in _method()


def test_the_method_tells_the_meanings_of_closed_apart():
    part = _method()
    for name in ("closure.evaluate", "package.closed", "reuse.measures", "orchestrator.next_step", "crossexam.state", "ledger.close_case", "observe.py", "evidence_stop.py"):
        assert "`%s`" % name in part, name
    assert "| `observe.py` | nothing of its own: `Bus.resume_listener` passes `package.closed` on as a checkpoint event |" in part
    assert "| `evidence_stop.py` | the search for missing evidence ended: all of it was admitted, the caller ended it, or a limit or an error did |" in part
