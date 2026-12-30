"""docs/court-closure.md says what core/court/closure.py does: its function, codes, limits, and what a closed package does not show."""
import inspect
import pathlib
import re

from core.court import crossexam, ledger, orchestrator, prooflog

ROOT = pathlib.Path(__file__).resolve().parent.parent
REFUSALS = {"bad_file", "too_many_claims", "bad_records", "too_many_records", "bad_chain", "chain_not_verified", "chain_broken", "log_not_whole",
            "bad_integrity", "bad_packages", "too_many_packages", "claim_in_two_packages", "bad_replication"}
SECTIONS = ["What it is for", "Who reads the database", "evaluate", "The five conditions", "The result", "Reason codes", "Refusal codes", "Limits",
            'The word "closed"']
NOT_ACCURACY = "Coverage counts say what was checked and cited. They are not accuracy. Accuracy is measured only on known-answer cases."


def _module():
    from core.court import closure                   # imported here so that each test reports its own failure
    return closure


def _page():
    return (ROOT / "docs" / "court-closure.md").read_text(encoding="utf-8")


def _flat():
    return " ".join(_page().split())


def _section(name):
    found = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(name), _page(), re.S | re.M)
    assert found, "no section " + name
    return " ".join(found.group(1).split())


def _codes(name):
    """The codes a section lists: every line of its list starts with one."""
    found = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(name), _page(), re.S | re.M)
    assert found, "no section " + name
    return re.findall(r"^- `([a-z_]+)`", found.group(1), re.M)


def test_the_page_has_no_jekyll_tags_and_says_that_nothing_calls_the_module_yet():
    page = _page()
    assert "{{" not in page and "{%" not in page
    assert "library only, nothing calls it yet" in page


def test_the_sections_are_there_in_order_and_the_one_function_has_its_own():
    X = _module()
    assert re.findall(r"^## (.+)$", _page(), re.M) == SECTIONS
    public = [n for n, f in inspect.getmembers(X, inspect.isfunction) if not n.startswith("_") and f.__module__ == X.__name__]
    assert public == ["evaluate"] == [h for h in SECTIONS if re.fullmatch(r"[a-z][a-z0-9_]*", h)]
    assert "`evaluate%s`" % str(inspect.signature(X.evaluate)).split(" ->")[0] in _section("evaluate")


def test_the_reason_codes_in_the_page_are_the_ones_in_the_code_in_the_same_order():
    assert _codes("Reason codes") == list(_module().REASONS)


def test_the_refusal_codes_in_the_page_are_the_ones_in_the_code():
    assert set(re.findall(r'_fail\("([a-z_]+)"', inspect.getsource(_module()))) == REFUSALS
    listed = _codes("Refusal codes")
    assert sorted(listed) == sorted(REFUSALS)
    part = _section("Refusal codes")
    for word in ("record", "gap", "prev", "digest", "seq", "problem"):
        assert ("`%s`" % word) in part, word
    assert 'Every refusal carries `"closed": False`.' in part


def test_the_recipe_names_the_five_functions_the_caller_uses():
    part = _section("Who reads the database")
    for call in ("ledger.case_file", "prooflog.read", "prooflog.verify", "ledger.verify_integrity", "replication.agreement"):
        assert "`" + call in part, call
    assert "The caller reads the database; nothing here does." in part


def test_each_condition_says_what_shows_it_and_what_that_does_not_show():
    part = _section("The five conditions")
    names = re.findall(r"^### `([a-z]+)`$", _page(), re.M)
    assert names == list(_module().CONDITIONS)
    pieces = re.split(r"### `[a-z]+`", part)[1:]
    assert len(pieces) == 5
    for name, piece in zip(names, pieces):
        assert "What shows it:" in piece and "What it does not show:" in piece, name


def test_the_result_names_its_keys_and_the_counts():
    part = _section("The result")
    for word in ("head", "length", "packages", "coverage", "closed", "state", "conditions", "reasons", "reasons_total", "claims", "claims_checked", "figures",
                 "citations", "citations_located", "located_by_quote", "located_by_answer", "questions", "questions_open", "questions_answered",
                 "questions_admitted", "questions_unanswered", "crossexam_skipped", "crossexam_ignored"):
        assert ("`%s`" % word) in part, word


