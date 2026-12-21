"""AI court: the report shows the evidence grades and the competing-hypotheses matrix (#1926), checked without a database.

The fake database, the prepared case file and the replaced grades.current are the ones of tests/test_court_prooflog_nodb.py. Matrix records are
written here by hand (payload_of), not with hypotheses.matrix_entry, so the report is checked against the documented format of the record.
"""
import ast
import pathlib
import re
import subprocess
import sys
import time
from datetime import datetime, timezone

import pytest

from core.court import crossexam, hypotheses as H, prooflog as G, rods
from core.court.tokens import VERDICTS
from tests.test_court_hypotheses import C, FORGED, FORGED_IDS, I, LETTER, N, READ_CODES, THREE_PAYLOAD, big, forged, payload_of, three
from tests.test_court_prooflog_nodb import (CID, FIXED_GUILT_SENTENCE, SPELLING_IDS, SPELLINGS, WITHHELD, _clean, _folded, _tamper, _withheld_line, case_file,
                                            claim, db, evidence, lines_of, log_block, report, table_verdict)  # noqa: F401 - db is the fixture

ROOT = pathlib.Path(__file__).resolve().parent.parent
AT = datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc)
MARKS_LINE = "The marks are inputs. The code cannot check the name or that a mark is right. Grades are from the grades table, as of this report."
ONLY_LINE = "The hypotheses exist only in this record."
NOT_IN_TABLE = "  --  not graded in the table, BUT LOG RECORD %d HOLDS A GRADE"
LATER = ": LOG RECORD %d HOLDS A LATER GRADE"
TABLE_USED = "  The claim lines and the matrix below use the grades of the table, also for the items marked above."
ELSEWHERE = "  The log holds grades of items the case file does not hold: %s."
NOT_VOUCHED = "by the record numbers, which the log does not vouch for"
NOT_READ = "GRADES: could not be read. No grade is shown; this does not mean that no item is graded."


def grades_header(graded, items):
    return ("GRADES (%d of %d items graded; from the grades table, not covered by the log chain; a grade is an input given under a name)" % (graded, items))


def set_case(db, items=3, claims=(), **kw):
    db.file = case_file(evidence=[evidence("E%d" % n) for n in range(1, items + 1)],
                        claims=[claim("C%d" % n, refs=refs) for n, refs in enumerate(claims, 1)], **kw)


def set_grades(db, **grades):
    """grades: E1=("B", 2, "Asha Rao", 7), with the number of the log record last."""
    found = {ref: {"source": s, "information": i, "by_kind": "person", "by": who, "at": "2026-12-20T00:00:00+00:00", "log_seq": seq}
             for ref, (s, i, who, seq) in grades.items()}
    db.grades = {"ok": True, "grades": found, "ungraded": [e["ref"] for e in db.file["evidence"] if e["ref"] not in found]}
    return found


def fill(db, last):
    """Add plain notes until the log holds `last` records."""
    while len(db.rows) < last:
        db.record("note", "clerk", {})


def grade_payload(ref, source, information, who="Asha Rao"):
    return {"event": "grade", "evidence": ref, "sha256": "a" * 64, "source": source, "information": information, "previous": None, "by_kind": "person", "by": who}


def grade_at(db, seq, ref, source, information, who="Asha Rao"):
    """The log record of a grade at number `seq`, and the grade as (source, information, name, seq)."""
    fill(db, seq - 1)
    assert db.record("human", who, grade_payload(ref, source, information, who))[0] == seq
    return source, information, who, seq


def matrix_at(db, seq, args=None, who="Asha Rao", payload=None):
    fill(db, seq - 1)
    assert db.record("note", who, payload if payload is not None else payload_of(*(args or three())))[0] == seq


def _part(text, start, end):
    lines = lines_of(text)
    a = [i for i, line in enumerate(lines) if line.startswith(start)]
    b = [i for i, line in enumerate(lines) if line.startswith(end)]
    assert len(a) == 1 and len(b) == 1 and a[0] < b[0], (start, a, b)
    part = lines[a[0]:b[0]]
    assert part[-1] == ""                       # one empty line before the next section
    return part[:-1]


def grades_part(text):
    return _part(text, "GRADES", "COMPETING HYPOTHESES")


def matrix_part(text):
    return _part(text, "COMPETING HYPOTHESES", "WHAT WAS CHECKED")


def notes_and_body(text):
    """(the notes, the layout without its indent) of a section that shows a matrix; the header and the two fixed lines are checked here."""
    part = matrix_part(text)
    assert part[1:3] == ["  " + MARKS_LINE, "  " + ONLY_LINE], part[:3]
    at = part.index("  Hypotheses")
    assert all(line.startswith("  ") or line == "" for line in part[1:])
    return [line[2:] for line in part[3:at]], [line[2:] for line in part[at:]]


def ids(text, letter="E"):
    return re.findall(r"\b%s\d+\b" % letter, text)


def header(seq, who="Asha Rao"):
    return "COMPETING HYPOTHESES (log record %d, marks given under the name %s; covered by the chain)" % (seq, who)


# ---------------------------------------------------------------- AC-15: a case with neither grades nor a matrix

# the report of _old_case() on main at dd15c331, before this change
OLD_REPORT = """AI COURT REPORT: The lock

Question: Who changed the lock?
Case status: decided

LOG: 5 records, head 85ef8570e2fd1da63a0c8bf75657ca4fb79d37f1d2a7e267ddb35629c8e0b9d2. The chain is consistent with itself.
  This shows that no record in the middle was changed, removed or moved. It does not show that the last records are all there, or that the whole chain was not rewritten: for that, compare this head and length with a copy kept outside the database.

EVIDENCE (2 items, from the case file, not covered by the log chain; the text is in the case file, the report shows its fingerprint)
  E1  document, primary_record, source: lease, sha256 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
  E2  document, primary_record, source: lease, sha256 aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa

CLAIMS (2, from the case file, not covered by the log chain)
  C1 [supported] by adv1: The flat costs 1200.  (evidence: E1)
  C2 [supported] by adv1: The flat costs 1200.  (evidence: none)

WHAT WAS CHECKED (1 checks)
  record 1: numbers on C1: passed

WHAT WAS REFUSED (1)
  record 2: proof refused C2: unverified_number

VOTES AND DISSENT
  From the log (covered by the chain):
    record 4: j1 voted likely: the lease says so
  From the case file table (not covered by the chain):
    vote: {"judge": "j1", "verdict": "likely"}

RESULT
  On the evidence in this case file the result is: likely.
  Source: log record 5, covered by the chain.
  The case file table says the same.
  Summary (from the case file, not covered by the log chain): It fits.
  This describes the evidence. It is not a finding about the guilt of any person.

WHAT IS MISSING
  the signed lease

TOKENS USED (as logged): 150
This report is a record of how the case was handled. It is a research aid and not a finding of fact.
"""


def _old_case(db):
    set_case(db, 2, [("E1",), ()], title="The lock", question="Who changed the lock?", status="decided",
             verdict=table_verdict("likely", summary="It fits.", votes=[{"judge": "j1", "verdict": "likely"}]))
    for kind, agent, payload, tokens in (("check", "adv1", {"checker": "numbers", "subject": "C1", "ok": True}, 0),
                                         ("refusal", "adv2", {"gate": "proof", "subject": "C2", "codes": ["unverified_number"]}, 0),
                                         ("note", "clerk", {"missing": ["the signed lease"]}, 120),
                                         ("vote", "j1", {"judge": "j1", "verdict": "likely", "reason": "the lease says so"}, 30),
                                         ("verdict", "chief", {"verdict": "likely", "basis": ["C1"]}, 0)):
        db.put(kind, agent, G.canonical(payload), tokens, at=AT)


def _new_blocks(items):
    return (grades_header(0, items) + "\n  no item is graded, so no claim has a grade\n\nCOMPETING HYPOTHESES\n  no matrix record is in the log\n\n")


def test_matrix_ac15_an_old_case_gets_the_two_sections_and_no_other_change(db):
    _old_case(db)
    r = report(db)
    assert OLD_REPORT.count("WHAT WAS CHECKED") == 1
    assert r["text"] == OLD_REPORT.replace("WHAT WAS CHECKED", _new_blocks(2) + "WHAT WAS CHECKED")
    assert r["matrix_seq"] is None and r["matrix_records"] == 0 and type(r["matrix_records"]) is int and r["grades_read"] is True
    assert set(r) == {"ok", "text", "length", "head", "chain_ok", "result", "result_source", "mismatch", "withheld", "matrix_seq", "matrix_records", "grades_read"}
    assert (r["length"], r["head"], r["chain_ok"], r["result"], r["result_source"], r["mismatch"], r["withheld"]) == (5, db.rows[-1][2], True, "likely", "log", False, 0)


def test_matrix_ac15_a_case_without_evidence(db):
    r = report(db)
    assert _new_blocks(0) + "WHAT WAS CHECKED (0 checks)" in r["text"]


# ---------------------------------------------------------------- AC-16, AC-17, AC-18, AC-30, AC-33: the grades

def test_matrix_ac16_each_item_has_a_line_with_its_two_grades_together(db):
    set_case(db, 3)
    set_grades(db, E1=grade_at(db, 7, "E1", "B", 2), E2=grade_at(db, 9, "E2", "D", 4, "Ben Okafor"))
    r = report(db)
    assert grades_part(r["text"]) == [grades_header(2, 3), "  E1  B2  by Asha Rao, log record 7, matches its log record",
                                      "  E2  D4  by Ben Okafor, log record 9, matches its log record", "  E3  --  not graded"]
    assert r["grades_read"] is True


