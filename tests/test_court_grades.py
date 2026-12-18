"""AI court: the grades of evidence items, written with their proof log record, on the real database."""
import hashlib
import pathlib
import threading
import uuid

import psycopg2
import pytest

from core import document_store, tenant, tenant_data
from core.court import grades as R
from core.court import hypotheses as H
from core.court import ledger as L
from core.court import prooflog as G

T = "pytest-courtgrade-"
ROOT = pathlib.Path(__file__).resolve().parent.parent
TEXT = "The lease was signed on 3 March and the rent is 1200 a month."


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


def case(name="c", **kw):
    r = L.create_case(T + name + "-" + str(uuid.uuid4())[:6], "Who changed the lock?", **kw)
    assert r["ok"], r
    return r["case"]["id"]


def evidence(cid, text=TEXT, **kw):
    r = L.add_evidence(cid, text, **kw)
    assert r["ok"], r
    return r["ref"]


def graded_case(n=1):
    cid = case()
    for i in range(n):
        evidence(cid, TEXT + " (%d)" % i)
    return cid


def rows(cid):
    return _sql("SELECT e.ref, g.source_reliability, g.information_credibility, g.graded_by_kind, g.graded_by, g.log_seq, g.tenant_id, g.id, g.created_at "
                "FROM court_evidence_grades g JOIN court_evidence e ON e.id = g.evidence_id WHERE g.case_id = %s ORDER BY g.id", (cid,), fetch=True)


def count(cid):
    return _sql("SELECT count(*) FROM court_evidence_grades WHERE case_id = %s", (cid,), fetch=True)[0][0]


def log_length(cid):
    v = G.verify(cid)
    assert v["ok"], v
    return v["length"]


def nothing_written(cid, length=0, grades=0):
    assert count(cid) == grades and log_length(cid) == length


# ---------------------------------------------------------------- ungraded, first grade, second grade

def test_a_new_item_is_ungraded():
    cid = case()
    for i in range(11):
        evidence(cid, TEXT + " (%d)" % i)
    assert R.current(cid) == {"ok": True, "grades": {}, "ungraded": ["E%d" % i for i in range(1, 12)]}
    assert count(cid) == 0
    assert R.current(case("empty")) == {"ok": True, "grades": {}, "ungraded": []}


def test_a_person_grades_an_item_and_the_log_says_so():
    cid = graded_case(2)
    sha = hashlib.sha256((TEXT + " (1)").encode("utf-8")).hexdigest()
    r = R.set_grade(cid, "E2", "B", 2, "Asha Rao")
    head = G.verify(cid)
    assert head["ok"] and head["length"] == 1
    assert r == {"ok": True, "ref": "E2", "source": "B", "information": 2, "previous": None, "log": {"seq": 1, "digest": head["head"]}}
    cur = R.current(cid)
    assert cur["ok"] is True and cur["ungraded"] == ["E1"] and set(cur["grades"]) == {"E2"}
    g = cur["grades"]["E2"]
    assert set(g) == {"source", "information", "by_kind", "by", "at", "log_seq"}
    assert (g["source"], g["information"], g["by_kind"], g["by"], g["log_seq"]) == ("B", 2, "person", "Asha Rao", 1)
    assert [x[:6] for x in rows(cid)] == [("E2", "B", 2, "person", "Asha Rao", 1)]
    rec = G.read(cid)["records"]
    assert len(rec) == 1 and rec[0]["seq"] == 1 and rec[0]["kind"] == "human" and rec[0]["agent"] == "Asha Rao" and rec[0]["tokens"] == 0
    assert rec[0]["payload"] == {"event": "grade", "evidence": "E2", "sha256": sha, "source": "B", "information": 2, "previous": None,
                                 "by_kind": "person", "by": "Asha Rao"}


