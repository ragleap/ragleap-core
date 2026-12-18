"""The grades of evidence items in the AI court (#1926, table court_evidence_grades in db/schema.sql, rules in docs/court-hypotheses.md).

The only code that writes a grade. An item has two grades, the reliability of its source (A to F) and the credibility of its information
(1 to 6), on the scales of core/court/hypotheses.py. A grade is an input given by a named person; the code cannot check that the name
belongs to a person and not to a program (the same limit as the judges in proof.py). Rules that compute a grade are not built yet.

Evidence rows are never updated, so a grade is not a column of the item: each grading adds a row, the newest row is the grade, and an item
with no row is ungraded. Each row is written in the same transaction as its proof log record and names it (log_seq), so a grade without
its record cannot be stored. A decided or closed case takes no grade change. Every function returns a plain dict with "ok" and never
raises (a database problem is {"ok": False, "error": "database"}). Every query names the tenant, as in the ledger.
"""
import unicodedata

from core.court import hypotheses, ledger, prooflog

KIND = "person"
INSERT_GRADE = ("INSERT INTO court_evidence_grades (case_id, evidence_id, source_reliability, information_credibility, graded_by_kind, graded_by, log_seq) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)")
LAST_GRADE = ("SELECT source_reliability, information_credibility FROM court_evidence_grades "
              "WHERE evidence_id = %s AND tenant_id = ragleap_tenant() ORDER BY id DESC LIMIT 1")
CURRENT = ("SELECT DISTINCT ON (g.evidence_id) e.ref, g.source_reliability, g.information_credibility, g.graded_by_kind, g.graded_by, g.created_at, g.log_seq "
           "FROM court_evidence_grades g JOIN court_evidence e ON e.id = g.evidence_id "
           "WHERE g.case_id = %s AND g.tenant_id = ragleap_tenant() AND e.tenant_id = ragleap_tenant() ORDER BY g.evidence_id, g.id DESC")


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _order(ref):
    return (len(ref), ref)


def _person(value):
    """The name, stripped, or None: not empty, at most ledger.MAX_NAME characters, no control, surrogate, line or paragraph separator or
    invisible format character."""
    if type(value) is not str:
        return None
    name = value.strip()
    if not name or len(name) > ledger.MAX_NAME:
        return None
    if any(c in prooflog.REMOVED or unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") for c in name):
        return None
    return name


def set_grade(case_id, ref, source, information, person) -> dict:
    """Grade one evidence item of an open case, as `person`. The grade row and its proof log record (kind "human") are written in one
    transaction: both are stored or neither is. The same grade as the current one is refused with same_grade, so the log holds changes only."""
    cid = ledger._uuid(case_id)
    if not cid:
        return _fail("bad_id")
    if type(ref) is not str or not ledger._ref_ok(ref, "E"):
        return _fail("bad_ref")
    if type(source) is not str or source not in hypotheses.SOURCE:
        return _fail("bad_source")
    if type(information) is not int or information not in hypotheses.INFORMATION:
        return _fail("bad_information")
    who = _person(person)
    if who is None:
        return _fail("bad_person")

    def work(cur):
        case = ledger._case_row(cur, cid, lock=True)
        if not case:
            return _fail("not_found")
        if case["status"] != "open":
            return _fail("case_not_open", status=case["status"])
        cur.execute("SELECT id, content_sha256 FROM court_evidence WHERE case_id = %s AND tenant_id = ragleap_tenant() AND ref = %s", (cid, ref))
        item = cur.fetchone()
        if not item:
            return _fail("unknown_evidence")
        cur.execute(LAST_GRADE, (item[0],))
        last = cur.fetchone()
        previous = {"source": last[0], "information": last[1]} if last else None
        if previous == {"source": source, "information": information}:
            return _fail("same_grade", source=source, information=information)
        payload = {"event": "grade", "evidence": ref, "sha256": item[1], "source": source, "information": information, "previous": previous,
                   "by_kind": KIND, "by": who}
        record, err = prooflog._prepare("human", who, payload, 0)
        if err:
            return err
        done = prooflog._write(cur, cid, [record])
        if not done["ok"]:
            return done
        log = done["records"][0]
        cur.execute(INSERT_GRADE, (cid, item[0], source, information, KIND, who, log["seq"]))
        return {"ok": True, "ref": ref, "source": source, "information": information, "previous": previous,
                "log": {"seq": log["seq"], "digest": log["digest"]}}
    return ledger._run(work)


def current(case_id) -> dict:
    """The grade of every graded item of a case ({ref: {"source", "information", "by_kind", "by", "at", "log_seq"}}) and the ids of the
    ungraded items, in numeric order. The "grades" value can be given to hypotheses.compare and hypotheses.claim_grade as it is."""
    cid = ledger._uuid(case_id)
    if not cid:
        return _fail("bad_id")

    def work(cur):
        if not ledger._case_row(cur, cid):
            return _fail("not_found")
        cur.execute("SELECT ref FROM court_evidence WHERE case_id = %s AND tenant_id = ragleap_tenant()", (cid,))
        refs = sorted((r[0] for r in cur.fetchall()), key=_order)
        cur.execute(CURRENT, (cid,))
        found = {r[0]: {"source": r[1], "information": r[2], "by_kind": r[3], "by": r[4], "at": r[5].isoformat(), "log_seq": r[6]}
                 for r in cur.fetchall()}
        return {"ok": True, "grades": {r: found[r] for r in refs if r in found}, "ungraded": [r for r in refs if r not in found]}
    return ledger._run(work)
