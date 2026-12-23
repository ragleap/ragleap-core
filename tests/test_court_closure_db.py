"""AI court: the closure criteria on a real case. The records are written by the real gate, log and cross-examination and read back from the
database, so a change in any form they write or read makes this fail."""
import uuid

import pytest

from core import document_store
from core.court import crossexam, ledger, proof, prooflog

T = "pytest-courtclosure-"
PACKAGE = "documents-01"
SALES = "Sales were 1,200 units at 3.50 each in 2020."
REPORT = "A second report lists 40 stores."
BOUNDS = {"kind": "pdf", "lines_per_page": [3]}
LOCATOR = {"kind": "pdf", "page": 1, "line": 2}


def _module():
    from core.court import closure                   # imported here so that each test reports its own failure
    return closure


def _sql(sql, args=()):
    conn = document_store._connect()
    try:
        conn.cursor().execute(sql, args)
        conn.commit()
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def clean():
    _sql("DELETE FROM court_cases WHERE title LIKE %s", (T + "%",))
    yield
    _sql("DELETE FROM court_cases WHERE title LIKE %s", (T + "%",))


def read_all(cid, page=1000):
    """Every record of the log, page by page, as the docs page tells the caller to do it."""
    records = []
    while True:
        got = prooflog.read(cid, after=len(records), limit=page)
        assert got["ok"] is True, got
        if not got["records"]:
            return records
        records += got["records"]


def write(cid, result):
    assert result["ok"] is True, result
    for e in result["entries"]:
        assert prooflog.append(cid, e["kind"], e["agent"], e["payload"], e["tokens"])["ok"] is True
    return result


def ask(cid, claim, items, **kw):
    given = dict(dict(case=cid, seq=1, critic="crit1", role="critic", to="adv1", claim=claim, ask="where"), **kw)
    return write(cid, crossexam.ask(read_all(cid), ledger.list_claims(cid)["claims"], items, **given))["question"]


def answer(cid, question, items, **form):
    return write(cid, crossexam.answer(read_all(cid), items, question=question, agent="adv1", role="advocate", **form))


def evaluate(cid, *claims, **change):
    given = dict(file=ledger.case_file(cid), records=read_all(cid), chain=prooflog.verify(cid), integrity=ledger.verify_integrity(cid),
                 packages=[{"id": PACKAGE, "claims": list(claims), "replication": None}])
    return _module().evaluate(**dict(given, **change))


def package(cid, *claims, **change):
    r = evaluate(cid, *claims, **change)
    assert r["ok"] is True, r
    p = r["packages"][PACKAGE]
    return p["closed"], [(x["code"], x.get("claim")) for x in p["reasons"]]


def gated(cid, text, refs, **kw):
    """A claim that goes through the gate, with the result of the gate in the log."""
    r = proof.admit_claim(cid, text, refs, agent="spec1", role="advocate", **kw)
    assert r["ok"] is True, r
    assert prooflog.log_gate_result(cid, "gate", r["ref"], r)["ok"] is True
    return r["ref"]


@pytest.fixture
def case():
    """A case with two claims: E1 has a position from a quote in both, E2 only from an answer in the cross-examination."""
    cid = ledger.create_case(T + uuid.uuid4().hex[:8], "What were the sales?")["case"]["id"]
    assert [ledger.add_evidence(cid, text)["ref"] for text in (SALES, REPORT)] == ["E1", "E2"]
    items = {e["ref"]: {"sha256": e["sha256"], "bounds": BOUNDS} for e in ledger.list_evidence(cid)["evidence"]}
    assert prooflog.append(cid, "case", "clerk", {"opened": True})["ok"] is True
    assert gated(cid, "In 2020 the shop sold 1200 units.", ["E1"], quotes=[{"ref": "E1", "quote": "Sales were 1,200 units"}]) == "C1"
    assert gated(cid, "The sales of 4200 came from 40 stores.", ["E1", "E2"], quotes=[{"ref": "E1", "quote": "units at 3.50 each"}],
                 calculations=[{"expression": "1200 * 3.5", "claimed": "4200"}]) == "C2"
    write(cid, crossexam.next_round(read_all(cid), 3))
    return cid, items