def test_the_grade_is_logged_after_what_the_log_already_holds():
    cid = graded_case(1)
    assert G.append(cid, "note", "clerk", {"opened": True})["ok"]
    r = R.set_grade(cid, "E1", "A", 1, "Asha Rao")
    assert r["ok"] is True and r["log"]["seq"] == 2 and rows(cid)[0][5] == 2 and G.verify(cid)["length"] == 2


def test_a_new_grade_adds_a_row_and_keeps_the_old_one():
    cid = graded_case(1)
    before = _sql("SELECT * FROM court_evidence WHERE case_id = %s", (cid,), fetch=True)
    assert R.set_grade(cid, "E1", "B", 2, "Asha Rao")["ok"]
    first = rows(cid)
    r = R.set_grade(cid, "E1", "D", 4, "Ben Okafor")
    assert r == {"ok": True, "ref": "E1", "source": "D", "information": 4, "previous": {"source": "B", "information": 2},
                 "log": {"seq": 2, "digest": G.verify(cid)["head"]}}
    now = rows(cid)
    assert len(now) == 2 and now[0] == first[0] and now[1][:6] == ("E1", "D", 4, "person", "Ben Okafor", 2)
    g = R.current(cid)["grades"]["E1"]
    assert (g["source"], g["information"], g["by"], g["log_seq"]) == ("D", 4, "Ben Okafor", 2)
    recs = G.read(cid)["records"]
    assert len(recs) == 2 and recs[1]["payload"]["previous"] == {"source": "B", "information": 2} and recs[1]["payload"]["source"] == "D"
    assert G.verify(cid)["ok"] is True
    assert _sql("SELECT * FROM court_evidence WHERE case_id = %s", (cid,), fetch=True) == before
    assert L.verify_integrity(cid) == {"ok": True, "intact": True, "checked": 1, "changed": []}


def test_the_same_grade_again_is_refused_and_writes_nothing():
    cid = graded_case(1)
    assert R.set_grade(cid, "E1", "B", 2, "Asha Rao")["ok"]
    assert R.set_grade(cid, "E1", "B", 2, "Ben Okafor") == {"ok": False, "error": "same_grade", "source": "B", "information": 2}
    nothing_written(cid, length=1, grades=1)


def test_changing_one_axis_is_a_change():
    cid = graded_case(1)
    assert R.set_grade(cid, "E1", "B", 2, "Asha Rao")["ok"]
    assert R.set_grade(cid, "E1", "C", 2, "Asha Rao")["previous"] == {"source": "B", "information": 2}
    assert R.set_grade(cid, "E1", "C", 3, "Asha Rao")["previous"] == {"source": "C", "information": 2}
    assert R.set_grade(cid, "E1", "B", 2, "Asha Rao")["previous"] == {"source": "C", "information": 3}   # back to an earlier grade is a change too
    nothing_written(cid, length=4, grades=4)
    assert [r[1:3] for r in rows(cid)] == [("B", 2), ("C", 2), ("C", 3), ("B", 2)]


# ---------------------------------------------------------------- refusals

BAD = (
    [((None, "E1", "B", 2, "Asha"), "bad_id"), (("nope", "E1", "B", 2, "Asha"), "bad_id"), ((5, "E1", "B", 2, "Asha"), "bad_id")]
    + [(("CASE", ref, "B", 2, "Asha"), "bad_ref") for ref in ("E0", "C1", "E1 ", " E1", "e1", "E01", "E\uff11", "E" + "1" * 12, 1, None, ["E1"])]
    + [(("CASE", "E1", s, 2, "Asha"), "bad_source") for s in ("G", "a", " A", "A ", "\uff21", "", 1, None, ["A"])]
    + [(("CASE", "E1", "B", v, "Asha"), "bad_information") for v in (0, 7, -1, True, False, 3.0, "3", None)]
    + [(("CASE", "E1", "B", 2, p), "bad_person") for p in ("", "   ", "a" * 101, " " + "a" * 101, 5, None, ["Asha"], "As\u0007ha", "As\u202eha", "As\ud800ha",
                                                           "As\u200bha", "As\u2066ha", "As\nha", "As\x00ha")]
    + [(("CASE", "E0", "G", 0, ""), "bad_ref"), (("CASE", "E1", "G", 0, ""), "bad_source"), (("CASE", "E1", "B", 0, ""), "bad_information"),
       (("nope", "E0", "G", 0, ""), "bad_id")]
)


