"""AI court: the report shows the grades of a case (#1926), on the real database."""
import uuid

import pytest

from core import document_store
from core.court import grades as R
from core.court import ledger as L
from core.court import prooflog as G
from tests.test_court_report_matrix_nodb import ELSEWHERE, LATER, NOT_IN_TABLE, NOT_READ, TABLE_USED, grades_part

T = "pytest-courtmatrix-"


def _sql(sql, args=(), fetch=False):
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        rows = cur.fetchall() if fetch else None
        conn.commit()
        return rows
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def clean():
    _sql("DELETE FROM court_cases WHERE title LIKE %s", (T + "%",))
    yield
    _sql("DELETE FROM court_cases WHERE title LIKE %s", (T + "%",))


def new_case(items=3):
    r = L.create_case(T + str(uuid.uuid4())[:8], "Who changed the lock?")
    assert r["ok"], r
    cid = r["case"]["id"]
    for i in range(1, items + 1):
        assert L.add_evidence(cid, "Statement number %d about the lock." % i)["ref"] == "E%d" % i
    return cid


def grade(cid, ref, source, information, who="Asha Rao"):
    r = R.set_grade(cid, ref, source, information, who)
    assert r["ok"] is True, r
    return r["log"]["seq"]


def report(cid):
    r = G.report(cid)
    assert r["ok"] is True, r
    return r


def test_matrix_ac34_a_grade_row_changed_in_the_database_does_not_match_its_log_record():
    cid = new_case(2)
    assert (grade(cid, "E1", "B", 2), grade(cid, "E2", "C", 3)) == (1, 2)
    _sql("UPDATE court_evidence_grades SET graded_by = 'Someone Else' WHERE case_id = %s AND log_seq = 1", (cid,))
    r = report(cid)
    assert grades_part(r["text"])[1:] == ["  E1  B2  by Someone Else, log record 1: DOES NOT MATCH LOG RECORD 1", "  E2  C3  by Asha Rao, log record 2, matches its log record",
                                          TABLE_USED]
    assert r["chain_ok"] is True                                       # the chain does not cover the table


# ---------------------------------------------------------------- the grade rows against the last grade record of the log

def _grade_part(cid):
    r = report(cid)
    assert r["chain_ok"] is True                                       # the chain does not cover the table
    return grades_part(r["text"])[1:]


def test_matrix_log_grade_rows_that_set_grade_wrote_match_after_several_regrades():
    """Also the proof that the report knows the exact form of the record that set_grade writes."""
    cid = new_case(2)
    seqs = [grade(cid, "E1", *g) for g in (("A", 1), ("C", 3, "Ben Okafor"), ("A", 1), ("F", 6, " Jos\u00e9 \u5c71\u7530 "))]
    assert seqs == [1, 2, 3, 4] and grade(cid, "E2", "B", 2) == 5
    assert _grade_part(cid) == ["  E1  F6  by Jos\u00e9 \u5c71\u7530, log record 4, matches its log record", "  E2  B2  by Asha Rao, log record 5, matches its log record"]


def test_matrix_log_grade_a_deleted_newest_row_shows():
    cid = new_case(1)
    grade(cid, "E1", "F", 6)
    grade(cid, "E1", "B", 2)
    _sql("DELETE FROM court_evidence_grades WHERE case_id = %s AND log_seq = 2", (cid,))
    assert _grade_part(cid) == ["  E1  F6  by Asha Rao, log record 1" + LATER % 2, TABLE_USED]


def test_matrix_log_grade_a_deleted_only_row_shows():
    cid = new_case(2)
    grade(cid, "E2", "F", 6)
    _sql("DELETE FROM court_evidence_grades WHERE case_id = %s", (cid,))
    assert _grade_part(cid) == ["  E1  --  not graded", "  E2" + NOT_IN_TABLE % 1, TABLE_USED]


def test_matrix_log_grade_an_old_row_put_back_as_the_newest_shows():
    cid = new_case(1)
    grade(cid, "E1", "A", 1)
    grade(cid, "E1", "F", 6)
    columns = "case_id, evidence_id, source_reliability, information_credibility, graded_by_kind, graded_by, log_seq, created_at, tenant_id"
    _sql("WITH old AS (DELETE FROM court_evidence_grades WHERE case_id = %%s AND log_seq = 1 RETURNING %s) "
         "INSERT INTO court_evidence_grades (%s) SELECT %s FROM old" % (columns, columns, columns), (cid,))
    assert R.current(cid)["grades"]["E1"]["log_seq"] == 1
    assert _grade_part(cid) == ["  E1  A1  by Asha Rao, log record 1" + LATER % 2, TABLE_USED]


def test_matrix_log_grade_a_grade_given_between_the_two_reads_shows_until_the_report_is_run_again(monkeypatch):
    cid = new_case(1)
    grade(cid, "E1", "B", 2)
    current, todo = R.current, [("C", 3)]

    def between(case_id):
        read = current(case_id)
        while todo:
            grade(cid, "E1", *todo.pop())
        return read
    monkeypatch.setattr(R, "current", between)
    assert _grade_part(cid) == ["  E1  B2  by Asha Rao, log record 1" + LATER % 2, TABLE_USED]
    assert _grade_part(cid) == ["  E1  C3  by Asha Rao, log record 2, matches its log record"]


def test_matrix_elsewhere_a_grade_of_an_item_deleted_from_the_case_shows():
    cid = new_case(2)
    grade(cid, "E1", "B", 2)
    grade(cid, "E2", "A", 1)
    grade(cid, "E2", "C", 3)
    _sql("DELETE FROM court_evidence WHERE case_id = %s AND ref = 'E2'", (cid,))
    assert _grade_part(cid) == ["  E1  B2  by Asha Rao, log record 1, matches its log record", ELSEWHERE % "E2 (record 3)"]


# ---------------------------------------------------------------- AC-41: a server without the grades table

def test_matrix_ac41_the_report_answers_when_the_grades_cannot_be_read(monkeypatch):
    cid = new_case()
    assert L.add_claim(cid, "The tenant had the key.", ["E1"], agent="adv1")["ok"]
    monkeypatch.setattr(R, "CURRENT", R.CURRENT.replace("court_evidence_grades", "court_evidence_grades_not_there"))
    assert R.current(cid) == {"ok": False, "error": "database"}
    r = report(cid)
    assert r["grades_read"] is False and grades_part(r["text"]) == [NOT_READ]
