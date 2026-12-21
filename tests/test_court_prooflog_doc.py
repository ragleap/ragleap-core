"""docs/court-prooflog.md says what core/court/prooflog.py and the table court_log do: functions, kinds, limits, error codes, columns."""
import inspect
import pathlib
import re

import pytest

from core.court import hypotheses as H
from core.court import ledger as L
from core.court import prooflog as G

ROOT = pathlib.Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs" / "court-prooflog.md").read_text()
SRC = inspect.getsource(G)
SCHEMA = (ROOT / "db" / "schema.sql").read_text()
PUBLIC = sorted(n for n, f in inspect.getmembers(G, inspect.isfunction) if not n.startswith("_") and f.__module__ == G.__name__)
CODES = ["bad_id", "bad_kind", "bad_agent", "bad_tokens", "bad_payload", "payload_too_big", "not_found", "bad_range", "bad_head", "bad_length",
         "chain_broken", "length_mismatch", "head_mismatch", "bad_result", "database"]
FROM_LEDGER = {"bad_agent"}      # written by a helper of the ledger; "database" is written here too, for append on a cursor of the caller


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["append", "canonical", "log_gate_result", "read", "record_digest", "replay", "report", "verify"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    for code in CODES:
        assert ("`%s`" % code) in DOC, code
    written_here = set(re.findall(r'_fail\("([a-z_]+)"', SRC))
    assert written_here == set(CODES) - FROM_LEDGER
    assert '"bad_" + name' in inspect.getsource(L._text) and '"database"' in inspect.getsource(L._run)


def test_the_record_kinds_and_the_columns_are_the_ones_in_the_code_and_the_schema():
    assert G.KINDS == ("case", "evidence", "message", "check", "refusal", "budget", "spawn", "vote", "verdict", "human", "note")
    for kind in G.KINDS:
        assert ("`%s`" % kind) in DOC, kind
    block = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS court_log"):]
    block = block[:block.index(");")]
    columns = re.findall(r"^\s+([a-z_]+) [A-Z]", block, flags=re.M)
    assert columns == ["id", "case_id", "seq", "prev_digest", "digest", "kind", "agent", "payload", "tokens", "created_at"]
    for column in columns + ["tenant_id"]:
        assert ("`%s`" % column) in DOC, column
    assert "-- AI court, stage C1b" in SCHEMA and "-- AI court, stage C1b" in DOC
    assert "The table `court_log` has the columns" in DOC


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (G.MAX_PAYLOAD, G.MAX_DEPTH, G.MAX_AGENT, G.MAX_READ, G.VERSION, L.MAX_BUDGET) == (20000, 8, 100, 1000, 1, 10_000_000)
    assert "at most 20000 characters and at most 8 levels deep" in DOC
    assert "At most 20000 characters in a payload, 8 levels of nesting, 100 characters in an agent name, 10000000 tokens in one record and 1000 records in one read." in DOC
    assert "at most 100 characters" in DOC and "at most 1000 at a time" in DOC


def test_the_page_says_what_the_chain_does_not_show():
    status = next(line for line in DOC.splitlines() if line.startswith("Status:"))
    assert "nothing calls it yet" not in DOC and "`proof.admit_verdict`" in status and "`grades.set_grade`" in status
    assert "is the only caller" not in DOC and "no court run calls" in status and "yet" in status
    assert "unless someone who controls the database recomputes every digest after the change" in DOC
    assert "only be shown to be missing against a head digest and a length that were written down somewhere else" in DOC
    assert "The log does not show that a record is true." in DOC


def section(name):
    """The text of the page under the heading `## name`, up to the next `## ` heading."""
    start = DOC.index("\n## %s\n" % name) + len("\n## %s\n" % name)
    end = DOC.find("\n## ", start)
    return DOC[start:] if end < 0 else DOC[start:end]


# ---------------------------------------------------------------- #1882 PR A, commit 1: which functions never raise (AC-10)

def test_ac10_the_page_says_which_functions_never_raise():
    assert "Every function returns a dictionary with `ok` and never raises." not in DOC
    assert "`append`, `read`, `verify`, `log_gate_result` and `report` return a dictionary with `ok` and never raise." in DOC
    assert "`replay` returns a dictionary of counts and never raises." in DOC
    assert "`canonical` and `record_digest` return text; `canonical` raises `ValueError` or `TypeError` for a value that JSON cannot hold." in DOC


def test_ac10_the_docstrings_say_which_functions_never_raise():
    assert "Every function returns a plain dict" not in G.__doc__
    assert "never raises" in G.replay.__doc__
    with pytest.raises(ValueError):                    # the documented behaviour of canonical
        G.canonical({"a": float("nan")})


def test_ac10_the_page_and_the_docstring_state_the_known_limit_of_never_raising():
    assert ("One known limit: a payload nested thousands of levels deep, which `append` cannot write but someone writing to the table directly "
            "could, may still make `read` and `report` raise on some Python versions.") in DOC
    assert "nested thousands of levels deep" in G.__doc__ and "may still make read and report raise on some Python versions" in G.__doc__


def test_ac10_the_page_says_a_gate_result_is_written_whole_or_not_at_all():
    part = section("log_gate_result")
    assert "The records of one result are written together or not at all." in part
    assert "A result whose `checks` or `violations` is not a list is refused with `bad_result`." in part


# ---------------------------------------------------------------- #1882 PR A, commit 2: what the report is built from (AC-19)

def test_ac19_the_page_says_what_the_report_is_built_from():
    part = section("report")
    for sentence in ("The log is read once, and the length and the head in the report are those of the records it shows.",
                     "The result and the votes are taken from the log.",
                     "Evidence, claims, the summary and the votes in the case file are table data: the chain does not cover them, and the report says so.",
                     "If the case file's result differs from the log's, the report says so in capitals and shows the log's.",
                     "A result that is only in the case file is shown with a note that the chain does not cover it.",
                     '"Consistent with itself" means that no record in the middle was changed, removed or moved. It does not mean that the last '
                     "records are all there or that the chain was not rewritten as a whole.",
                     "just before the log"):
        assert sentence in part, sentence
    for key in ("text", "length", "head", "chain_ok", "result", "result_source", "mismatch"):
        assert "`%s`" % key in part, key
    assert "`result_source` (`log`, `case_file` or `None`)" in part


def test_ac19_the_page_and_the_docstring_say_what_a_broken_chain_means_for_the_result():
    part = section("report")
    for sentence in ("When the chain is broken, `chain_ok` is `False` and `length` and `head` are `None`.",
                     "`result` still holds the word that was found, but it must not be relied on.",
                     "the report says that no usable verdict record is in the log"):
        assert sentence in part, sentence
    doc = " ".join(G.report.__doc__.split())
    assert 'When the chain is broken, "chain_ok" is False and "length" and "head" are None.' in doc
    assert '"result" must not be relied on' in doc


# ---------------------------------------------------------------- #1882 PR A, commit 3: the wording check and its limits (AC-22)

WITHHELD = "[withheld: this text uses wording the report does not print]"


def test_ac22_the_page_says_what_the_wording_check_does_and_does_not_do():
    assert "never says that a named person is guilty" not in DOC
    part = section("report")
    for sentence in ("`%s`" % WITHHELD,
                     "This is a keyword check for one English word family. It does not know who is named, and other words and other languages pass.",
                     "It does not make a report fit to publish: the wording rules and the human sign-off are #1841.",
                     "accents, and invisible format characters or combining marks inside the word do not hide it.",
                     "Look-alike letters from other alphabets are not caught",
                     "`withheld`"):
        assert sentence in part, sentence


def test_ac22_the_report_docstring_says_what_the_wording_check_does_and_does_not_do():
    doc = G.report.__doc__
    assert "never says that a named person is guilty" not in doc
    assert "keyword check" in doc and "#1841" in doc and WITHHELD in doc and "look-alike letters from other alphabets pass" in doc


# ---------------------------------------------------------------- #1882: the verdict gate writes its record through append

def test_gate_log_ac15_the_page_and_the_docstring_describe_append_on_a_cursor():
    part = section("append")
    signature = str(inspect.signature(G.append)).split(" ->")[0].replace("'", '"')
    assert "cur=None" in signature and "`append%s`" % signature in part
    doc = " ".join(G.append.__doc__.split())
    for text in ("opens no connection", "does not commit", "must roll back"):
        assert text in part and text in doc, text
    assert "`cur`" in part and "cur" in doc
    assert "the verdict and later sign-offs belong in the log" not in DOC


def test_gate_log_ac15_the_page_says_who_writes_the_verdict_record():
    part = section("report")
    for text in ("`proof.admit_verdict`", "written by the gate", "`ledger.record_verdict`", "writes no log record", "comes from the case file (`case_file`)"):
        assert text in part, text
    assert "must not append a second `verdict` record" in DOC


# ---------------------------------------------------------------- #1926: the grades and the matrix in the report

def _sentences(text):
    return re.split(r"(?<=[.!?])\s+", re.sub(r"\s+", " ", text.replace("`", "")).lower())


def _says(text, *parts):
    return any(all(p.lower() in s for p in parts) for s in _sentences(text))


def test_matrix_ac44_the_page_describes_the_two_sections_of_the_report():
    part = section("report")
    assert "GRADES" in part and "COMPETING HYPOTHESES" in part
    for parts in [("grades", "grades table", "not cover"),                      # "not covered by the chain" or "the chain does not cover"
                  ("matrix", "from the log"),
                  ("last matrix record",),
                  ("does not go back", "matrix record"),
                  ("matrix record", "cannot be read"),
                  ("graded", "after", "matrix"),
                  ("not in the matrix",),
                  ("not in the case file",),
                  ("matrix", "after the verdict record"),
                  ("grades", "could not be read"),
                  ("match", "log record", "grade"),
                  ("hypothesis text", "wording check"),
                  ("closed", "cannot tell")]:
        assert _says(part, *parts), parts
    for key in ("matrix_seq", "matrix_records", "grades_read"):
        assert "`%s`" % key in part, key


def test_matrix_ac44_the_record_conventions_name_the_matrix_payload():
    paragraph = next(line for line in section("The record").splitlines() if line.startswith("Payload conventions"))
    for key in ("hypotheses", "list", "evidence", "marks"):
        assert "`%s`" % key in paragraph, key
    assert "matrix" in paragraph and "`note`" in paragraph


def test_matrix_ac44_the_report_docstring_names_the_sections_and_the_keys():
    doc = " ".join(G.report.__doc__.split())
    for text in ("grades", "matrix", '"matrix_seq"', '"matrix_records"', '"grades_read"'):
        assert text in doc, text


def test_matrix_ac45_the_status_line_names_both_writers():
    status = next(line for line in DOC.splitlines() if line.startswith("Status:"))
    assert "`proof.admit_verdict`" in status and "`grades.set_grade`" in status and "only caller" not in status


def test_matrix_the_numbers_of_the_notes_are_the_numbers_in_the_code():
    assert G.MAX_NAMED == 50 and "A note or a claim line names at most %d items and then gives the total." % G.MAX_NAMED in section("report")
    assert H.MAX_SEQS == 50 and "(the last %d numbers)" % H.MAX_SEQS in section("report")


def test_matrix_the_page_says_what_a_matching_grade_means():
    part = section("report")
    for text in ("the same item with the same two values and the same giver", "With a broken chain no grade is compared with its log record", "`DOES NOT MATCH LOG RECORD`"):
        assert text in part, text


def test_matrix_the_page_says_what_a_line_about_the_log_means_and_both_causes():
    part = section("report")
    for text in ("`LOG RECORD n HOLDS A LATER GRADE`", "`not graded in the table, BUT LOG RECORD n HOLDS A GRADE`", "`WITHOUT A USABLE LOG RECORD NUMBER`",
                 "the table was changed, or the grade was given between the two reads", "The report cannot tell which", "run the report again",
                 "exactly the form that `grades.set_grade` writes"):
        assert text in part, text


def test_matrix_the_page_says_how_the_notes_and_the_texts_are_limited():
    part = section("report")
    for text in ("A note or a claim line names at most %d items" % G.MAX_NAMED, "`%s`" % G.UNSEEN, "by the record numbers, which the log does not vouch for",
                 "one of the four results", "A grade that does not match its log record is not named in this note", "the grade in the table cannot be read"):
        assert text in part, text


def test_matrix_the_messages_in_the_page_are_the_messages_in_the_code():
    for text in ("HOLDS A LATER GRADE", "not graded", " in the table, BUT LOG RECORD", "WITHOUT A USABLE LOG RECORD NUMBER", "the grade in the table cannot be read",
                 "by the record numbers, which the log does not vouch for", "DOES NOT MATCH LOG RECORD"):
        assert text in SRC, text


def test_matrix_the_page_states_the_limits_of_the_grades_and_of_the_comparison():
    part = section("report")
    for text in ("The fingerprint in a grade record is not compared with the fingerprint of the item.",
                 "Anyone who can add a log record can add a record of the form of a grade, and the report cannot tell it from one that `grades.set_grade` wrote.",
                 "The claim lines and the matrix use the grades of the table, also when the log holds a later grade, and the section says so when an item is marked.",
                 "The note about grades given after the matrix names only grades of the table that match their log record, so a later grade that is only in the log is not named there."):
        assert text in part, text
    assert _says(part, "grades of items the case file does not hold", "last grade record of each") and _says(part, "deleted from the case", "added between the reads")
    assert "The log holds grades of items the case file does not hold" in SRC and "use the grades of the table, also for the items marked above" in SRC