@pytest.mark.parametrize("args,code", BAD)
def test_a_bad_request_is_refused_before_anything_is_written(args, code):
    cid = graded_case(1)
    args = tuple(cid if a == "CASE" else a for a in args)
    assert R.set_grade(*args) == {"ok": False, "error": code}
    nothing_written(cid)


def test_a_name_of_a_hundred_characters_is_accepted_and_a_name_is_stored_stripped():
    cid = graded_case(2)
    assert R.set_grade(cid, "E1", "A", 1, "n" * 100)["ok"] is True
    assert R.set_grade(cid, "E2", "A", 1, "  Asha Rao \t")["ok"] is True
    assert [r[4] for r in rows(cid)] == ["n" * 100, "Asha Rao"]
    assert R.current(cid)["grades"]["E2"]["by"] == "Asha Rao"
    assert G.read(cid)["records"][1]["payload"]["by"] == "Asha Rao"


@pytest.mark.parametrize("person", ["As\u2028ha", "As\u2029ha", "Asha\u2028Rao"])
def test_a_line_or_paragraph_separator_in_a_name_is_refused(person):
    cid = graded_case(1)
    assert R.set_grade(cid, "E1", "B", 2, person) == {"ok": False, "error": "bad_person"}
    nothing_written(cid)


def test_the_name_limit_applies_to_the_stripped_name():
    cid = graded_case(2)
    assert R.set_grade(cid, "E1", "A", 1, "  " + "n" * 100 + " \t")["ok"] is True
    assert rows(cid)[0][4] == "n" * 100
    assert R.set_grade(cid, "E2", "A", 1, " " + "n" * 101 + " ") == {"ok": False, "error": "bad_person"}
    nothing_written(cid, length=1, grades=1)


def test_the_log_record_names_the_stripped_name_too():
    cid = graded_case(1)
    assert R.set_grade(cid, "E1", "B", 2, "  Asha Rao \t")["ok"] is True
    rec = G.read(cid)["records"][0]
    assert rec["agent"] == "Asha Rao" and rec["payload"]["by"] == "Asha Rao"


class Ref(str):
    pass


def test_a_str_subclass_is_not_a_ref():
    cid = graded_case(1)
    assert R.set_grade(cid, Ref("E1"), "B", 2, "Asha") == {"ok": False, "error": "bad_ref"}
    nothing_written(cid)


@pytest.mark.parametrize("source,information", [("A", 1), ("F", 6), ("F", 1), ("A", 6)])
def test_both_ends_of_both_scales_are_accepted(source, information):
    cid = graded_case(1)
    assert R.set_grade(cid, "E1", source, information, "Asha")["ok"] is True
    assert rows(cid)[0][1:3] == (source, information)


def test_an_unknown_case_or_item_is_refused_and_nothing_is_written():
    cid = graded_case(2)
    other = graded_case(1)
    evidence(other, "Only in the other case, item two.")
    evidence(other, "Only in the other case, item three.")
    assert R.set_grade(str(uuid.uuid4()), "E1", "B", 2, "Asha") == {"ok": False, "error": "not_found"}
    assert R.current(str(uuid.uuid4())) == {"ok": False, "error": "not_found"}
    assert R.set_grade(cid, "E3", "B", 2, "Asha") == {"ok": False, "error": "unknown_evidence"}
    assert R.set_grade(cid, "E30", "B", 2, "Asha") == {"ok": False, "error": "unknown_evidence"}
    nothing_written(cid)
    nothing_written(other)
    empty = case("empty")
    assert R.set_grade(empty, "E1", "B", 2, "Asha") == {"ok": False, "error": "unknown_evidence"}
    nothing_written(empty)


