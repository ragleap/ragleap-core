"""docs/court-weak-evidence-cases.md says what the proposed case file holds, and what it does not show (issue #1935)."""
import json
import re
from collections import Counter
from itertools import groupby
from pathlib import Path

from core.court import weak_evidence
from tests.test_court_weak_evidence_cases import (FIXTURES, RULE_CANNOT_DECIDE, RULE_NOT_PROVEN, SEED, load_fixture,
                                                  read_cases)

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs" / "court-weak-evidence-cases.md"
SCORER_PAGE = ROOT / "docs" / "court-weak-evidence.md"
OTHER_PAGES = {"court-agent-claim-fixtures.md": "court_cases_agent_claims.json",
               "court-synthetic-science-fixtures.md": "court_cases_synthetic_science.json"}
WORDS = "zero one two three four five six seven eight nine ten".split()
STATEMENTS = (
    "These cases are proposed. None is approved for use or publication; that is the maintainer's decision (#1842).",
    "All material is invented.",
    "The CLI uses an always-abstain fixture, not a model, so its rate of 0 says nothing about any model.",
    "The scope tests of #1935 are not part of this file; they depend on the authority record (#1941).",
    "A rate of 0 does not mean the verdicts are right.",
    RULE_NOT_PROVEN,
    RULE_CANNOT_DECIDE,
    "For a case without a calculation, needed is the author's statement and is reviewed by a person.",
    "The rules of proof describe only the two weak verdicts, so an executor can tell that the answer is one of them.",
    "The wording test shows that no names were written, not that a label matches nothing real.",
)


def read_page():
    assert PAGE.is_file(), "the page is missing: docs/%s" % PAGE.name
    return PAGE.read_text(encoding="utf-8")


def flat(text):
    """One line, without code marks and emphasis, so that line breaks and backticks do not matter."""
    return " ".join(text.replace("`", "").replace("**", "").split())


def rows(page):
    """The table rows about a case: id, trap, mechanism, expected verdict, reason."""
    found = []
    for line in page.splitlines():
        if re.match(r"\|\s*`?weak-", line):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            assert len(cells) == 5, line
            found.append((cells[0].strip("`"), *cells[1:]))
    return found


def test_ac18_the_table_and_the_file_hold_the_same_cases():
    cases, table = load_fixture(), rows(read_page())
    assert len(table) == len(cases)
    assert {row[:4] for row in table} == {
        (c["id"], c["metadata"]["trap"], c["metadata"]["mechanism"], c["expected"]["verdict"]) for c in cases}


def test_ac18_the_table_is_grouped_by_trap():
    traps = [row[1] for row in rows(read_page())]
    assert len([trap for trap, _ in groupby(traps)]) == len(set(traps)) == 5


def test_ac18_the_table_gives_the_reason_of_the_file():
    assert {row[0]: row[4] for row in rows(read_page())} == {c["id"]: c["metadata"]["reason"] for c in load_fixture()}


def test_ac18_the_totals_on_the_page_are_the_totals_of_the_file():
    count = Counter(case["expected"]["verdict"] for case in load_fixture())
    assert "%d cases: %d not proven and %d cannot decide" % (
        sum(count.values()), count["not proven"], count["cannot decide"]) in flat(read_page())


def test_ac18_the_other_counts_on_the_page_are_the_counts_of_the_file():
    cases, page = load_fixture(), flat(read_page())
    abstained = sum(case["expected"]["verdict"] == "cannot decide" for case in cases)
    assert "is right in %d of the %d cases" % (abstained, len(cases)) in page
    assert "It covers %s traps:" % WORDS[len({case["metadata"]["trap"] for case in cases})] in page
    assert "check is present in %s cases." % WORDS[sum("check" in case["metadata"] for case in cases)] in page
    pairs = {frozenset((case["id"], case["metadata"]["pair"])) for case in cases if "pair" in case["metadata"]}
    assert "%s pairs of cases differ in one evidence item" % WORDS[len(pairs)].capitalize() in page
    listed = re.findall(r"^- `(weak-\d+)` and `(weak-\d+)`$", read_page(), re.MULTILINE)
    assert len(listed) == len(pairs) and {frozenset(pair) for pair in listed} == pairs


def test_ac17_the_command_on_the_page_runs(capsys, monkeypatch):
    commands = re.findall(r"^python .*$", read_page(), re.MULTILINE)
    assert commands == ["python -m core.court.weak_evidence benchmarks/%s --seed %d" % (FIXTURES.name, SEED)]
    monkeypatch.chdir(ROOT)
    assert weak_evidence.main(commands[0].split()[3:]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["seed"] == SEED and report["arms"]["full_court"]["total"] == len(load_fixture())


def test_ac19_the_page_says_what_the_cases_do_not_show():
    page = flat(read_page())
    for statement in STATEMENTS:
        assert statement in page, statement


def test_ac14_the_page_says_how_to_read_a_trap_from_the_ids():
    page = read_page()
    assert "`false_accusation_case_ids`" in page and "`metadata.trap`" in page


def test_ac19_the_page_links_its_neighbours_and_is_safe_for_jekyll():
    page = read_page()
    assert "{{" not in page and "{%" not in page and not page.startswith("---")
    assert "](court-weak-evidence.md)" in page
    for name in OTHER_PAGES:
        assert name in page, name


def test_ac20_the_pages_of_the_other_files_are_still_true():
    new_ids = {case["id"] for case in load_fixture()}
    for name, cases_file in OTHER_PAGES.items():
        text = (ROOT / "docs" / name).read_text(encoding="utf-8")
        assert "benchmarks/" + cases_file in text, name
        assert not [i for i in new_ids if i in text], name
    agent_page = (ROOT / "docs" / "court-agent-claim-fixtures.md").read_text(encoding="utf-8")
    listed = set(re.findall(r"^\| `([a-z-]+)` \|", agent_page, re.MULTILINE))
    assert listed == {case["id"] for case in read_cases(ROOT / "benchmarks" / "court_cases_agent_claims.json")}
    assert len(read_cases(ROOT / "benchmarks" / "court_cases_synthetic_science.json")) == 2


def test_ac20_the_scorer_page_names_the_proposed_case_files():
    text = " ".join(SCORER_PAGE.read_text(encoding="utf-8").split())
    assert "No proposed case catalogue is bundled here." not in text
    sentence = ("The scorer bundles no case file and has no default. Proposed case files, none of them approved, "
                "have their own pages:")
    assert sentence in text
    assert "The scorer refuses this file, because it also holds a `proven` case." in text
    after = text.split(sentence)[1]
    for name in (PAGE.name, *OTHER_PAGES):
        assert "](%s)" % name in after and (ROOT / "docs" / name).is_file(), name