def test_the_numbers_in_the_page_are_the_numbers_of_the_modules_they_come_from():
    part = _section("Limits")
    assert (crossexam.MAX_RECORDS, prooflog.MAX_PAYLOAD, orchestrator.MAX_PACKAGES, ledger.MAX_REFS, ledger.MAX_TEXT) == (10000, 20000, 64, 200, 5000)
    for text in ("at most 10000 records", "at most 20000 characters for each payload", "at most 64 packages", "at most 200 claims in one package",
                 "at most 5000 claims in the case file", "at most 5000 evidence items in the case file", "at most 200 evidence refs in one claim",
                 "at most 5000 characters in a claim text", "at most 200 reasons listed for one package"):
        assert text in part, text


LIMITS = [
    "The list of claims of a package comes from the caller. Nothing in the ledger or the log ties a claim to a package.",
    "A record of the right form counts. Anyone who can add a log record can add one. The function does not compute a check again.",
    "The subject of a check record is the word of whoever wrote it.",
    "A quote position is a character range, not a typed locator. Typed locators are stored per claim and checked against admitted evidence bounds; neither establishes that the evidence supports the claim.",
    "A citation shows that the place exists, not that it supports the claim.",
    "The case file is table data that the chain does not cover.",
    "A case with no cross-examination has no open question.",
    "The verdict gate does not read these results. A claim of an open package can still support a verdict.",
    "The replication report is the caller's word and is not tied to the case.",
    "A not-in-file admission keeps a package open for good; no record resolves it yet.",
    '"Never split a package of one checker call or one citation" is not enforced by any code.',
    "No record of a stop is written here.",
    "A log with more than 10000 records cannot be evaluated.",
    "A log record written by hand in another JSON form is reported as a broken chain.",
    "The result is true for the head and length it names, and for nothing later.",
    "A citation answer counts as a position whatever its `tokens` value is, because the cross-examination does not compare it. "
    "A check record counts in favour only with 0 tokens.",
    "The time grows with the size of the input; an input near the limits can take tens of seconds.",
    NOT_ACCURACY,
    "Closed does not mean true.",
]


CLARIFIED = [
    "A payload may be nested at most 8 levels deep, the payload itself included, as `prooflog.append` accepts it.",
    "A payload that was written with numbers as keys can be reported as a broken chain too, because its keys sort in another way when they are read back.",
    "One `numbers` record that matches is enough, also when others do not match, unless another check of the claim did not pass.",
    "An integrity answer about another number of items than the case file holds is `bad_integrity`: read both again.",
    "`figures` and `citations` are also `false` when the package has no claims or the row of a claim is missing or malformed, because nothing was read that shows them.",
    "Reasons about a claim come first, in the order of the claims; reasons about the package come after them.",
    "A claim whose row is missing or malformed is left out of `claims_checked` too.",
    "The `coverage` of the whole call holds the sums of the counts of the packages, and two more.",
]


def test_the_rules_that_decide_unclear_cases_are_on_the_page():
    flat = _flat()
    missing = [sentence for sentence in CLARIFIED if sentence not in flat]
    assert not missing, missing
    assert _module().MAX_DEPTH == prooflog.MAX_DEPTH == 8


def test_every_limit_of_the_result_is_on_the_page():
    flat = _flat()
    missing = [sentence for sentence in LIMITS if sentence not in flat]
    assert not missing, missing


def test_the_page_names_accuracy_only_to_say_that_coverage_is_not_that():
    flat = _flat()
    assert NOT_ACCURACY in flat
    assert "accura" not in flat.replace(NOT_ACCURACY, "").lower()


def test_the_page_tells_the_meanings_of_closed_apart():
    part = _section('The word "closed"')
    for name in ("closure.evaluate", "package.closed", "reuse.measures", "orchestrator.next_step", "crossexam.state", "ledger.close_case"):
        assert name in part, name
    assert "A package can be `package.closed` for `resume` and `reuse` and open here." in part