@pytest.mark.parametrize("freeze,status", [(lambda cid: L.close_case(cid), "closed"), (lambda cid: L.record_verdict(cid, "cannot decide"), "decided")])
def test_a_grade_cannot_change_on_a_closed_or_decided_case(freeze, status):
    cid = graded_case(2)
    assert R.set_grade(cid, "E1", "B", 2, "Asha")["ok"] is True                 # accepted while the case is open
    assert freeze(cid)["ok"] is True
    length = log_length(cid)
    assert R.set_grade(cid, "E1", "C", 3, "Asha") == {"ok": False, "error": "case_not_open", "status": status}
    assert R.set_grade(cid, "E2", "A", 1, "Asha") == {"ok": False, "error": "case_not_open", "status": status}
    nothing_written(cid, length=length, grades=1)
    cur = R.current(cid)
    assert cur["ok"] is True and cur["ungraded"] == ["E2"] and (cur["grades"]["E1"]["source"], cur["grades"]["E1"]["information"]) == ("B", 2)


def test_case_checks_come_before_the_item_check():
    cid = case()
    assert L.close_case(cid)["ok"]
    assert R.set_grade(cid, "E1", "B", 2, "Asha") == {"ok": False, "error": "case_not_open", "status": "closed"}


# ---------------------------------------------------------------- one transaction

def _insert_constant():
    found = [k for k, v in vars(R).items() if k.isupper() and isinstance(v, str) and "INSERT" in v.upper() and "court_evidence_grades" in v]
    assert len(found) == 1, found
    return found[0]


def test_a_failed_grade_insert_takes_the_log_record_back_with_it(monkeypatch):
    cid = graded_case(1)
    assert G.append(cid, "note", "clerk")["ok"]
    head = G.verify(cid)["head"]
    monkeypatch.setattr(R, _insert_constant(), "INSERT INTO court_evidence_grades_that_is_not_there (x) VALUES (1)")
    assert R.set_grade(cid, "E1", "B", 2, "Asha") == {"ok": False, "error": "database"}
    assert G.verify(cid) == {"ok": True, "length": 1, "head": head} and count(cid) == 0


def test_a_failed_log_write_leaves_no_grade(monkeypatch):
    cid = graded_case(1)

    def broken(*a, **k):
        raise RuntimeError("the log is down")
    monkeypatch.setattr(G, "_write", broken)
    assert R.set_grade(cid, "E1", "B", 2, "Asha") == {"ok": False, "error": "database"}
    monkeypatch.undo()
    nothing_written(cid)


def test_a_log_write_that_refuses_leaves_no_grade(monkeypatch):
    cid = graded_case(1)
    monkeypatch.setattr(G, "_write", lambda *a, **k: {"ok": False, "error": "not_found"})
    assert R.set_grade(cid, "E1", "B", 2, "Asha") == {"ok": False, "error": "not_found"}
    monkeypatch.undo()
    nothing_written(cid)


def test_no_connection_is_an_answer_not_an_error(monkeypatch):
    cid = graded_case(1)
    monkeypatch.setattr(L, "_connect", lambda: (_ for _ in ()).throw(RuntimeError("down")))
    assert R.set_grade(cid, "E1", "B", 2, "Asha") == {"ok": False, "error": "database"}
    assert R.current(cid) == {"ok": False, "error": "database"}
    monkeypatch.undo()
    nothing_written(cid)


# ---------------------------------------------------------------- the table itself

def _ids(cid):
    return _sql("SELECT id FROM court_evidence WHERE case_id = %s AND ref = 'E1'", (cid,), fetch=True)[0][0]


def _direct(cid, seq, source="B", information=2, kind="person", by="Asha"):
    _sql("INSERT INTO court_evidence_grades (case_id, evidence_id, source_reliability, information_credibility, graded_by_kind, graded_by, log_seq) "
         "VALUES (%s, %s, %s, %s, %s, %s, %s)", (cid, _ids(cid), source, information, kind, by, seq))