def test_a_real_case_is_closed_and_one_more_question_opens_it(case):
    cid, items = case
    assert package(cid, "C1", "C2") == (False, [("citation_without_locator", "C2")])
    answer(cid, ask(cid, "C2", items, evidence_ref="E2"), items, citation={"evidence": "E2", "locator": LOCATOR})
    r = evaluate(cid, "C1", "C2")
    chain = prooflog.verify(cid)
    assert r["ok"] is True and (r["head"], r["length"]) == (chain["head"], chain["length"])
    p = r["packages"][PACKAGE]
    assert p["closed"] is True and p["state"] == "closed" and p["reasons"] == []
    counts = {k: p["coverage"][k] for k in ("claims_checked", "figures", "citations_located", "located_by_quote", "located_by_answer", "questions_answered")}
    assert counts == {"claims_checked": 2, "figures": 4, "citations_located": 3, "located_by_quote": 2, "located_by_answer": 1, "questions_answered": 1}
    question = ask(cid, "C1", items, ask="how much", text="How much was it?", seq=2)
    r = evaluate(cid, "C1", "C2")
    assert r["packages"][PACKAGE]["closed"] is False
    assert r["packages"][PACKAGE]["reasons"] == [{"code": "question_open", "claim": "C1", "questions": [question]}]


def test_a_real_log_must_be_read_to_the_end(case):
    cid, _ = case
    whole = read_all(cid)
    assert len(whole) > 4 and read_all(cid, page=2) == whole
    assert package(cid, "C1") == (True, [])
    first = prooflog.read(cid, limit=4)["records"]
    r = evaluate(cid, "C1", records=first)
    assert (r["ok"], r["closed"], r["error"]) == (False, False, "log_not_whole")


def test_a_real_claim_that_did_not_pass_the_gate_stays_open(case):
    cid, _ = case
    assert ledger.add_claim(cid, "The shop sold 1200 units.", ["E1"])["ref"] == "C3"     # straight into the table
    closed, reasons = package(cid, "C3")
    assert closed is False and set(reasons) == {("figures_not_checked", "C3"), ("citation_without_locator", "C3")}
    assert gated(cid, "We assume the clock was right.", ["E1"], assumption=True) == "C4"
    closed, reasons = package(cid, "C4")
    assert closed is False and ("claim_is_assumption", "C4") in reasons
    blocked = proof.admit_claim(cid, "The shop sold 999 units.", ["E1"])
    assert blocked["ok"] is False and prooflog.log_gate_result(cid, "gate", "C1", blocked)["ok"] is True
    assert package(cid, "C1") == (True, [])          # a refusal is no check, and the claim it was about was never stored


def test_changes_made_in_the_database_behind_the_ledger_are_found(case):
    cid, _ = case
    assert package(cid, "C1") == (True, [])
    _sql("UPDATE court_evidence SET content = 'quietly rewritten' WHERE case_id = %s AND ref = 'E2'", (cid,))
    assert package(cid, "C1") == (True, [])          # C1 does not cite E2
    _sql("UPDATE court_evidence SET content = 'quietly rewritten too' WHERE case_id = %s AND ref = 'E1'", (cid,))
    assert package(cid, "C1") == (False, [("evidence_changed", "C1")])
    _sql("UPDATE court_claims SET text = 'The shop sold units.' WHERE case_id = %s AND ref = 'C1'", (cid,))
    closed, reasons = package(cid, "C1")
    assert closed is False and set(reasons) == {("evidence_changed", "C1"), ("figures_count_differs", "C1")}
    whole = prooflog.verify(cid)
    _sql("UPDATE court_log SET agent = 'somebody' WHERE case_id = %s AND seq = 2", (cid,))
    r = evaluate(cid, "C1", chain=whole)
    assert (r["ok"], r["closed"], r["error"], r["seq"], r["problem"]) == (False, False, "chain_broken", 2, "digest")
    assert evaluate(cid, "C1")["error"] == "chain_not_verified"      # what verify says about the changed log
