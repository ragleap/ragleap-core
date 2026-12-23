"""AI court: the report shows the grades and the competing-hypotheses matrix of a case (#1926), on the real database."""
import json
import re
import threading
import uuid

import pytest

from core import document_store, tenant
from core.court import grades as R
from core.court import hypotheses as H
from core.court import ledger as L
from core.court import proof as P
from core.court import prooflog as G
from tests.test_court_hypotheses import THREE_PAYLOAD, big, canonical_size, exactly, payload_of
from tests.test_court_report_matrix_nodb import ELSEWHERE, LATER, NOT_IN_TABLE, NOT_READ, TABLE_USED, grades_header, grades_part, header, matrix_part, notes_and_body

T = "pytest-courtmatrix-"
C, I, N = "consistent", "inconsistent", "neutral"
HYPOTHESES = [{"id": "H1", "text": "The tenant changed the lock"}, {"id": "H2", "text": "The landlord changed the lock"}]
CELLS = {"E1": {"H1": C, "H2": I}, "E2": {"H1": N, "H2": N}, "E3": {"H1": I, "H2": C}}
MATRIX = (HYPOTHESES, ["E3", "E1", "E2"], CELLS)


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


def add_matrix(cid, args=MATRIX, by="Asha Rao"):
    r = H.matrix_entry(*args, by)
    assert r["ok"] is True and len(r["entries"]) == 1, r
    return G.append(cid, **r["entries"][0])


def grade(cid, ref, source, information, who="Asha Rao"):
    r = R.set_grade(cid, ref, source, information, who)
    assert r["ok"] is True, r
    return r["log"]["seq"]


def report(cid):
    r = G.report(cid)
    assert r["ok"] is True, r
    return r


def in_log(cid):
    return _sql("SELECT count(*) FROM court_log WHERE case_id = %s", (cid,), fetch=True)[0][0]


# ---------------------------------------------------------------- AC-35, AC-36: end to end and the size of a record

def test_matrix_ac35_grades_and_a_matrix_of_a_case_are_in_its_report():
    cid = new_case()
    assert L.add_claim(cid, "The tenant had the key.", ["E1", "E2"], agent="adv1")["ref"] == "C1"
    assert L.add_claim(cid, "The landlord was away.", ["E2", "E3"], agent="adv2")["ref"] == "C2"
    assert (grade(cid, "E1", "B", 2), grade(cid, "E2", "D", 1, "Ben Okafor")) == (1, 2)
    assert add_matrix(cid)["seq"] == 3
    r = report(cid)
    assert grades_part(r["text"]) == [grades_header(2, 3), "  E1  B2  by Asha Rao, log record 1, matches its log record",
                                      "  E2  D1  by Ben Okafor, log record 2, matches its log record", "  E3  --  not graded",
                                      "  C1: weakest source D (E2), weakest information 2 (E1)", "  C2: no grade; not graded: E3"]
    assert matrix_part(r["text"])[0] == header(3)
    notes, body = notes_and_body(r["text"])
    assert notes == [] and "\n".join(body) == H.render(*MATRIX, R.current(cid)["grades"])["text"]
    assert [line.split() for line in body if re.match(r"E\d", line)] == [["E1", "B2", "C", "I", "*"], ["E2", "D1", "N", "N"], ["E3", "--", "I", "C", "*"]]
    v = G.verify(cid)
    assert v["ok"] is True and (r["length"], r["head"]) == (3, v["head"]) and v["length"] == 3
    assert (r["matrix_seq"], r["matrix_records"], r["grades_read"], r["chain_ok"], r["result"]) == (3, 1, True, True, None)
    back = H.recorded_matrix(G.read(cid)["records"])
    assert (back["seq"], back["by"], back["hypotheses"], back["evidence"], back["cells"]) == (3, "Asha Rao", HYPOTHESES, ["E1", "E2", "E3"], CELLS)
    # a grade given afterwards is the one shown, and the report says that the marks came first
    assert grade(cid, "E3", "A", 1) == 4
    r = report(cid)
    assert notes_and_body(r["text"])[0] == ["Graded or regraded after this matrix was recorded: E3 (record 4). The marks were made before these grades."]
    line = next(line for line in grades_part(r["text"]) if line.startswith("  C2: "))
    assert line.startswith("  C2: weakest source D (E2), weakest information 1 (") and re.findall(r"E\d+", line) == ["E2", "E2", "E3"]