def test_a_grade_row_needs_its_log_record():
    cid = graded_case(1)
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        _direct(cid, 1)
    assert G.append(cid, "human", "Asha")["ok"]
    _direct(cid, 1)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _direct(cid, 1, source="C")
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        _direct(cid, 2)
    other = graded_case(1)
    assert G.append(other, "human", "Asha")["ok"] and G.append(other, "human", "Asha")["ok"]
    with pytest.raises(psycopg2.errors.ForeignKeyViolation):
        _direct(cid, 2)                                  # a record of another case does not count
    assert count(cid) == 1


@pytest.mark.parametrize("change", [dict(source="G"), dict(source="a"), dict(source=""), dict(source="AB"), dict(information=0), dict(information=7),
                                    dict(kind="model"), dict(kind=""), dict(kind="Person"), dict(by="")])
def test_the_database_refuses_a_value_off_the_scale(change):
    cid = graded_case(1)
    assert G.append(cid, "human", "Asha")["ok"]
    with pytest.raises(psycopg2.errors.CheckViolation):
        _direct(cid, 1, **change)
    assert count(cid) == 0


@pytest.mark.parametrize("change", [dict(source="A", information=1), dict(source="F", information=6), dict(kind="rule", by="a-rule")])
def test_the_database_takes_a_value_on_the_scale(change):
    cid = graded_case(1)
    assert G.append(cid, "human", "Asha")["ok"]
    _direct(cid, 1, **change)
    assert count(cid) == 1


def test_the_table_has_the_columns_of_the_schema():
    cols = _sql("SELECT column_name, data_type, is_nullable FROM information_schema.columns WHERE table_name = 'court_evidence_grades' ORDER BY ordinal_position",
                fetch=True)
    assert cols == [("id", "bigint", "NO"), ("case_id", "uuid", "NO"), ("evidence_id", "uuid", "NO"), ("source_reliability", "text", "NO"),
                    ("information_credibility", "smallint", "NO"), ("graded_by_kind", "text", "NO"), ("graded_by", "text", "NO"),
                    ("log_seq", "integer", "NO"), ("created_at", "timestamp with time zone", "NO"), ("tenant_id", "text", "NO")]


# ---------------------------------------------------------------- tenants, erase

