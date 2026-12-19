"""docs/court-messages.md says what core/court/messages.py does: its functions, fields, limits and error codes."""
import inspect
import pathlib
import re

from core.court import messages as M

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-messages.md").read_text()
SRC = inspect.getsource(M)
PUBLIC = sorted(n for n, f in inspect.getmembers(M, inspect.isfunction) if not n.startswith("_") and f.__module__ == M.__name__)
CODES = ["not_a_message", "unknown_field", "missing_field", "bad_version", "bad_case", "bad_seq", "bad_name", "bad_kind", "bad_claim_ref",
         "bad_evidence_refs", "bad_evidence_hash", "bad_text", "bad_tokens", "tokens_mismatch", "tokens_missing", "claim_needs_ref",
         "vote_needs_verdict", "request_needs_text", "bad_ask", "question_needs_claim", "digest_mismatch", "digest_missing", "too_big", "not_json"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["canonical", "digest", "evidence_hash", "from_wire", "make", "to_wire", "validate"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_every_error_code_is_in_the_code_and_in_the_page_and_the_other_way_round():
    for code in CODES:
        assert ('"%s"' % code) in SRC, code
        assert ("`%s`" % code) in DOC, code
    in_code = set(re.findall(r'_fail\("([a-z_]+)"', SRC))
    assert in_code == set(CODES)


def test_the_fields_and_kinds_in_the_page_are_the_ones_in_the_code():
    assert M.FIELDS == ("v", "case", "seq", "from", "to", "kind", "claim", "evidence", "evidence_hash", "text", "tokens", "ask")
    for field in M.FIELDS + ("digest",):
        assert ("| `%s`" % field) in DOC or ("`%s`" % field) in DOC, field
    for kind in M.KINDS:
        assert ("`%s`" % kind) in DOC, kind
    from core.court.tokens import VERDICTS
    for verdict in VERDICTS:
        assert ("`%s`" % verdict) in DOC, verdict


def test_the_page_describes_the_question_kind_its_ask_words_and_the_new_make_signature():
    assert "question" in M.KINDS and "`question`" in DOC and "| `ask`" in DOC
    for word in ("why", "where", "what", "when", "who", "how", "how much", "what if", "what else"):
        assert word in M.ASKS and ("`%s`" % word) in DOC, word
    assert 'make(case, seq, sender, to, kind, claim=None, evidence=(), evidence_hash_value=None, text="", ask=None)' in DOC
    assert "court-crossexam.md" in DOC


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (M.MAX_TEXT, M.MAX_EVIDENCE, M.MAX_NAME, M.MAX_WIRE, M.VERSION) == (500, 50, 60, 6000, 1)
    for text in ("at most 500 characters", "at most 50", "at most 60 characters", "over 6000 characters", "always 1", "36 characters"):
        assert text in DOC, text
    assert "At most 500 characters of text, 50 evidence ids, 60 characters in a name and 6000 characters on the wire" in DOC


def test_the_page_says_nothing_calls_it_and_why_there_is_no_hidden_language():
    assert "library only, nothing calls it yet" in DOC
    assert "hidden vector channel" in DOC and "reasoning that a human can read" in DOC
    assert "It does not prove that the message is true" in DOC
