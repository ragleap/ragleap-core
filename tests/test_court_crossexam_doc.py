"""docs/court-crossexam.md says what core/court/crossexam.py does: its functions, words, limits, error codes and what it does not do."""
import inspect
import pathlib
import re

from core.court import messages as M

ROOT = pathlib.Path(__file__).resolve().parent.parent
FUNCTIONS = ["answer", "ask", "expire", "missing_requests", "next_round", "round_limit", "state"]
CODES = {"bad_records", "too_many_records", "bad_budget", "bad_round_tokens", "bad_limit", "limit_changed", "round_limit", "round_not_started",
         "rounds_left", "bad_budget_spent", "closed", "bad_claims", "bad_evidence", "not_a_critic", "unknown_claim", "bad_evidence_ref",
         "unknown_evidence", "duplicate_question", "too_many_questions", "unknown_question", "already_answered", "late_answer",
         "answer_by_critic", "answer_needs_form", "one_form_only", "bad_text", "calculation_wrong", "calculation_invalid",
         "not_a_calculation", "bad_admission"}
LOCATOR_CODES = {"bad_locator", "locator_bounds_unavailable", "locator_out_of_bounds"}
OTHER_NAMES = {"computed", "detail", "question", "messages", "locators"}     # result keys and modules that may be named next to a code


def _module():
    from core.court import crossexam                 # imported here so that each test reports its own failure
    return crossexam


def _page():
    return (ROOT / "docs" / "court-crossexam.md").read_text(encoding="utf-8")


def _flat():
    return " ".join(_page().split())


def _section(name):
    found = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(name), _page(), re.S | re.M)
    assert found, "no section " + name
    return found.group(1)


def test_the_page_has_no_jekyll_tags_and_says_that_nothing_calls_the_module_yet():
    page = _page()
    assert "{{" not in page and "{%" not in page
    assert "library only, nothing calls it yet" in page


def test_every_function_has_its_own_heading_and_no_heading_names_a_function_that_does_not_exist():
    X = _module()
    public = sorted(n for n, f in inspect.getmembers(X, inspect.isfunction) if not n.startswith("_") and f.__module__ == X.__name__)
    assert public == FUNCTIONS
    headings = [h[3:].strip() for h in _page().splitlines() if h.startswith("## ")]
    assert sorted(h for h in headings if re.fullmatch(r"[a-z][a-z0-9_]*", h)) == FUNCTIONS


def test_the_error_codes_in_the_source_are_the_complete_list():
    assert set(re.findall(r'_fail\("([a-z_]+)"', inspect.getsource(_module()))) == CODES


def test_the_error_codes_in_the_page_are_the_ones_in_the_code_and_the_other_way_round():
    in_code = set(re.findall(r'_fail\("([a-z_]+)"', inspect.getsource(_module())))
    from_messages = set(re.findall(r'_fail\("([a-z_]+)"', inspect.getsource(M)))
    named = set(re.findall(r"`([a-z_]+)`", _section("Error codes")))
    assert in_code <= named, sorted(in_code - named)
    unknown = named - in_code - from_messages - LOCATOR_CODES - OTHER_NAMES - set(FUNCTIONS)
    assert not unknown, sorted(unknown)
    assert LOCATOR_CODES <= named


def test_the_words_in_the_page_are_the_words_in_the_code():
    X, page = _module(), _page()
    assert len(M.ASKS) == 9 and X.ADMISSIONS == ("assumption", "not_in_file")
    assert (X.ROLE_CRITIC, X.ROLE_ADVOCATE) == ("critic", "advocate")
    for word in M.ASKS + X.ADMISSIONS + ("open", "answered", "admitted", "unanswered"):
        assert ("`%s`" % word) in page, word


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    X, flat = _module(), _flat()
    assert (X.MAX_ROUNDS, X.MAX_QUESTIONS, X.MAX_RECORDS) == (10, 200, 10000)
    for text in ("at most 10 rounds", "at most 200 questions", "at most 10000 records"):
        assert text in flat.lower(), text


def test_the_page_states_the_limits_of_what_these_records_show():
    flat = _flat()
    for sentence in ("The caller writes the entries with `prooflog.append`; nothing here writes to the log.",
                     "The claim row in the ledger is never changed.",
                     "The verdict gate does not read these records yet.",
                     "A role is a word supplied by the caller.",
                     "The calculation check is arithmetic only.",
                     "A `not_in_file` admission is a proposal and starts no search.",
                     "The bounds come from the trusted caller, never from the answer."):
        assert sentence in flat, sentence


def test_the_page_states_what_the_log_report_and_the_replay_leave_out():
    flat = _flat()
    for sentence in ("For a citation or a calculation, `checks` holds what was checked, and `prooflog.log_gate_result` can write it to the log.",
                     "The report of the proof log shows the first 300 characters of a missing text.",
                     "`state` does not check that a recorded calculation is a calculation, or that the claim and the evidence item of a recorded "
                     "question exist in the case.",
                     "`seq` is a whole number from 1 to 2**53-1."):
        assert sentence in flat, sentence


def test_the_page_explains_how_a_cross_examination_closes():
    part = " ".join(_section("expire").split())
    for reason in ("round_limit", "no_open_questions", "budget"):
        assert ("`%s`" % reason) in part, reason
    assert "`budget_spent` is the caller's word." in part
    assert "If writing was cut off, call `expire` again." in part
    assert "A limit of 0 means no cross-examination can start." in _flat()


def test_the_page_says_what_state_reports_about_a_citation_answer():
    part = " ".join(_section("state").split())
    assert ("`cited` holds, for each question that was answered by a citation, the evidence item and its hash: "
            '`{question id: {"evidence": "E3", "sha256": "..."}}`.') in part
    assert "Only the first valid answer counts." in part