@pytest.mark.parametrize("args", [exactly(20000), big(text="x" * 500), big(text='"' * 500), big(2, 1, "t")], ids=["exactly-the-limit", "ascii", "quotes", "small"])
def test_matrix_ac36_an_accepted_entry_always_fits_in_the_log(args):
    cid = new_case(1)
    assert add_matrix(cid, args)["ok"] is True
    text = _sql("SELECT payload FROM court_log WHERE case_id = %s", (cid,), fetch=True)[0][0]
    assert len(text) == canonical_size(payload_of(*args)) and json.loads(text) == payload_of(*args)
    r = report(cid)
    assert r["matrix_seq"] == 1 and "\n".join(notes_and_body(r["text"])[1]) == H.render(*args)["text"]


def test_matrix_ac36_what_the_entry_refuses_the_log_would_refuse_too():
    cid, over = new_case(1), exactly(20001)
    assert G.append(cid, "note", "Asha Rao", payload_of(*over)) == {"ok": False, "error": "payload_too_big"}
    assert H.matrix_entry(*over, "Asha Rao") == {"ok": False, "error": "matrix_too_big", "size": 20001, "limit": 20000}


# ---------------------------------------------------------------- AC-37: tenants

def test_matrix_ac37_a_tenant_cannot_read_or_add_a_matrix_of_another(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("tmx-a"):
        cid = new_case()
        grade(cid, "E1", "B", 2)
        assert add_matrix(cid)["ok"] is True
        before = report(cid)
        assert before["matrix_seq"] == 2 and grades_part(before["text"])[1].startswith("  E1  B2  by Asha Rao")
    with tenant.use_tenant("tmx-b"):
        assert G.report(cid) == {"ok": False, "error": "not_found"}
        assert add_matrix(cid, by="Mallory") == {"ok": False, "error": "not_found"}
    with tenant.use_tenant("tmx-a"):
        assert report(cid) == before
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert in_log(cid) == 2


# ---------------------------------------------------------------- AC-38: closed and decided cases

def _bench():
    return [{"judge": j, "verdict": "likely"} for j in ("a", "b", "c")]


@pytest.mark.parametrize("how", ["closed", "decided"])
def test_matrix_ac38_a_closed_or_decided_case_still_takes_a_matrix_but_no_grade(how):
    cid = new_case()
    assert P.admit_claim(cid, "The tenant had the key.", ["E1"], agent="adv1")["ref"] == "C1"
    grade(cid, "E1", "B", 2)
    assert add_matrix(cid)["seq"] == 2
    if how == "closed":
        assert L.close_case(cid)["ok"] is True
    else:
        r = P.admit_verdict(cid, "likely", votes=_bench(), bench_size=3, basis=["C1"])
        assert r["ok"] is True and r["log"]["seq"] == 3, r
    before = report(cid)
    assert before["matrix_seq"] == 2 and "recorded after the verdict record" not in before["text"]
    changed = {"E1": {"H1": I, "H2": I}, "E2": {"H1": N, "H2": N}, "E3": {"H1": I, "H2": C}}
    seq = add_matrix(cid, (HYPOTHESES, ["E1", "E2", "E3"], changed), "Ben Okafor")["seq"]
    assert R.set_grade(cid, "E1", "A", 1, "Asha Rao") == {"ok": False, "error": "case_not_open", "status": how}
    r = report(cid)
    assert matrix_part(r["text"])[0] == header(seq, "Ben Okafor") and r["matrix_seq"] == seq and r["matrix_records"] == 2
    notes, body = notes_and_body(r["text"])
    late = "This matrix was recorded after the verdict record (record 3). The verdict did not rest on it."
    assert (late in notes) is (how == "decided") and "The log holds 2 matrix records (records 2, %d); the last one is shown." % seq in notes
    assert "\n".join(body) == H.render(HYPOTHESES, ["E1", "E2", "E3"], changed, R.current(cid)["grades"])["text"]
    assert grades_part(r["text"]) == grades_part(before["text"]) and (r["result"], r["result_source"]) == (before["result"], before["result_source"])


# ---------------------------------------------------------------- AC-39: a changed record

@pytest.mark.parametrize("marks,shown", [(["CC", "NN", "IC"], True), (["CX", "NN", "IC"], False)], ids=["another-mark", "no-mark"])
def test_matrix_ac39_a_matrix_record_changed_in_the_database_breaks_the_chain(marks, shown):
    cid = new_case()
    assert G.append(cid, "note", "clerk")["ok"] and add_matrix(cid)["seq"] == 2
    payload = dict(payload_of(*MATRIX), marks=marks)
    _sql("UPDATE court_log SET payload = %s WHERE case_id = %s AND seq = 2", (G.canonical(payload), cid))
    r = report(cid)
    assert "THE CHAIN IS BROKEN at record 2 (digest). Do not rely on this report." in r["text"] and r["chain_ok"] is False
    part = matrix_part(r["text"])
    assert not [line for line in part if "covered by the chain" in line]
    if shown:
        assert part[0] == "COMPETING HYPOTHESES (log record 2, marks given under the name Asha Rao; the chain is broken, so the log does not vouch for this record)"
        assert "E1    --     C   C" in notes_and_body(r["text"])[1] and r["matrix_seq"] == 2
    else:
        assert part[0] == "COMPETING HYPOTHESES" and "Log record 2 is a matrix record that cannot be read (" in part[1] and r["matrix_seq"] is None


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


# ---------------------------------------------------------------- AC-40: writers and readers at once

def test_matrix_ac40_a_report_made_while_others_write_describes_one_moment():
    cid = new_case(4)
    done, errors, reports, start = threading.Event(), [], [], threading.Barrier(8)

    def write(k):
        try:
            start.wait()
            for j in range(6):
                out = [add_matrix(cid, by="writer %d" % k), R.set_grade(cid, "E%d" % (k + 1), "ABCDEF"[j], 1 + j, "writer %d" % k)]
                errors.extend(r for r in out if not r["ok"])
        except Exception as e:                                   # noqa: BLE001 - an error in a thread must fail the test
            errors.append(repr(e))

    def read():
        try:
            start.wait()
            while True:
                last = done.is_set()
                reports.append(G.report(cid))
                if last:
                    return
        except Exception as e:                                   # noqa: BLE001
            errors.append(repr(e))
    writers = [threading.Thread(target=write, args=(k,)) for k in range(4)]
    readers = [threading.Thread(target=read) for _ in range(4)]
    [t.start() for t in writers + readers]
    [t.join() for t in writers]
    done.set()
    [t.join() for t in readers]
    assert errors == [] and len(reports) >= 4
    for r in reports:
        assert r["ok"] is True and r["chain_ok"] is True and r["grades_read"] is True, r
        assert r["matrix_seq"] is None or 1 <= r["matrix_seq"] <= r["length"]
        lines = [line for line in grades_part(r["text"]) if re.match(r"  E\d+  ", line)]
        numbers = [int(n) for line in lines for n in re.findall(r"(?i)log record (\d+)", line)]
        assert all(n <= r["length"] for n in numbers), lines
        # a grade given between the two reads is in the log only; nothing else can be wrong with a grade here
        assert all(re.search(r", matches its log record$|: LOG RECORD \d+ HOLDS A LATER GRADE$|, BUT LOG RECORD \d+ HOLDS A GRADE$|  --  not graded$", line)
                   for line in lines), lines
        assert all(int(m[2]) > int(m[1]) for line in lines for m in [re.search(r"log record (\d+): LOG RECORD (\d+) HOLDS", line)] if m), lines
    v = G.verify(cid)
    assert v["ok"] is True and v["length"] == 48 and reports[-1]["length"] == 48 and reports[-1]["matrix_records"] == 24
    assert all(line.endswith(", matches its log record") for line in grades_part(report(cid)["text"])[1:])          # nobody writes any more


# ---------------------------------------------------------------- AC-41: a server without the grades table

def test_matrix_ac41_the_report_answers_when_the_grades_cannot_be_read(monkeypatch):
    cid = new_case()
    assert L.add_claim(cid, "The tenant had the key.", ["E1"], agent="adv1")["ok"]
    monkeypatch.setattr(R, "CURRENT", R.CURRENT.replace("court_evidence_grades", "court_evidence_grades_not_there"))
    assert R.current(cid) == {"ok": False, "error": "database"}
    r = report(cid)
    assert r["grades_read"] is False and grades_part(r["text"]) == [NOT_READ]


def test_matrix_ac41_the_matrix_is_shown_when_the_grades_cannot_be_read(monkeypatch):
    cid = new_case()
    assert G.append(cid, "note", "Asha Rao", dict(THREE_PAYLOAD))["ok"]
    monkeypatch.setattr(R, "CURRENT", R.CURRENT.replace("court_evidence_grades", "court_evidence_grades_not_there"))
    r = report(cid)
    assert r["grades_read"] is False and r["matrix_seq"] == 1
    assert "Grades could not be read; -- below does not mean not graded." in notes_and_body(r["text"])[0]
