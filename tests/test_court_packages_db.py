"""AI court: work packages with the real proof log and the real ledger: what is written, read back and read in parts."""
import uuid

import pytest

from core import document_store
from core.court import ledger, prooflog

T = "pytest-courtpackages-"
NOW, END = "2026-12-21T09:00:00+00:00", "2126-12-21T09:30:00+00:00"        # the log has its own clock, so the deadline is far away
CATALOGUE = dict(fields=frozenset({"documents"}), tools=frozenset({"ledger_read"}))
TEMPLATES = {"reader": "specialist"}


def _module():
    from core.court import packages                  # imported here so that each test reports its own failure
    return packages


@pytest.fixture(autouse=True)
def clean():
    def wipe():
        conn = document_store._connect()
        try:
            conn.cursor().execute("DELETE FROM court_cases WHERE title LIKE %s", (T + "%",))
            conn.commit()
        finally:
            conn.close()
    wipe()
    yield
    wipe()


def case():
    """A case with two evidence items and two claims, each claim citing one item."""
    r = ledger.create_case(T + str(uuid.uuid4())[:6], "Was the barn red?", token_budget=5000)
    assert r["ok"], r
    cid = r["case"]["id"]
    for text in ("Page 3: the barn was red.", "Page 4: the gate was green."):
        assert ledger.add_evidence(cid, text)["ok"]
    for text, refs in (("The barn was red.", ["E1"]), ("The gate was green.", ["E2"])):
        assert ledger.add_claim(cid, text, refs, agent="a1")["ok"]
    return cid


def package(pid, **change):
    base = {"id": pid, "question": "What does %s ask?" % pid, "field": "documents", "inputs": ["E1", "E2"], "budget": 1000, "max_depth": 1, "deadline": END,
            "must_cite": True, "allowed_tools": ["ledger_read"]}
    base.update(change)
    return base


def request(pid, agent, **change):
    base = {"agent": agent, "parent": "orchestrator", "template": "reader", "package": pid, "question": "What does %s find?" % agent, "inputs": ["E1"],
            "expected": "a page number", "accept": "quote_check", "tokens": 400}
    base.update(change)
    return base


def whole(cid):
    """All records of the case, read page after page, and what the chain check says."""
    records = []
    while True:
        page = prooflog.read(cid, after=len(records), limit=3)["records"]
        if not page:
            return records, prooflog.verify(cid)
        records += page


def write(cid, answer, ok=True):
    assert answer["ok"] is ok, answer
    for entry in answer["entries"]:
        assert prooflog.append(cid, entry["kind"], entry["agent"], entry["payload"], entry["tokens"])["ok"]
    return answer["entries"]


def run(cid):
    """A full run: three packages of which two are the same, a refused spawn, a spawn, a result with claims and one without. Returns every entry."""
    P, total = _module(), ledger.get_case(cid)["case"]["token_budget"]
    evidence, claims = ledger.list_evidence(cid)["evidence"], ledger.list_claims(cid)["claims"]
    packages = [package("p1"), package("p2"), package("p3", question="WHAT does p1 ask")]
    owners = {"p1": "lead-docs", "p2": "lead-net", "p3": "lead-net"}
    now = prooflog.append(cid, "case", "clerk", {"opened": True}) and prooflog.read(cid)["records"][0]["at"]
    entries = write(cid, P.define(*whole(cid), evidence, packages, owners, case_tokens=total, now=now, **CATALOGUE))
    entries += write(cid, P.admit(*whole(cid), request("p1", "a1", tokens=1001), case_tokens=total, templates=TEMPLATES, now=now), ok=False)
    entries += write(cid, P.admit(*whole(cid), request("p1", "a1"), case_tokens=total, templates=TEMPLATES, now=now))
    entries += write(cid, P.result(*whole(cid), claims, case_tokens=total, package="p1", owner="lead-docs", claims=["C1", "C2"]))
    entries += write(cid, P.result(*whole(cid), claims, case_tokens=total, package="p2", owner="lead-net", reason="needs_evidence"))
    return entries


