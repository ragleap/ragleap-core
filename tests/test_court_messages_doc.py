"""docs/court-messages.md names every error the message format can give, and only those."""
import inspect
import pathlib
import re

from core.court import messages as M

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-messages.md").read_text()
SRC = inspect.getsource(M)
PUBLIC = sorted(n for n, f in inspect.getmembers(M, inspect.isfunction) if not n.startswith("_") and f.__module__ == M.__name__)
CODES = ["bad_checker", "bad_claim", "bad_evidence", "bad_hash", "bad_message", "bad_receiver", "bad_result", "bad_sender",
         "bad_text", "bad_verdict", "duplicate_evidence", "hash_count", "message_too_long", "missing_ref", "refs_not_allowed",
         "self_message", "text_too_long", "tokens_mismatch", "too_many_evidence", "unknown_field", "unknown_kind",
         "missing_claim", "missing_evidence", "missing_text", "missing_checker", "missing_result", "missing_verdict"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_the_functions_the_kinds_and_the_verdicts_are_in_the_page():
    assert PUBLIC == ["check", "count", "digest", "make", "render", "to_record"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in ("The format", "What each kind must carry", "The token count is not the sender's to claim", "The functions", "What this does not do"):
        assert name in headings, name
    for name in PUBLIC:
        assert ("`%s(" % name) in DOC or ("`%s`" % name) in DOC, name
    for kind in M.KINDS:
        assert ("`%s`" % kind) in DOC, kind
    for verdict in ("proven", "likely", "not proven", "cannot decide"):
        assert verdict in DOC, verdict


def test_every_error_code_in_the_code_is_in_the_page_and_the_other_way_round():
    in_code = {c for c in CODES if ('"%s"' % c) in SRC or ('"missing_" + need' in SRC and c.startswith("missing_"))}
    assert in_code == set(CODES)
    for code in CODES:
        assert ("`%s`" % code) in DOC, code
    named_in_doc = set(re.findall(r"`([a-z_]+)`", DOC))
    for word in named_in_doc:
        if word.startswith(("bad_", "missing_", "unknown_", "duplicate_", "hash_", "refs_", "self_", "text_", "tokens_", "too_many_", "message_too_", "refs_not_")) \
                or word in ("self_message", "refs_not_allowed"):
            assert word in CODES, word


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (M.MAX_TEXT, M.MAX_EVIDENCE, M.MAX_MESSAGE_TOKENS, M.HASH_CHARS, M.MAX_NAME) == (400, 20, 400, 64, 40)
    for text in ("at most 400 characters", "at most 20", "over 400 tokens", "64 hex characters", "up to 40 characters"):
        assert text in DOC, text
    assert set(M.RESULTS) == {"pass", "fail", "inconclusive"} and "`inconclusive`" in DOC


def test_the_page_says_nothing_calls_it_yet_and_what_it_does_not_do():
    assert "Nothing calls these functions yet" in DOC
    assert "It does not decide whether a claim is true" in DOC
    assert "not that the agent that sent it was honest" in DOC
    for limit in ("stage C3", "stage C4", "#1880", "#1882", "#1836"):
        assert limit in DOC, limit