def test_a_tenant_cannot_grade_or_read_the_grades_of_another(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("tgr-a"):
        cid = graded_case(1)
        assert R.set_grade(cid, "E1", "B", 2, "Asha")["ok"]
        assert R.current(cid)["grades"]["E1"]["source"] == "B"
    with tenant.use_tenant("tgr-b"):
        assert R.set_grade(cid, "E1", "C", 3, "Mallory") == {"ok": False, "error": "not_found"}
        assert R.current(cid) == {"ok": False, "error": "not_found"}
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert [r[1:7] for r in rows(cid)] == [("B", 2, "person", "Asha", 1, "tgr-a")]
    assert _sql("SELECT count(*) FROM court_log WHERE case_id = %s", (cid,), fetch=True)[0][0] == 1


def test_deleting_the_case_removes_its_grades():
    cid = graded_case(2)
    assert R.set_grade(cid, "E1", "B", 2, "Asha")["ok"] and R.set_grade(cid, "E2", "C", 3, "Asha")["ok"]
    assert count(cid) == 2
    _sql("DELETE FROM court_cases WHERE id = %s", (cid,))
    assert count(cid) == 0


def test_erasing_a_tenant_removes_grades_before_what_they_point_at():
    conn = document_store._connect()
    try:
        tables, retained = tenant_data._tables(conn.cursor())
    finally:
        conn.close()
    assert "court_evidence_grades" in tables and "court_evidence_grades" not in retained
    for parent in ("court_evidence", "court_log", "court_cases"):
        assert tables.index("court_evidence_grades") < tables.index(parent), parent


# ---------------------------------------------------------------- two writers

def test_two_people_grading_the_same_item_at_once():
    for values in ([("B", 2), ("C", 3)], [("B", 2), ("B", 2)], [("A", 1), ("D", 4), ("A", 1), ("F", 6), ("D", 4), ("B", 2)]):
        cid = graded_case(1)
        out, lock = [], threading.Lock()
        start = threading.Barrier(len(values))

        def work(i, s, n):
            start.wait()
            r = R.set_grade(cid, "E1", s, n, "person%d" % i)
            with lock:
                out.append(r)
        threads = [threading.Thread(target=work, args=(i, s, n)) for i, (s, n) in enumerate(values)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert all(r["ok"] is True or r["error"] == "same_grade" for r in out), out
        done = [r for r in out if r["ok"]]
        assert done
        v = G.verify(cid)
        assert v["ok"] is True and v["length"] == len(done)
        assert sorted(r["log"]["seq"] for r in done) == list(range(1, len(done) + 1))
        got = rows(cid)
        assert len(got) == len(done)
        recs = {r["seq"]: r for r in G.read(cid)["records"]}
        prev = None
        for row in got:
            p = recs[row[5]]["payload"]
            assert (p["source"], p["information"], p["by"]) == (row[1], row[2], row[4])
            assert p["previous"] == prev
            prev = {"source": row[1], "information": row[2]}
        if values == [("B", 2), ("B", 2)]:
            assert len(done) == 1


# ---------------------------------------------------------------- upgrade

def _block():
    text = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
    return text[text.index("-- AI court, stage C1c"):]


def test_the_schema_block_runs_twice_and_keeps_the_grades():
    block = _block()
    assert "CREATE TABLE IF NOT EXISTS court_evidence_grades" in block
    cid = graded_case(2)
    assert G.append(cid, "human", "Asha")["ok"]
    _direct(cid, 1, source="C", information=5)
    before = rows(cid)
    _sql(block)
    _sql(block)
    assert rows(cid) == before
    names = _sql("SELECT conname, count(*) FROM pg_constraint WHERE conrelid = 'court_evidence_grades'::regclass GROUP BY conname", fetch=True)
    assert names and all(n == 1 for _, n in names)
    assert {"p", "f", "c", "u"} <= {k for k, in _sql("SELECT contype FROM pg_constraint WHERE conrelid = 'court_evidence_grades'::regclass", fetch=True)}
    assert _sql("SELECT count(*) FROM pg_indexes WHERE tablename = 'court_evidence_grades' AND indexname = 'court_evidence_grades_evidence_idx'",
                fetch=True)[0][0] == 1
    cur = R.current(cid)
    assert cur["ok"] is True and cur["ungraded"] == ["E2"] and (cur["grades"]["E1"]["source"], cur["grades"]["E1"]["information"]) == ("C", 5)


# ---------------------------------------------------------------- the stored grades feed the matrix

def test_stored_grades_go_into_the_matrix_and_the_claim_grade_as_they_are():
    cid = graded_case(3)
    assert R.set_grade(cid, "E1", "B", 2, "Asha")["ok"] and R.set_grade(cid, "E2", "D", 5, "Asha")["ok"]
    grades = R.current(cid)["grades"]
    hs = [{"id": "H1", "text": "The tenant changed the lock"}, {"id": "H2", "text": "The landlord changed the lock"}]
    cells = {"E1": {"H1": "consistent", "H2": "inconsistent"}, "E2": {"H1": "neutral", "H2": "neutral"}, "E3": {"H1": "inconsistent", "H2": "consistent"}}
    m = H.compare(hs, ["E1", "E2", "E3"], cells, grades)
    assert m["ok"] is True
    assert [row["grade"] for row in m["matrix"]] == [{"source": "B", "information": 2}, {"source": "D", "information": 5}, None]
    c = H.claim_grade(["E1", "E2"], grades)
    assert (c["source"], c["information"], c["source_items"], c["information_items"]) == ("D", 5, ["E2"], ["E2"])
    assert H.claim_grade(["E1", "E3"], grades)["ungraded"] == ["E3"]