def test_a_full_run_written_to_the_log_gives_the_state_of_the_run_in_memory():                                      # AC-27
    P, cid = _module(), case()
    entries = run(cid)
    records, chain = whole(cid)
    assert chain["ok"] is True and chain["length"] == len(records) == len(entries) + 1
    in_memory, prev = [], prooflog.GENESIS
    for n, entry in enumerate([{"kind": "case", "agent": "clerk", "payload": {"opened": True}, "tokens": 0}] + entries, 1):
        digest = prooflog.record_digest(prev, cid, n, entry["kind"], entry["agent"], prooflog.canonical(entry["payload"]), entry["tokens"], NOW)
        in_memory.append(dict(entry, seq=n, prev=prev, digest=digest, at=NOW))
        prev = digest
    head = {"ok": True, "length": len(in_memory), "head": prev}
    from_log = P.state(records, chain, case_tokens=5000, now=NOW)
    assert from_log == P.state(in_memory, head, case_tokens=5000, now=NOW)
    assert from_log["ok"] is True and sorted(from_log["packages"]) == ["p1", "p2"] and dict(from_log["merged"]) == {"p3": "p1"}
    assert from_log["with_claims"] == ["p1"] and from_log["open"] == [] and (from_log["skipped"], from_log["ignored"]) == (0, 0)
    one = from_log["packages"]["p1"]
    assert (one["owner"], one["outcome"], one["claims"], one["tokens"], list(one["agents"])) == ("lead-docs", "claims", ["C1", "C2"], 400, ["a1"])
    assert set(one["refusals"]) == {"over_package_budget"} and from_log["packages"]["p2"]["reason"] == "needs_evidence"


def test_a_part_of_the_log_is_refused():                                                                            # AC-18
    """prooflog.read returns 200 records when nothing else is asked: a package after them would be free budget."""
    P, cid = _module(), case()
    entry = P.define([], prooflog.verify(cid), ledger.list_evidence(cid)["evidence"], [package("p1")], {"p1": "lead-docs"}, case_tokens=5000, now=NOW, **CATALOGUE)
    with document_store._connect() as conn:
        for n in range(200):
            assert prooflog.append(cid, "note", "clerk", {"i": n}, cur=conn.cursor())["ok"]
        conn.commit()
    write(cid, entry)
    part, chain = prooflog.read(cid)["records"], prooflog.verify(cid)
    assert len(part) == 200 and chain["length"] == 201
    assert P.state(part, chain, case_tokens=5000) == {"ok": False, "error": "log_not_whole"}
    full = prooflog.read(cid, limit=1000)["records"]
    assert list(P.state(full, chain, case_tokens=5000)["packages"]) == ["p1"]


def test_a_record_that_was_changed_in_the_table_stops_every_answer():                                               # AC-18
    P, cid = _module(), case()
    run(cid)
    conn = document_store._connect()
    try:
        conn.cursor().execute("UPDATE court_log SET tokens = 0 WHERE case_id = %s AND kind = 'spawn'", (cid,))
        conn.commit()
    finally:
        conn.close()
    records, chain = whole(cid)
    assert chain["error"] == "chain_broken"
    assert P.state(records, chain, case_tokens=5000) == {"ok": False, "error": "chain_not_verified"}
    assert P.admit(records, chain, request("p1", "a2"), case_tokens=5000, templates=TEMPLATES, now=NOW) == {"ok": False, "error": "chain_not_verified"}


def test_the_report_of_the_log_prints_the_stop_and_nothing_about_a_check():                                         # rule 2, D-8
    cid = case()
    run(cid)
    report = prooflog.report(cid)
    assert report["ok"] is True and report["chain_ok"] is True
    assert "over_package_budget" in report["text"] and "passed" not in report["text"].lower()