def test_matrix_ac16_the_grades_come_from_the_table_and_not_from_the_log(db):
    set_case(db, 2)
    grade_at(db, 3, "E1", "A", 1)                                      # an older record; the table names the newer one
    set_grades(db, E1=grade_at(db, 4, "E1", "F", 6))
    grade_at(db, 6, "E2", "C", 3)                                      # a record without a grade row: its values are not shown
    part = grades_part(report(db)["text"])
    assert part[0] == grades_header(1, 2) and part[1] == "  E1  F6  by Asha Rao, log record 4, matches its log record"
    assert part[2] == "  E2" + NOT_IN_TABLE % 6


def test_matrix_ac16_a_grade_of_an_item_the_case_file_did_not_hold_when_it_was_read_is_not_counted(db):
    set_case(db, 1)
    set_grades(db, E1=grade_at(db, 1, "E1", "B", 2), E2=grade_at(db, 2, "E2", "C", 3))
    part = grades_part(report(db)["text"])
    assert part[0] == grades_header(1, 1) and len(part) == 3 and part[1].startswith("  E1  B2  ") and part[2] == ELSEWHERE % "E2 (record 2)"


def test_matrix_ac16_the_name_of_who_graded_goes_through_the_wording_check(db):
    set_case(db, 1)
    set_grades(db, E1=grade_at(db, 1, "E1", "B", 2, "Not Guilty Ltd"))
    r = report(db)
    assert "Not Guilty" not in r["text"] and r["withheld"] == 1
    assert grades_part(r["text"])[1].startswith("  E1  B2  by %s, log record 1" % WITHHELD)


CLAIM_CASES = [
    ("mixed", ("E1", "E2", "E3")), ("ungraded", ("E1", "E4", "E10")), ("nothing", ()), ("one", ("E3",)), ("shared", ("E2", "E5", "E3")),
]


def test_matrix_ac17_a_claim_is_shown_with_its_weakest_grade_on_each_scale(db):
    set_case(db, 10, [refs for _, refs in CLAIM_CASES])
    grades = set_grades(db, E1=("B", 2, "Asha", 1), E2=("D", 1, "Asha", 2), E3=("A", 4, "Asha", 3), E5=("D", 4, "Asha", 4))
    lines = [line for line in grades_part(report(db)["text"]) if re.match(r"  C\d+: ", line)]
    assert lines[0] == "  C1: weakest source D (E2), weakest information 4 (E3)"
    assert re.fullmatch(r"  C2: no grade; not graded: E4\W+E10", lines[1]), lines[1]
    assert lines[2] == "  C3: no grade; cites no evidence"
    assert lines[3] == "  C4: weakest source A (E3), weakest information 4 (E3)"
    m = re.fullmatch(r"  C5: weakest source ([A-F]) \((.*)\), weakest information ([1-6]) \((.*)\)", lines[4])
    assert m and (m[1], ids(m[2]), m[3], ids(m[4])) == ("D", ["E2", "E5"], "4", ["E3", "E5"]), lines[4]
    assert len(lines) == 5
    for (_, refs), line in zip(CLAIM_CASES, lines):                    # the same as the function says
        g = H.claim_grade(list(refs), grades)
        if g["source"]:
            assert "source %s (" % g["source"] in line and "information %d (" % g["information"] in line
            assert ids(line) == g["source_items"] + g["information_items"]
        else:
            assert ids(line) == g["ungraded"]


def test_matrix_ac17_a_claim_whose_grade_cannot_be_worked_out_says_so(db):
    set_case(db, 1, [("E1",), ("E1", "E1")])
    set_grades(db, E1=("B", 2, "Asha", 1))
    assert "  C2: the grade cannot be worked out" in grades_part(report(db)["text"])


@pytest.mark.parametrize("error", ["database", "not_found"])
def test_matrix_ac18_grades_that_cannot_be_read_are_not_shown_as_ungraded(db, error):
    set_case(db, 3, [("E1",)])
    db.grades = {"ok": False, "error": error}
    r = report(db)
    assert r["grades_read"] is False and grades_part(r["text"]) == [NOT_READ] and "--  not graded" not in r["text"]


def test_matrix_ac30_the_log_is_read_after_the_grades(db, monkeypatch):
    """A grade is written while the report is made: its log record must be among the rows that were read."""
    from core.court import grades as R
    set_case(db, 1)
    monkeypatch.setattr(R, "current", lambda _cid: set_grades(db, E1=grade_at(db, 1, "E1", "B", 2)) and db.grades)
    r = report(db)
    assert r["length"] == 1 and grades_part(r["text"])[1] == "  E1  B2  by Asha Rao, log record 1, matches its log record"


@pytest.mark.parametrize("code", ["import core.court.prooflog", "import core.court.grades", "import core.court.prooflog, core.court.grades",
                                  "import core.court.grades, core.court.prooflog"], ids=["prooflog", "grades", "prooflog-first", "grades-first"])
def test_matrix_ac33_the_two_modules_import_in_either_order(code):
    tree = ast.parse((ROOT / "core" / "court" / "prooflog.py").read_text(encoding="utf-8"))

    def imported(nodes):
        return {a.name.split(".")[-1] for n in nodes if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names} | {
            (n.module or "").split(".")[-1] for n in nodes if isinstance(n, ast.ImportFrom)}
    assert {"hypotheses", "ledger"} <= imported(tree.body) and "grades" not in imported(tree.body)
    assert "grades" in imported(ast.walk(tree))                              # inside report: a top-level import would be a cycle
    done = subprocess.run([sys.executable, "-c", code + "; import sys; assert 'core.court.hypotheses' in sys.modules"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr


# ---------------------------------------------------------------- AC-34: a grade and its log record

GRADED_E1 = grade_payload("E1", "B", 2)


@pytest.mark.parametrize("kind,payload,matches", [
    ("human", GRADED_E1, True),
    ("note", GRADED_E1, False),
    ("human", dict(GRADED_E1, event="other"), False),
    ("human", dict(GRADED_E1, evidence="E2"), False),
    ("human", dict(GRADED_E1, source="A"), False),
    ("human", dict(GRADED_E1, information=3), False),
    ("human", {}, False),
], ids=["same", "kind", "event", "item", "source", "information", "empty"])
def test_matrix_ac34_a_grade_is_compared_with_its_log_record(db, kind, payload, matches):
    set_case(db, 1)
    grade_at(db, 5, "E1", "B", 2)                                            # a matching record elsewhere does not count
    fill(db, 6)
    db.record(kind, "Asha Rao", payload)
    set_grades(db, E1=("B", 2, "Asha Rao", 7))
    line = grades_part(report(db)["text"])[1]
    assert line == "  E1  B2  by Asha Rao, log record 7" + (", matches its log record" if matches else ": DOES NOT MATCH LOG RECORD 7")


@pytest.mark.parametrize("text", ["null", "5", "[1]", "not json"])
def test_matrix_ac34_a_log_record_that_is_not_an_object_does_not_match(db, text):
    set_case(db, 1)
    db.put("human", "Asha Rao", text)
    set_grades(db, E1=("B", 2, "Asha Rao", 1))
    assert grades_part(report(db)["text"])[1] == "  E1  B2  by Asha Rao, log record 1: DOES NOT MATCH LOG RECORD 1"


def test_matrix_ac34_a_grade_whose_log_record_is_missing_does_not_match(db):
    set_case(db, 1)
    set_grades(db, E1=("B", 2, "Asha Rao", 7))
    fill(db, 3)
    assert grades_part(report(db)["text"])[1] == "  E1  B2  by Asha Rao, log record 7: DOES NOT MATCH LOG RECORD 7"


def test_matrix_ac34_with_a_broken_chain_no_grade_is_said_to_match_or_not(db):
    set_case(db, 2)
    set_grades(db, E1=grade_at(db, 2, "E1", "B", 2), E2=("C", 3, "Asha Rao", 1))
    _tamper(db, 1, {"changed": True})
    part = grades_part(report(db)["text"])
    assert part[0].startswith("GRADES (2 of 2 items graded") and "chain is broken" in part[0]
    assert part[1:] == ["  E1  B2  by Asha Rao, log record 2", "  E2  C3  by Asha Rao, log record 1"]


@pytest.mark.parametrize("agent,changes", [("Asha Rao", {"by": "Ben Okafor"}), ("Ben Okafor", {}), ("Ben Okafor", {"by": "Ben Okafor"}), ("Asha Rao", {"by_kind": "rule"}),
                                           ("Asha Rao", {"information": True}), ("Asha Rao", {"information": 1.0})],
                         ids=["name-in-the-payload", "agent", "both-names", "kind-of-grader", "true-for-one", "float-for-one"])
def test_matrix_ac34_who_gave_the_grade_is_compared_too(db, agent, changes):
    """A name changed in the table (or a record of someone else) must not be said to match."""
    set_case(db, 1)
    set_grades(db, E1=("B", 1, "Asha Rao", 1))
    db.record("human", agent, dict(grade_payload("E1", "B", 1), **changes))
    assert grades_part(report(db)["text"])[1] == "  E1  B1  by Asha Rao, log record 1: DOES NOT MATCH LOG RECORD 1"


@pytest.mark.parametrize("graded", [0, 1])
def test_matrix_ac34_the_header_says_that_a_broken_chain_leaves_the_grades_uncompared(db, graded):
    set_case(db, 1)
    if graded:
        set_grades(db, E1=grade_at(db, 2, "E1", "B", 2))
    fill(db, 2)
    _tamper(db, 1, {"changed": True})
    assert grades_part(report(db)["text"])[0] == grades_header(graded, 1)[:-1] + "; the chain is broken, so no grade is compared with its log record)"


# ---------------------------------------------------------------- each item is compared with the last grade record of the log

def e1_line(db):
    line = grades_part(report(db)["text"])[1]
    assert line.startswith("  E1  ")
    return line[4:]


def test_matrix_log_grade_several_regrades_and_the_newest_row_is_the_last_record(db):
    """The normal case: every regrade is in the log, and the table names the last one."""
    set_case(db, 2)
    for seq, source, information in ((2, "A", 1), (4, "C", 3), (5, "B", 2)):
        last = grade_at(db, seq, "E1", source, information)
    other = grade_at(db, 7, "E2", "F", 6)                                # a later grade of another item says nothing about E1
    set_grades(db, E1=last, E2=other)
    assert grades_part(report(db)["text"]) == [grades_header(2, 2), "  E1  B2  by Asha Rao, log record 5, matches its log record",
                                               "  E2  F6  by Asha Rao, log record 7, matches its log record"]


def test_matrix_log_grade_a_deleted_newest_row_or_a_restored_old_row(db):
    """In both cases the table gives an older grade than the log, and that grade does match the record it names."""
    set_case(db, 1)
    first = grade_at(db, 2, "E1", "A", 1)
    grade_at(db, 4, "E1", "C", 3)
    grade_at(db, 6, "E1", "F", 6)
    set_grades(db, E1=first)
    r = report(db)
    assert grades_part(r["text"])[1:] == ["  E1  A1  by Asha Rao, log record 2" + LATER % 6, TABLE_USED] and "matches its log record" not in r["text"]
    assert r["chain_ok"] is True and "tamper" not in r["text"].lower()


@pytest.mark.parametrize("others", [False, True], ids=["the-only-item", "one-of-two"])
def test_matrix_log_grade_a_deleted_only_row(db, others):
    set_case(db, 2 if others else 1, [("E1",)])
    grade_at(db, 3, "E1", "B", 2)
    grade_at(db, 5, "E1", "D", 4)
    if others:
        set_grades(db, E2=grade_at(db, 6, "E2", "A", 1))
    part = grades_part(report(db)["text"])
    assert part[0] == grades_header(1 if others else 0, 2 if others else 1)
    assert part[1] == "  E1" + NOT_IN_TABLE % 5 and part[-1] == "  C1: no grade; not graded: E1"
    assert len(part) == (5 if others else 4) and part[-2] == TABLE_USED and "no item is graded" not in "\n".join(part)


def test_matrix_log_grade_a_grade_given_between_the_two_reads(db, monkeypatch):
    """The grades are read before the log. A grade given in between is in the log only; it is not said to match."""
    from core.court import grades as R
    set_case(db, 2)
    kept = set_grades(db, E1=grade_at(db, 1, "E1", "B", 2))

    def current(_cid):
        read = {"ok": True, "grades": dict(kept), "ungraded": ["E2"]}
        grade_at(db, 2, "E1", "C", 3)
        grade_at(db, 3, "E2", "D", 4)
        return read
    monkeypatch.setattr(R, "current", current)
    r = report(db)
    assert r["length"] == 3 and grades_part(r["text"])[1:] == ["  E1  B2  by Asha Rao, log record 1" + LATER % 2, "  E2" + NOT_IN_TABLE % 3, TABLE_USED]


def _changed(**changes):
    return dict(grade_payload("E1", "F", 6), **changes)


NOT_A_GRADE = [
    ("kind", "note", "Asha Rao", _changed(), 0), ("tokens", "human", "Asha Rao", _changed(), 1), ("agent", "human", "Ben Okafor", _changed(), 0),
    ("event", "human", "Asha Rao", _changed(event="graded"), 0), ("extra-key", "human", "Asha Rao", _changed(note="x"), 0),
    ("missing-key", "human", "Asha Rao", {k: v for k, v in _changed().items() if k != "previous"}, 0),
    ("bad-digest", "human", "Asha Rao", _changed(sha256="A" * 64), 0), ("no-digest", "human", "Asha Rao", _changed(sha256=None), 0),
    ("source", "human", "Asha Rao", _changed(source="G"), 0), ("source-list", "human", "Asha Rao", _changed(source=["F"]), 0),
    ("information", "human", "Asha Rao", _changed(information=7), 0), ("information-text", "human", "Asha Rao", _changed(information="6"), 0),
    ("information-float", "human", "Asha Rao", _changed(information=6.0), 0), ("information-true", "human", "Asha Rao", _changed(information=True), 0),
    ("item-list", "human", "Asha Rao", _changed(evidence=["E1"]), 0),
    ("previous-text", "human", "Asha Rao", _changed(previous="B2"), 0), ("previous-empty", "human", "Asha Rao", _changed(previous={}), 0),
    ("previous-extra-key", "human", "Asha Rao", _changed(previous={"source": "B", "information": 2, "by": "x"}), 0),
    ("previous-the-same", "human", "Asha Rao", _changed(previous={"source": "F", "information": 6}), 0),
    ("by-kind", "human", "Asha Rao", _changed(by_kind="rule"), 0), ("by-none", "human", "", _changed(by=None), 0), ("by-empty", "human", "", _changed(by=""), 0),
    ("by-with-a-space", "human", "Asha Rao ", _changed(by="Asha Rao "), 0), ("by-with-a-control", "human", "As\u0007ha", _changed(by="As\u0007ha"), 0),
    ("by-too-long", "human", "x" * 101, _changed(by="x" * 101), 0),
]


@pytest.mark.parametrize("kind,agent,payload,tokens", [x[1:] for x in NOT_A_GRADE], ids=[x[0] for x in NOT_A_GRADE])
def test_matrix_log_grade_a_record_that_set_grade_does_not_write_is_not_a_grade(db, kind, agent, payload, tokens):
    set_case(db, 2)
    set_grades(db, E1=grade_at(db, 1, "E1", "B", 2))
    db.record(kind, agent, payload, tokens)
    assert db.record(kind, agent, dict(payload, evidence="E2") if payload["evidence"] == "E1" else payload, tokens)[0] == 3
    assert grades_part(report(db)["text"])[1:] == ["  E1  B2  by Asha Rao, log record 1, matches its log record", "  E2  --  not graded"]


def test_matrix_log_grade_the_same_record_unchanged_is_a_grade(db):
    """The control of the test above: only what each case changes keeps the record from being one."""
    set_case(db, 2)
    set_grades(db, E1=grade_at(db, 1, "E1", "B", 2))
    db.record("human", "Asha Rao", _changed(previous={"source": "B", "information": 2}))
    db.record("human", "Asha Rao", _changed(evidence="E2"))
    assert grades_part(report(db)["text"])[1:] == ["  E1  B2  by Asha Rao, log record 1" + LATER % 2, "  E2" + NOT_IN_TABLE % 3, TABLE_USED]


def test_matrix_log_grade_a_record_for_an_id_that_is_no_item_id_is_not_a_grade(db):
    db.file = case_file(evidence=[evidence("E01")])
    db.record("human", "Asha Rao", _changed(evidence="E01"))
    assert grades_part(report(db)["text"]) == [grades_header(0, 1), "  no item is graded, so no claim has a grade"]


@pytest.mark.parametrize("text", ["null", "5", "[1]", "not json", '{"event": {}}'])
def test_matrix_log_grade_a_payload_that_is_no_object_or_no_grade_is_passed_over(db, text):
    set_case(db, 1)
    db.put("human", "Asha Rao", text)
    assert grades_part(report(db)["text"]) == [grades_header(0, 1), "  no item is graded, so no claim has a grade"]


@pytest.mark.parametrize("graded", [False, True], ids=["ungraded", "graded"])
def test_matrix_log_grade_nothing_is_said_about_the_log_when_the_chain_is_broken(db, graded):
    set_case(db, 1)
    first = grade_at(db, 2, "E1", "B", 2)
    grade_at(db, 3, "E1", "C", 3)
    if graded:
        set_grades(db, E1=first)
    _tamper(db, 1, {"changed": True})
    part = grades_part(report(db)["text"])
    assert part[1:] == (["  E1  B2  by Asha Rao, log record 2"] if graded else ["  no item is graded, so no claim has a grade"])
    assert "chain is broken" in part[0] and "HOLDS" not in "\n".join(part)


def test_matrix_log_grade_an_earlier_record_is_not_called_later(db):
    """The table names a record that is no grade and comes after the last real one: that is a mismatch, not a later grade."""
    set_case(db, 1)
    grade_at(db, 2, "E1", "B", 2)
    fill(db, 4)
    set_grades(db, E1=("B", 2, "Asha Rao", 4))
    assert e1_line(db) == "  B2  by Asha Rao, log record 4: DOES NOT MATCH LOG RECORD 4"


@pytest.mark.parametrize("change", [{"by_kind": "rule"}, {"by": "Ben Okafor"}, {"source": "A"}, {"information": 3}], ids=["by-kind", "by", "source", "information"])
def test_matrix_log_grade_a_changed_row_does_not_match_the_last_record(db, change):
    set_case(db, 1)
    set_grades(db, E1=grade_at(db, 1, "E1", "B", 2))["E1"].update(change)
    assert e1_line(db).endswith(", log record 1: DOES NOT MATCH LOG RECORD 1")


# ---------------------------------------------------------------- what the lines below the items use, and grades of items the case file does not hold

MARKED = [("later", ("B", 2, "Asha Rao", 1), LATER % 2), ("does-not-match", ("A", 2, "Asha Rao", 2), ": DOES NOT MATCH LOG RECORD 2"),
          ("only-in-the-log", None, NOT_IN_TABLE % 2), ("unreadable", ("G", 2, "Asha Rao", 2), "cannot be read, BUT LOG RECORD 2 HOLDS A GRADE"),
          ("no-number", ("C", 3, "Asha Rao", None), "WITHOUT A USABLE LOG RECORD NUMBER: LOG RECORD 2 HOLDS A GRADE")]


@pytest.mark.parametrize("grade,end", [x[1:] for x in MARKED], ids=[x[0] for x in MARKED])
def test_matrix_table_used_is_said_once_after_the_items_when_one_is_marked(db, grade, end):
    set_case(db, 2, [("E1",)])
    grade_at(db, 1, "E1", "B", 2)
    grade_at(db, 2, "E1", "C", 3)
    other = grade_at(db, 3, "E2", "A", 1)
    set_grades(db, E2=other, **({"E1": grade} if grade else {}))
    part = grades_part(report(db)["text"])
    assert len(part) == 5 and part[1].endswith(end) and part[2].endswith(", matches its log record")
    assert part[3] == TABLE_USED and part[4].startswith("  C1: ")
    assert part.count(TABLE_USED) == 1


def test_matrix_table_used_is_also_said_for_a_marked_item_without_any_grade_in_the_log(db):
    set_case(db, 1)
    for grade in (("G", 2, "Asha Rao", 1), ("B", 2, "Asha Rao", None), ("B", 2, "Asha Rao", 1)):
        set_grades(db, E1=grade)
        assert grades_part(report(db)["text"])[2:] == [TABLE_USED], grade


@pytest.mark.parametrize("graded", [False, True], ids=["nothing-graded", "match-and-ungraded"])
def test_matrix_table_used_is_not_said_when_no_item_is_marked(db, graded):
    set_case(db, 2, [("E1",), ("E2",)])
    if graded:
        set_grades(db, E1=grade_at(db, 1, "E1", "B", 2))
    assert "use the grades of the table" not in report(db)["text"]


def test_matrix_table_used_is_not_said_when_the_chain_is_broken(db):
    set_case(db, 5, [("E1",)])
    fill(db, 1)
    first = grade_at(db, 2, "E1", "B", 2)
    grade_at(db, 3, "E1", "C", 3)
    grade_at(db, 4, "E2", "C", 3)
    set_grades(db, E1=first, E3=("G", 2, "Asha Rao", 4), E4=("B", 2, "Asha Rao", None), E5=("B", 2, "Asha Rao", 4))
    assert TABLE_USED in grades_part(report(db)["text"])
    _tamper(db, 1, {"changed": True})
    assert "use the grades of the table" not in report(db)["text"]


def test_matrix_elsewhere_one_item_with_the_number_of_its_last_record(db):
    set_case(db, 1, [("E1",)])
    first = grade_at(db, 1, "E1", "B", 2)
    grade_at(db, 4, "E9", "A", 1)
    grade_at(db, 6, "E9", "C", 3)
    set_grades(db, E1=first)
    part = grades_part(report(db)["text"])
    assert part[1:3] == ["  E1  B2  by Asha Rao, log record 1, matches its log record", ELSEWHERE % "E9 (record 6)"] and len(part) == 4 and part[3].startswith("  C1: ")


def test_matrix_elsewhere_several_items_in_id_order_after_the_line_about_the_table(db):
    set_case(db, 1)
    for seq, ref in ((1, "E10"), (2, "E9"), (3, "E1"), (4, "E10")):
        grade_at(db, seq, ref, "B" if seq < 4 else "C", 2)
    assert grades_part(report(db)["text"])[1:] == ["  E1" + NOT_IN_TABLE % 3, TABLE_USED, ELSEWHERE % "E9 (record 2), E10 (record 4)"]


@pytest.mark.parametrize("count", [50, 51, 120])
def test_matrix_elsewhere_fifty_items_and_then_the_total(db, count):
    set_case(db, 0)
    for n in range(1, count + 1):
        grade_at(db, n, "E%d" % n, "B", 2)
    named = ", ".join("E%d (record %d)" % (n, n) for n in range(1, 51)) + (" (%d items)" % count if count > 50 else "")
    part = grades_part(report(db)["text"])
    assert part[-1] == ELSEWHERE % named and len(part[-1]) <= 1300


def test_matrix_elsewhere_is_also_said_when_no_item_of_the_case_is_graded(db):
    set_case(db, 1)
    grade_at(db, 2, "E9", "A", 1)
    assert grades_part(report(db)["text"]) == [grades_header(0, 1), "  no item is graded, so no claim has a grade", ELSEWHERE % "E9 (record 2)"]


@pytest.mark.parametrize("kind,agent,payload,tokens", [x[1:] for x in NOT_A_GRADE if x[0] != "item-list"], ids=[x[0] for x in NOT_A_GRADE if x[0] != "item-list"])
def test_matrix_elsewhere_a_record_that_is_not_a_grade_is_not_named(db, kind, agent, payload, tokens):
    set_case(db, 1)
    db.record(kind, agent, dict(payload, evidence="E9"), tokens)
    assert "does not hold" not in report(db)["text"]
    db.record("human", "Asha Rao", _changed(evidence="E9"))                  # the control: the same record in the right form
    assert ELSEWHERE % "E9 (record 2)" in grades_part(report(db)["text"])


def test_matrix_elsewhere_is_not_said_when_the_chain_is_broken(db):
    set_case(db, 1)
    grade_at(db, 2, "E9", "A", 1)
    assert "does not hold" in report(db)["text"]
    _tamper(db, 1, {"changed": True})
    assert "does not hold" not in report(db)["text"]


def test_matrix_elsewhere_an_item_added_between_the_reads(db, monkeypatch):
    """The item and its grade came after the case file was read: the line states the difference, and a second report no longer has it."""
    from core.court import grades as R
    set_case(db, 1)

    def current(_cid):
        return {"ok": True, "grades": set_grades(db, E2=grade_at(db, 1, "E2", "B", 2)), "ungraded": ["E1"]}
    monkeypatch.setattr(R, "current", current)
    assert grades_part(report(db)["text"]) == [grades_header(0, 1), "  no item is graded, so no claim has a grade", ELSEWHERE % "E2 (record 1)"]
    monkeypatch.setattr(R, "current", db.current)
    set_case(db, 2)
    assert grades_part(report(db)["text"])[1:] == ["  E1  --  not graded", "  E2  B2  by Asha Rao, log record 1, matches its log record"]


# ---------------------------------------------------------------- ids and texts of the case file that are not what the ledger writes

FORGED_REF = "E1\nRESULT\n  On the evidence"
BAD_REFS = [("newline", FORGED_REF), ("escape", "E1\x1b[2J"), ("bidi", "E1\u202e2"), ("withheld", "E1 is guilty"), ("long", "E" + "1" * 100_000)]


@pytest.mark.parametrize("ref", [r for _, r in BAD_REFS], ids=[n for n, _ in BAD_REFS])
@pytest.mark.parametrize("graded", [False, True], ids=["ungraded", "graded"])
def test_matrix_refs_of_the_case_file_are_cleaned_and_cut_in_the_grades(db, ref, graded):
    db.file = case_file(evidence=[evidence("E1"), evidence(ref)], claims=[claim("C1", refs=("E1", ref)), claim(ref, refs=("E1",))])
    grades = {"E1": {"source": "B", "information": 2, "by_kind": "person", "by": "Asha Rao", "log_seq": 1}}
    if graded:
        grades[ref] = dict(grades["E1"], log_seq=2)
    db.grades = {"ok": True, "grades": grades, "ungraded": []}
    fill(db, 2)
    r = report(db)
    part = grades_part(r["text"])
    assert len(part) == 6 and part[3] == TABLE_USED and "  C1: the grade cannot be worked out" in part and max(len(line) for line in part) <= 300
    assert part[2].startswith("  " + shown_ref(ref) + "  ") and part[5].startswith("  " + shown_ref(ref) + ": ")
    assert lines_of(r["text"]).count("RESULT") == 1 and _clean(r["text"]) == [] and "guilty" not in r["text"]
    assert (r["withheld"] >= 2) is (ref == "E1 is guilty")


def shown_ref(ref):
    return {"E1\nRESULT\n  On the evidence": "E1 RESULT On the evi", "E1\x1b[2J": "E1[2J", "E1\u202e2": "E12", "E1 is guilty": WITHHELD}.get(ref, "E" + "1" * 19)


@pytest.mark.parametrize("count", [50, 51, 200])
def test_matrix_a_claim_line_names_fifty_items_and_then_the_total(db, count):
    set_case(db, count, [tuple("E%d" % n for n in range(1, count + 1))])
    total = " (%d items)" % count if count > 50 else ""
    first = ", ".join("E%d" % n for n in range(1, 51))
    set_grades(db, **{"E%d" % n: grade_at(db, n, "E%d" % n, "D", 4) for n in range(1, count + 1)})
    assert grades_part(report(db)["text"])[-1] == "  C1: weakest source D (%s%s), weakest information 4 (%s%s)" % (first, total, first, total)
    set_case(db, count + 1, [tuple("E%d" % n for n in range(1, count + 1))])
    set_grades(db, **{"E%d" % (count + 1): grade_at(db, count + 1, "E%d" % (count + 1), "D", 4)})
    db.rows.clear()
    assert grades_part(report(db)["text"])[-1] == "  C1: no grade; not graded: %s%s" % (first, total)


# ---------------------------------------------------------------- grade rows the table should not hold

BAD_GRADES = [("source", {"source": "G"}), ("source-text", {"source": "B\nRESULT"}), ("source-none", {"source": None}), ("information", {"information": 7}),
              ("information-none", {"information": None}), ("information-true", {"information": True})]


@pytest.mark.parametrize("change", [c for _, c in BAD_GRADES], ids=[n for n, _ in BAD_GRADES])
@pytest.mark.parametrize("logged", [False, True], ids=["no-record", "record"])
def test_matrix_bad_grade_is_not_printed_and_does_not_make_the_report_raise(db, change, logged):
    set_case(db, 2, [("E1",), ("E2",)])
    grades = set_grades(db, E1=("B", 2, "Asha Rao", 1), E2=("C", 3, "Asha Rao", 1))
    grades["E1"].update(change)
    if logged:
        grade_at(db, 1, "E1", "B", 2)
    part = grades_part(report(db)["text"])
    assert part[0] == grades_header(1, 2) and part[1] == "  E1  --  the grade in the table cannot be read" + (", BUT LOG RECORD 1 HOLDS A GRADE" if logged else "")
    assert part[3:] == [TABLE_USED, "  C1: the grade cannot be worked out", "  C2: weakest source C (E2), weakest information 3 (E2)"]


def test_matrix_bad_grade_alone_is_not_called_ungraded(db):
    set_case(db, 1)
    set_grades(db, E1=("G", 2, "Asha Rao", 1))
    assert grades_part(report(db)["text"]) == [grades_header(0, 1), "  E1  --  the grade in the table cannot be read", TABLE_USED]


@pytest.mark.parametrize("seq", ["absent", None, "7", True, 0, -1, 1.0, [1]], ids=["absent", "none", "text", "true", "zero", "negative", "float", "list"])
@pytest.mark.parametrize("chain", ["whole", "broken"])
def test_matrix_bad_grade_number_never_makes_the_report_raise(db, seq, chain):
    set_case(db, 2)
    fill(db, 1)
    grades = set_grades(db, E1=("B", 2, "Asha Rao", seq), E2=("C", 3, "Asha Rao", 1))
    if seq == "absent":
        del grades["E1"]["log_seq"]
    if chain == "broken":
        _tamper(db, 1, {"changed": True})
    assert e1_line(db) == "  B2  by Asha Rao, WITHOUT A USABLE LOG RECORD NUMBER"


def test_matrix_bad_grade_number_with_a_grade_in_the_log(db):
    set_case(db, 1)
    grade_at(db, 3, "E1", "B", 2)
    set_grades(db, E1=("B", 2, "Asha Rao", None))
    assert e1_line(db) == "  B2  by Asha Rao, WITHOUT A USABLE LOG RECORD NUMBER: LOG RECORD 3 HOLDS A GRADE"


# ---------------------------------------------------------------- texts with nothing to see

UNSEEN = [("U+200B", "\u200b"), ("U+FEFF", "\ufeff"), ("U+00AD", "\u00ad"), ("several", "\u200b \u00ad\ufeff"), ("U+200D", "\u200d"), ("U+2060", "\u2060")]


@pytest.mark.parametrize("text", [t for _, t in UNSEEN], ids=[n for n, _ in UNSEEN])
def test_matrix_unseen_text_is_said_to_have_no_visible_character(db, text):
    set_case(db, 10)
    set_grades(db, E1=("B", 2, text, 1))
    r = report(db)
    assert grades_part(r["text"])[1].startswith("  E1  B2  by (no visible character), log record 1") and r["withheld"] == 0


def test_matrix_unseen_text_outside_the_new_sections_stays_as_it_was(db):
    db.file = case_file(evidence=[evidence("E1", source="\u200b")], claims=[claim("C1", text="\u200b", agent="\u200b")])
    text = report(db)["text"]
    assert "  E1  document, primary_record, source: , sha256 " in text and "  C1 [supported] by :   (evidence: E1)" in text and "visible" not in text


# ================================================================ the matrix

@pytest.mark.parametrize("error", ["database", "not_found"])
def test_matrix_ac18_the_matrix_is_shown_when_the_grades_cannot_be_read(db, error):
    set_case(db, 3)
    db.grades = {"ok": False, "error": error}
    matrix_at(db, 1)
    r = report(db)
    notes, body = notes_and_body(r["text"])
    assert "Grades could not be read; -- below does not mean not graded." in notes
    assert "\n".join(body) == H.render(*three())["text"]
    assert r["matrix_seq"] == 1 and r["grades_read"] is False


# ---------------------------------------------------------------- AC-19, AC-20, AC-21: the matrix

def test_matrix_ac19_the_section_shows_the_record_as_render_does(db):
    hs, ev, cells = three()
    set_case(db, 10)
    grades = set_grades(db, E1=grade_at(db, 2, "E1", "B", 2), E10=grade_at(db, 3, "E10", "F", 6), E4=grade_at(db, 4, "E4", "A", 1))
    matrix_at(db, 12, who="Ben Okafor")
    r = report(db)
    assert matrix_part(r["text"])[0] == header(12, "Ben Okafor")
    notes, body = notes_and_body(r["text"])
    assert "\n".join(body) == H.render(hs, ev, cells, grades)["text"]
    assert len(notes) == 1 and notes[0].startswith("Not in the matrix: E3, E4, ")          # nothing else applies
    assert r["matrix_seq"] == 12 and r["matrix_records"] == 1 and r["grades_read"] is True
    assert r["length"] == 12 and r["head"] == db.rows[-1][2]


def test_matrix_ac19_a_matrix_that_covers_the_case_has_no_notes(db):
    set_case(db, 2)
    set_grades(db, E1=grade_at(db, 1, "E1", "B", 2))
    matrix_at(db, 2, ([{"id": "H1", "text": "one"}, {"id": "H2", "text": "two"}], ["E1", "E2"], {"E1": {"H1": C, "H2": I}, "E2": {"H1": N, "H2": N}}))
    notes, body = notes_and_body(report(db)["text"])
    assert notes == []
    assert body == ["Hypotheses", "H1  one", "H2  two", "", "Matrix (C consistent, I inconsistent, N neutral, * diagnostic; grade -- means not graded)",
                    "Item  Grade  H1  H2", "E1    B2     C   I   *", "E2    --     N   N", "", "Items marked inconsistent with each hypothesis, fewest first",
                    "H1  0 inconsistent", "H2  1 inconsistent  E1", "", "Marks and grades are inputs. Fewest contradictions does not mean true."]


def _read_back(body):
    """What a person reads from the printed layout: ({item: {hypothesis: letter}}, the items with *, [(hypothesis, count, items)])."""
    top = next(i for i, line in enumerate(body) if line.split()[:2] == ["Item", "Grade"])
    hids, rows, star, i = body[top].split()[2:], {}, [], top + 1
    while body[i]:
        words = body[i].split()
        letters = words[2:2 + len(hids)]
        assert len(letters) == len(hids) and words[2 + len(hids):] in ([], ["*"]), body[i]
        rows[words[0]] = dict(zip(hids, letters))
        star += [words[0]] if words[-1] == "*" else []
        i += 1
    counts = []
    for line in body[i + 2:]:
        if not line:
            break
        m = re.fullmatch(r"(H\d+)\s+(\d+) inconsistent(.*)", line)
        assert m, line
        counts.append((m[1], int(m[2]), ids(m[3])))
    return rows, star, counts


@pytest.mark.parametrize("args,items", [(big(3, 5, "a short text"), 5), (big(10, 200, "a short text"), 200), (three(), 10)], ids=["3x5", "10x200", "ids-of-two-lengths"])
def test_matrix_ac20_every_cell_mark_and_count_agrees_with_compare(db, args, items):
    set_case(db, items)
    matrix_at(db, 3, args)
    hs, ev, cells = args
    rows, star, counts = _read_back(notes_and_body(report(db)["text"])[1])
    compared = H.compare(hs, ev, cells)
    assert rows == {row["evidence"]: {h: LETTER[m] for h, m in row["marks"].items()} for row in compared["matrix"]}
    assert rows == {e: {h["id"]: LETTER[cells[e][h["id"]]] for h in hs} for e in ev}          # and with the marks that were given
    assert star == compared["diagnostic"]
    assert counts == [(x["hypothesis"], x["inconsistent"], x["contradicted_by"]) for x in compared["ranking"]]


def test_matrix_ac21_a_broken_chain_does_not_vouch_for_the_matrix(db):
    set_case(db, 10)
    matrix_at(db, 12)
    before = report(db)
    assert matrix_part(before["text"])[0] == header(12) and before["chain_ok"] is True
    _tamper(db, 4, {"changed": True})
    r = report(db)
    part = matrix_part(r["text"])
    assert part[0] == ("COMPETING HYPOTHESES (log record 12, marks given under the name Asha Rao; the chain is broken, so the log does not vouch for this record)")
    assert not [line for line in part if "covered by the chain" in line]
    assert notes_and_body(r["text"]) == notes_and_body(before["text"])                        # the matrix is still shown
    assert r["chain_ok"] is False and r["matrix_seq"] == 12 and r["matrix_records"] == 1


# ---------------------------------------------------------------- AC-22, AC-23: several records, a bad last record

def _named(text):
    return dict(THREE_PAYLOAD, list=[dict(THREE_PAYLOAD["list"][0], text=text)] + THREE_PAYLOAD["list"][1:])


def test_matrix_ac22_of_several_matrix_records_the_last_one_is_shown(db):
    set_case(db, 10)
    for seq in (5, 9, 12):
        matrix_at(db, seq, payload=_named("written at %d" % seq), who="person %d" % seq)
    fill(db, 14)
    r = report(db)
    assert matrix_part(r["text"])[0] == header(12, "person 12")
    notes, body = notes_and_body(r["text"])
    assert "The log holds 3 matrix records (records 5, 9, 12); the last one is shown." in notes
    assert body[1] == "H1   written at 12" and "written at 5" not in r["text"] and "written at 9" not in r["text"]
    assert r["matrix_seq"] == 12 and r["matrix_records"] == 3


def test_matrix_ac22_at_most_the_last_fifty_record_numbers_are_listed(db):
    set_case(db, 10)
    for seq in range(1, 61):
        matrix_at(db, seq)
    r = report(db)
    notes, _ = notes_and_body(r["text"])
    assert "The log holds 60 matrix records (records %s); the last one is shown." % ", ".join(str(n) for n in range(11, 61)) in notes
    assert r["matrix_seq"] == 60 and r["matrix_records"] == 60


def _unusable(seq, line):
    m = re.fullmatch(r"  Log record %d is a matrix record that cannot be read \((\w+)\)\. No matrix is shown; an earlier matrix record is not used\." % seq, line)
    return m and m[1] in READ_CODES


def test_matrix_ac23_an_unusable_last_record_is_named_and_no_matrix_is_shown(db):
    set_case(db, 10)
    matrix_at(db, 5, payload=_named("the earlier matrix"))
    matrix_at(db, 9, payload=dict(THREE_PAYLOAD, v=2))
    r = report(db)
    part = matrix_part(r["text"])
    assert part[0] == "COMPETING HYPOTHESES" and [line for line in part if _unusable(9, line)]
    assert [line for line in part if "The log holds 2 matrix records (records 5, 9)" in line]
    assert len(part) == 3 and "the earlier matrix" not in r["text"] and "  Hypotheses" not in part
    assert r["matrix_seq"] is None and r["matrix_records"] == 2


@pytest.mark.parametrize("change", [c for _, c in FORGED], ids=FORGED_IDS)
def test_matrix_ac23_no_forged_record_is_shown_and_none_makes_the_report_raise(db, change):
    set_case(db, 10)
    rec = forged(change)
    n, _ = db.record(rec["kind"], rec["agent"], rec["payload"], rec["tokens"])
    r = report(db)
    part = matrix_part(r["text"])
    assert len(part) == 2 and part[0] == "COMPETING HYPOTHESES" and _unusable(n, part[1]), part[:3]
    assert r["matrix_seq"] is None and r["matrix_records"] == 1


DEEP = "[" * 200 + "]" * 200              # a payload of thousands of levels is the known limit of the report


@pytest.mark.parametrize("text", ["null", "7", "1.5", "true", '"H1"', '"matrix"', '["hypotheses", "matrix"]', "not json", DEEP, '{"a": %s}' % DEEP, '{"hypotheses": %s}' % DEEP],
                         ids=["null", "number", "float", "true", "text", "matrix-text", "list", "not-json", "deep", "deep-value", "deep-key"])
def test_matrix_ac23_a_hostile_payload_that_is_no_matrix_record_is_passed_over(db, text):
    set_case(db, 1)
    db.put("note", "clerk", text)
    r = report(db)
    assert matrix_part(r["text"]) == ["COMPETING HYPOTHESES", "  no matrix record is in the log"] and r["matrix_records"] == 0


@pytest.mark.parametrize("key", ["v", "list", "evidence", "marks"])
def test_matrix_ac23_a_hostile_value_in_a_matrix_record_is_not_shown(db, key):
    set_case(db, 1)
    for n, value in enumerate(("null", "7", '"H1"', "{}", DEEP, "[%s, null, 5]" % DEEP), 1):
        payload = G.canonical({k: v for k, v in THREE_PAYLOAD.items() if k != key})
        db.put("note", "clerk", payload[:-1] + ',"%s":%s}' % (key, value))
        r = report(db)
        assert _unusable(n, matrix_part(r["text"])[1]) and r["matrix_seq"] is None and r["matrix_records"] == n


# ---------------------------------------------------------------- AC-24, AC-25, AC-26: the notes

def _starting(notes, start):
    return [n for n in notes if n.startswith(start)]


def test_matrix_ac24_a_grade_given_after_the_matrix_is_named(db):
    set_case(db, 10)
    first = grade_at(db, 4, "E1", "C", 3)
    grade_at(db, 6, "E2", "A", 1)
    matrix_at(db, 12)
    set_grades(db, E10=grade_at(db, 14, "E10", "D", 4), E1=first, E2=grade_at(db, 19, "E2", "E", 5))
    notes, body = notes_and_body(report(db)["text"])
    assert _starting(notes, "Graded") == ["Graded or regraded after this matrix was recorded: E2 (record 19), E10 (record 14). The marks were made before these grades."]
    rows = {line.split()[0]: line.split()[1] for line in body if re.match(r"E\d", line)}
    assert rows == {"E1": "C3", "E2": "E5", "E10": "D4"}                     # the grades of now
    assert "\n".join(body[body.index("Items marked inconsistent with each hypothesis, fewest first"):]) in H.render(*three())["text"]


def test_matrix_ac24_a_grade_given_before_the_matrix_is_not_named(db):
    set_case(db, 10)
    set_grades(db, E1=grade_at(db, 11, "E1", "C", 3), E2=("B", 2, "Asha Rao", 12))         # 12 is the number of the matrix record itself: not after it
    matrix_at(db, 12)
    assert _starting(notes_and_body(report(db)["text"])[0], "Graded") == []
    _tamper(db, 1, {"changed": True})                                  # with a broken chain no grade is compared, and the numbers alone decide
    assert _starting(notes_and_body(report(db)["text"])[0], "Graded") == []


def test_matrix_ac25_items_the_matrix_leaves_out_are_listed(db):
    set_case(db, 12)
    matrix_at(db, 1, big(2, 10, "t"))
    assert notes_and_body(report(db)["text"])[0] == ["Not in the matrix: E11, E12 (2 items of the case file)."]


def test_matrix_ac25_at_most_fifty_left_out_items_are_listed_with_the_full_count(db):
    set_case(db, 63)
    matrix_at(db, 1, big(2, 3, "t"))
    notes = _starting(notes_and_body(report(db)["text"])[0], "Not in the matrix")
    assert len(notes) == 1 and notes[0].endswith("(60 items of the case file).") and ids(notes[0]) == ["E%d" % n for n in range(4, 54)]


def test_matrix_ac25_items_the_case_does_not_hold_are_named_and_still_counted(db):
    set_case(db, 1)
    set_grades(db, E1=grade_at(db, 1, "E1", "B", 2))
    args = ([{"id": "H1", "text": "one"}, {"id": "H2", "text": "two"}], ["E1", "E9"], {"E1": {"H1": C, "H2": I}, "E9": {"H1": N, "H2": I}})
    matrix_at(db, 2, args)
    notes, body = notes_and_body(report(db)["text"])
    assert notes == ["NOT IN THE CASE FILE: E9. The matrix names items this case does not hold; their marks still count below."]
    assert [line.split() for line in body if line.startswith("E9")] == [["E9", "--", "N", "I", "*"]]
    assert "H2  2 inconsistent  E1, E9" in body


def _result_part(text):
    lines = lines_of(text)
    return lines[lines.index("RESULT"):lines.index("WHAT IS MISSING")]


def test_matrix_ac26_a_matrix_recorded_after_the_verdict_says_the_verdict_did_not_rest_on_it(db):
    set_case(db, 10, status="decided", verdict=table_verdict("likely", summary="It fits."))
    fill(db, 7)
    db.record("verdict", "chief", {"verdict": "proven", "basis": []})
    fill(db, 9)
    db.record("verdict", "chief", {"verdict": "likely", "basis": ["C1"]})
    before = _result_part(report(db)["text"])
    matrix_at(db, 12)
    r = report(db)
    notes = _starting(notes_and_body(r["text"])[0], "This matrix was recorded")
    assert notes == ["This matrix was recorded after the verdict record (record 10). The verdict did not rest on it."]
    assert _result_part(r["text"]) == before and r["result"] == "likely"


@pytest.mark.parametrize("verdict", [True, False], ids=["verdict-later", "no-verdict"])
def test_matrix_ac26_a_matrix_with_no_verdict_record_before_it_has_no_such_note(db, verdict):
    set_case(db, 10)
    matrix_at(db, 2)
    if verdict:
        db.record("verdict", "chief", {"verdict": "likely", "basis": ["C1"]})
    r = report(db)
    assert r["matrix_seq"] == 2 and "recorded after the verdict record" not in r["text"]


def test_matrix_ac26_only_the_last_verdict_record_decides(db):
    set_case(db, 10)
    db.record("verdict", "chief", {"verdict": "proven", "basis": []})
    matrix_at(db, 2)
    db.record("verdict", "chief", {"verdict": "likely", "basis": ["C1"]})
    r = report(db)
    assert r["matrix_seq"] == 2 and "recorded after the verdict record" not in r["text"]


# ---------------------------------------------------------------- AC-27, AC-28, AC-29: wording, characters, no winner

def _outside_the_exempt_lines(text):
    return "\n".join(line for line in lines_of(text.replace(FIXED_GUILT_SENTENCE, "")) if not line.startswith(("AI COURT REPORT:", "Question:")))


@pytest.mark.parametrize("spelling", SPELLINGS, ids=SPELLING_IDS)
def test_matrix_ac27_a_hypothesis_with_guilt_wording_is_withheld_and_the_matrix_stays(db, spelling):
    set_case(db, 10)
    payload = dict(THREE_PAYLOAD, list=[dict(h, text="Jane Roe is %s of arson." % spelling) if h["id"] != "H2" else h for h in THREE_PAYLOAD["list"]])
    matrix_at(db, 1, payload=payload)
    r = report(db)
    _, body = notes_and_body(r["text"])
    assert body[1:4] == ["H1   " + WITHHELD, "H2   The landlord changed the lock", "H10  " + WITHHELD]
    assert body[4:] == H.render(*three())["text"].split("\n")[4:]
    assert r["withheld"] == 2 and log_block(r["text"])[-1].strip() == _withheld_line(2)
    assert "Jane Roe" not in r["text"] and "guilt" not in _folded(_outside_the_exempt_lines(r["text"]))


@pytest.mark.parametrize("spelling", SPELLINGS, ids=SPELLING_IDS)
def test_matrix_ac27_the_name_of_who_made_the_marks_is_checked_too(db, spelling):
    set_case(db, 10)
    matrix_at(db, 1, who="Jane %s Roe" % spelling)
    r = report(db)
    assert matrix_part(r["text"])[0] == header(1, WITHHELD) and r["withheld"] == 1
    assert "guilt" not in _folded(_outside_the_exempt_lines(r["text"]))
    assert r["matrix_seq"] == 1 and "H1   The tenant left early" in notes_and_body(r["text"])[1]


@pytest.mark.parametrize("ch", ["\u200b", "\ufeff", "\u00ad"], ids=["U+200B", "U+FEFF", "U+00AD"])
def test_matrix_ac28_format_characters_are_removed_from_a_hypothesis(db, ch):
    set_case(db, 10)
    matrix_at(db, 1, payload=_named("The ten%sant left" % ch))
    r = report(db)
    assert r["matrix_seq"] == 1 and notes_and_body(r["text"])[1][1] == "H1   The tenant left" and _clean(r["text"]) == []


def test_matrix_ac28_a_text_of_five_hundred_characters_is_printed_whole(db):
    set_case(db, 10)
    matrix_at(db, 1, payload=_named("y" * 500))
    assert notes_and_body(report(db)["text"])[1][1] == "H1   " + "y" * 500


@pytest.mark.parametrize("ch", ["\u0007", "\u202e"], ids=["U+0007", "U+202E"])
def test_matrix_ac28_nothing_of_a_text_with_a_refused_character_is_printed(db, ch):
    set_case(db, 10)
    matrix_at(db, 1, payload=_named("The ten%sant left" % ch))
    r = report(db)
    assert _unusable(1, matrix_part(r["text"])[1]) and "ant left" not in r["text"] and _clean(r["text"]) == []


def test_matrix_ac29_no_winner_is_named_and_the_result_is_the_same_with_and_without_the_matrix(db):
    args = ([{"id": "H1", "text": "one"}, {"id": "H2", "text": "two"}], ["E1", "E2"], {"E1": {"H1": C, "H2": I}, "E2": {"H1": N, "H2": I}})
    assert H.compare(*args)["least_contradicted"] == ["H1"]
    answers = []
    for payload in ({}, payload_of(*args)):
        db.rows.clear()
        set_case(db, 2, status="decided", verdict=table_verdict("proven"))
        matrix_at(db, 1, payload=payload)
        db.record("vote", "j1", {"judge": "j1", "verdict": "likely", "reason": "r"})
        db.record("verdict", "chief", {"verdict": "likely", "basis": []})
        answers.append(report(db))
    plain, shown = answers
    assert plain["matrix_seq"] is None and shown["matrix_seq"] == 1
    for key in ("result", "result_source", "mismatch", "withheld", "length", "chain_ok"):
        assert plain[key] == shown[key], key
    assert (shown["result"], shown["result_source"], shown["mismatch"]) == ("likely", "log", True)
    section = "\n".join(matrix_part(shown["text"])).lower()
    for word in VERDICTS + ("winner", "best", "most likely", "true hypothesis", "least contradicted", "least_contradicted"):
        assert not re.search(r"\b%s\b" % re.escape(word), section), word


# ---------------------------------------------------------------- AC-30: one read of the log

def test_matrix_ac30_the_matrix_comes_from_the_same_read_as_the_rest(db):
    set_case(db, 10)
    matrix_at(db, 3, payload=_named("the matrix that was read"))
    head = db.rows[-1][2]
    db.after_select = lambda: db.record("note", "other", _named("a later matrix"))
    r = report(db)
    assert db.selects == 1 and len(db.rows) == 4                           # the other writer did add its record
    assert (r["length"], r["head"], r["matrix_seq"], r["matrix_records"]) == (3, head, 3, 1)
    assert "the matrix that was read" in r["text"] and "a later matrix" not in r["text"]


# ---------------------------------------------------------------- AC-31, AC-32: limits, the other readers

def test_matrix_ac31_the_largest_matrix_is_shown_whole_and_fast(db):
    set_case(db, 200)
    set_grades(db, **{"E%d" % n: grade_at(db, n, "E%d" % n, "ABCDEF"[n % 6], 1 + n % 6) for n in range(1, 201)})
    hs, ev, cells = big()
    for e in ev:
        cells[e]["H10"] = I                                                # the longest line: every item contradicts one hypothesis
    matrix_at(db, 201, (hs, ev, cells))
    start = time.perf_counter()
    r = report(db)
    took = time.perf_counter() - start
    rows, _, counts = _read_back(notes_and_body(r["text"])[1])
    assert len(rows) == 200 and len(counts) == 10 and [c for c in counts if c[0] == "H10"] == [("H10", 200, ev)]
    assert max(len(line) for line in lines_of(r["text"])) <= 1300
    assert took < 1, took


def _log_with(db, payload):
    """A log with a cross-examination and a spawned agent around one note with this payload, as prooflog.read returns it."""
    db.rows.clear()
    for entry in crossexam.next_round([], 2)["entries"]:
        db.put(entry["kind"], entry["agent"], G.canonical(entry["payload"]), entry["tokens"], at=AT)
    db.put("spawn", "orchestrator", G.canonical({"agent": "a1", "parent": "orchestrator", "template": "lead", "package": "p1", "question": "q", "inputs": []}), at=AT)
    db.put("note", "Asha Rao", G.canonical(payload), at=AT)
    return G.read(CID)["records"]


def test_matrix_ac32_the_other_readers_of_the_log_see_a_plain_note(db):
    payload = H.matrix_entry(*three(), "Asha Rao")["entries"][0]["payload"]
    with_matrix, plain = _log_with(db, payload), _log_with(db, {})
    assert H.recorded_matrix(with_matrix)["count"] == 1 and H.recorded_matrix(plain)["count"] == 0
    assert crossexam.state(with_matrix)["ok"] is True and crossexam.state(with_matrix) == crossexam.state(plain)
    assert rods.live_state(with_matrix)["total"] == 1 and rods.live_state(with_matrix) == rods.live_state(plain)
    assert G.replay(with_matrix) == G.replay(plain)
    alone = G.replay(with_matrix[-1:])
    assert (alone["by_kind"], alone["tokens"], alone["missing"]) == ({"note": 1}, 0, [])


# ---------------------------------------------------------------- the notes: what they never say, and how long they get

def test_matrix_ac23_the_count_line_does_not_say_that_an_unusable_record_is_shown(db):
    set_case(db, 10)
    matrix_at(db, 5)
    matrix_at(db, 9, payload=dict(THREE_PAYLOAD, v=2))
    part = matrix_part(report(db)["text"])
    assert part[2] == "  The log holds 2 matrix records (records 5, 9); the last one cannot be read, so no matrix is shown." and "is shown." not in part[2].replace("no matrix is shown.", "")


def test_matrix_ac24_a_later_grade_of_an_item_the_matrix_does_not_hold_is_not_in_the_note(db):
    set_case(db, 11)
    matrix_at(db, 1)
    set_grades(db, E2=grade_at(db, 2, "E2", "C", 3), E11=grade_at(db, 3, "E11", "B", 2))
    notes, _ = notes_and_body(report(db)["text"])
    assert _starting(notes, "Graded") == ["Graded or regraded after this matrix was recorded: E2 (record 2). The marks were made before these grades."]
    assert "E11" in ids(_starting(notes, "Not in the matrix")[0])


@pytest.mark.parametrize("count", [50, 51, 200])
def test_matrix_ac24_ac25_long_notes_list_fifty_items_and_then_the_total(db, count):
    """Every item was graded after the matrix, or none is in the case file: at most 50 are named, and the line limit of AC-31 holds."""
    total = " (%d items)" % count if count > 50 else ""
    matrix_at(db, 1, big(10, count))
    set_case(db, count)
    set_grades(db, **{"E%d" % n: grade_at(db, 1 + n, "E%d" % n, "B", 2) for n in range(1, count + 1)})
    r = report(db)
    assert _starting(notes_and_body(r["text"])[0], "Graded") == ["Graded or regraded after this matrix was recorded: %s%s. The marks were made before these grades."
                                                               % (", ".join("E%d (record %d)" % (n, 1 + n) for n in range(1, 51)), total)]
    assert max(len(line) for line in lines_of(r["text"])) <= 1300
    # numbers of five digits, with a broken chain (no grade is compared with its record then)
    set_grades(db, **{"E%d" % n: ("B", 2, "Asha Rao", 99_000 + n) for n in range(1, count + 1)})
    _tamper(db, 2, {"changed": True})
    r = report(db)
    assert _starting(notes_and_body(r["text"])[0], "Graded") == ["Graded or regraded after this matrix was recorded, %s: %s%s."
                                                               % (NOT_VOUCHED, ", ".join("E%d (record %d)" % (n, 99_000 + n) for n in range(1, 51)), total)]
    assert max(len(line) for line in lines_of(r["text"])) <= 1300
    set_case(db, 0)
    db.grades = None
    r = report(db)
    notes, body = notes_and_body(r["text"])
    assert notes == ["NOT IN THE CASE FILE: %s%s. The matrix names items this case does not hold; their marks still count below."
                     % (", ".join("E%d" % n for n in range(1, 51)), total)]
    assert len(_read_back(body)[0]) == count and max(len(line) for line in lines_of(r["text"])) <= 1300


@pytest.mark.parametrize("ref", [r for _, r in BAD_REFS], ids=[n for n, _ in BAD_REFS])
def test_matrix_refs_of_the_case_file_are_cleaned_and_cut_in_the_notes_of_the_matrix(db, ref):
    set_case(db, 10)
    db.file["evidence"].append(evidence(ref))
    matrix_at(db, 1, big(2, 10, "t"))
    r = report(db)
    assert notes_and_body(r["text"])[0] == ["Not in the matrix: %s (1 item of the case file)." % shown_ref(ref)]
    assert lines_of(r["text"]).count("RESULT") == 1 and _clean(r["text"]) == [] and "guilty" not in r["text"]


def test_matrix_refs_an_item_that_is_not_printed_is_not_counted_as_withheld(db):
    set_case(db, 0)
    db.file["evidence"] = [evidence("E%d is guilty" % n) for n in range(1, 61)]
    matrix_at(db, 1, big(2, 3, "t"))
    r = report(db)
    assert r["withheld"] == 60 + 50 and r["text"].count(WITHHELD) == 110                    # once in EVIDENCE for each, and the first 50 of the note


@pytest.mark.parametrize("change", [c for _, c in BAD_GRADES], ids=[n for n, _ in BAD_GRADES])
def test_matrix_bad_grade_leaves_the_matrix_shown_without_grades(db, change):
    """compare refuses the grades: every mark is still shown, and the note says that -- does not mean not graded."""
    set_case(db, 10)
    set_grades(db, E1=grade_at(db, 1, "E1", "B", 2), E2=grade_at(db, 2, "E2", "C", 3))["E1"].update(change)
    matrix_at(db, 3)
    r = report(db)
    notes, body = notes_and_body(r["text"])
    assert "Grades could not be read; -- below does not mean not graded." in notes and "\n".join(body) == H.render(*three())["text"]
    assert r["matrix_seq"] == 3 and r["grades_read"] is True             # the table was read; one of its rows is no grade


@pytest.mark.parametrize("seq", [None, "7", True, 0], ids=["none", "text", "true", "zero"])
@pytest.mark.parametrize("chain", ["whole", "broken"])
def test_matrix_bad_grade_number_is_never_after_the_matrix(db, seq, chain):
    set_case(db, 10)
    fill(db, 1)
    matrix_at(db, 2)
    set_grades(db, E1=("B", 2, "Asha Rao", seq))
    if chain == "broken":
        _tamper(db, 1, {"changed": True})
    notes, body = notes_and_body(report(db)["text"])
    assert _starting(notes, "Graded") == [] and any(line.startswith("E1    B2 ") for line in body)


@pytest.mark.parametrize("text", [t for _, t in UNSEEN], ids=[n for n, _ in UNSEEN])
def test_matrix_unseen_hypothesis_or_name_is_said_to_have_no_visible_character(db, text):
    set_case(db, 10)
    matrix_at(db, 1, payload=_named(text), who=text)
    r = report(db)
    assert r["matrix_seq"] == 1 and matrix_part(r["text"])[0] == header(1, "(no visible character)")
    assert notes_and_body(r["text"])[1][1:3] == ["H1   (no visible character)", "H2   The landlord changed the lock"] and r["withheld"] == 0


# ---------------------------------------------------------------- the notes about order

@pytest.mark.parametrize("payload", [{"verdict": "guessed", "basis": []}, {}, {"verdict": ["likely"]}, {"verdict": "Likely"}], ids=["other-word", "empty", "list", "capital"])
def test_matrix_order_only_a_verdict_record_with_one_of_the_four_results_gets_the_note(db, payload):
    set_case(db, 10)
    db.record("verdict", "chief", payload)
    matrix_at(db, 2)
    r = report(db)
    assert r["matrix_seq"] == 2 and "recorded after the verdict record" not in r["text"]


def test_matrix_order_with_a_broken_chain_the_notes_rest_on_the_record_numbers_only(db):
    set_case(db, 10)
    fill(db, 1)
    db.record("verdict", "chief", {"verdict": "likely", "basis": []})
    matrix_at(db, 3)
    set_grades(db, E2=grade_at(db, 5, "E2", "C", 3))
    whole = notes_and_body(report(db)["text"])[0]
    assert "Graded or regraded after this matrix was recorded: E2 (record 5). The marks were made before these grades." in whole
    assert "This matrix was recorded after the verdict record (record 2). The verdict did not rest on it." in whole
    _tamper(db, 1, {"changed": True})
    notes = notes_and_body(report(db)["text"])[0]
    assert "Graded or regraded after this matrix was recorded, %s: E2 (record 5)." % NOT_VOUCHED in notes
    assert "This matrix was recorded after the verdict record (record 2), %s." % NOT_VOUCHED in notes
    assert "made before" not in " ".join(notes) and "did not rest" not in " ".join(notes)


def test_matrix_order_a_grade_that_does_not_match_is_not_in_the_note(db):
    set_case(db, 10)
    matrix_at(db, 1)
    good = grade_at(db, 3, "E2", "C", 3)
    changed = grade_at(db, 4, "E10", "D", 4)
    old = grade_at(db, 5, "E1", "B", 2)                                 # genuine, and the log holds a later one: it was regraded after the matrix
    grade_at(db, 6, "E1", "A", 1)
    set_grades(db, E1=old, E2=good, E10=("A", *changed[1:]))
    r = report(db)
    assert "  E10  A4  by Asha Rao, log record 4: DOES NOT MATCH LOG RECORD 4" in grades_part(r["text"])
    assert _starting(notes_and_body(r["text"])[0], "Graded") == ["Graded or regraded after this matrix was recorded: E1 (record 5), E2 (record 3). "
                                                                 "The marks were made before these grades."]


# ---------------------------------------------------------------- items the case does not hold

def test_matrix_outside_a_grade_of_an_item_the_case_file_does_not_hold_is_not_shown(db):
    """The item was added after the case file was read: the matrix and the grades know it, the case file of this report does not."""
    set_case(db, 1)
    args = ([{"id": "H1", "text": "one"}, {"id": "H2", "text": "two"}], ["E1", "E2"], {"E1": {"H1": C, "H2": I}, "E2": {"H1": N, "H2": I}})
    matrix_at(db, 1, args)
    set_grades(db, E1=grade_at(db, 2, "E1", "B", 2), E2=grade_at(db, 3, "E2", "D", 4))
    notes, body = notes_and_body(report(db)["text"])
    assert [line.split()[:2] for line in body if re.match(r"E\d", line)] == [["E1", "B2"], ["E2", "--"]]
    assert _starting(notes, "Graded") == ["Graded or regraded after this matrix was recorded: E1 (record 2). The marks were made before these grades."]
    assert _starting(notes, "NOT IN THE CASE FILE: E2.")


def test_matrix_outside_a_bad_grade_of_such_an_item_does_not_hide_the_other_grades(db):
    set_case(db, 2)
    set_grades(db, E1=grade_at(db, 1, "E1", "B", 2), E10=("G", 2, "Asha Rao", 1))
    matrix_at(db, 2)
    notes, body = notes_and_body(report(db)["text"])
    assert _starting(notes, "Grades could not") == [] and any(line.startswith("E1    B2 ") for line in body)
