"""AI court C1: the case file and the evidence ledger, on the real database."""
import ast
import hashlib
import inspect
import threading
import uuid

import pytest

from core import document_store, tenant
from core.court import ledger as L
from core.court import tokens

P = "pytest-court-"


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
    _sql("DELETE FROM court_cases WHERE title LIKE %s", (P + "%",))
    yield
    _sql("DELETE FROM court_cases WHERE title LIKE %s", (P + "%",))


def case(title="one", **kw):
    r = L.create_case(P + title, kw.pop("question", "What happened?"), **kw)
    assert r["ok"], r
    return r["case"]["id"]


# ---------------------------------------------------------------- cases

def test_create_get_and_list():
    r = L.create_case("  " + P + "a  ", "Who did it?", rules_of_proof="two independent sources", token_budget=5000, created_by="ana")
    c = r["case"]
    assert r["ok"] and c["title"] == P + "a" and c["status"] == "open" and c["token_budget"] == 5000 and c["created_by"] == "ana"
    assert c["question"] == "Who did it?" and c["rules_of_proof"] == "two independent sources" and uuid.UUID(c["id"])
    assert L.get_case(c["id"]) == {"ok": True, "case": c}
    b = case("b")
    listed = L.list_cases()["cases"]
    assert [x["id"] for x in listed][:2] == [b, c["id"]]                                  # newest first
    assert len(L.list_cases(limit=1)["cases"]) == 1 and L.list_cases(limit=0)["ok"] and L.list_cases(limit="x")["ok"]


@pytest.mark.parametrize("args,code", [
    (dict(title="", question="q"), "bad_title"), (dict(title="   ", question="q"), "bad_title"), (dict(title="t" * 201, question="q"), "bad_title"),
    (dict(title=5, question="q"), "bad_title"), (dict(title="t", question=""), "bad_question"), (dict(title="t", question="q" * 5001), "bad_question"),
    (dict(title="t", question="q", rules_of_proof="r" * 5001), "bad_rules"), (dict(title="t", question="q", token_budget=-1), "bad_budget"),
    (dict(title="t", question="q", token_budget=10_000_001), "bad_budget"), (dict(title="t", question="q", token_budget=1.5), "bad_budget"),
    (dict(title="t", question="q", token_budget=True), "bad_budget"), (dict(title="t", question="q", created_by="x" * 101), "bad_created_by"),
])
def test_bad_cases_are_refused(args, code):
    assert L.create_case(**args) == {"ok": False, "error": code}
    assert _sql("SELECT count(*) FROM court_cases WHERE title LIKE %s", (P + "%",), fetch=True) == [(0,)]


def test_a_missing_or_malformed_case_id():
    for fn in (L.get_case, L.list_evidence, L.list_claims, L.verify_integrity, L.close_case, L.case_file):
        assert fn("not-a-uuid") == {"ok": False, "error": "bad_id"} and fn(None) == {"ok": False, "error": "bad_id"}
        assert fn(str(uuid.uuid4())) == {"ok": False, "error": "not_found"}
    assert L.add_evidence(str(uuid.uuid4()), "x") == {"ok": False, "error": "not_found"}
    assert L.add_claim(str(uuid.uuid4()), "x") == {"ok": False, "error": "not_found"}
    assert L.record_verdict(str(uuid.uuid4()), "cannot decide") == {"ok": False, "error": "not_found"}


def test_the_list_is_capped_at_500():
    _sql("INSERT INTO court_cases (title, question) SELECT %s || g, 'q' FROM generate_series(1, 501) g", (P + "bulk-",))
    assert len(L.list_cases(limit=100000)["cases"]) == 500 == L.MAX_LIST
    assert len(L.list_cases(limit=7)["cases"]) == 7 and len(L.list_cases()["cases"]) == 50


# ---------------------------------------------------------------- evidence

def test_evidence_gets_numbered_ids_and_a_hash():
    cid = case()
    r1 = L.add_evidence(cid, "The red car passed at noon.", kind="record", source="police log 12", reliability="primary_record", added_by="ana")
    r2 = L.add_evidence(cid, "Second item")
    assert r1 == {"ok": True, "ref": "E1", "sha256": hashlib.sha256(b"The red car passed at noon.").hexdigest()} and r2["ref"] == "E2"
    ev = L.list_evidence(cid)["evidence"]
    assert [e["ref"] for e in ev] == ["E1", "E2"] and "content" not in ev[0]
    assert ev[0]["kind"] == "record" and ev[0]["source"] == "police log 12" and ev[0]["reliability"] == "primary_record" and ev[0]["added_by"] == "ana"
    assert ev[0]["length"] == len("The red car passed at noon.") and ev[1]["kind"] == "document" and ev[1]["reliability"] == "unknown"
    assert L.list_evidence(cid, include_content=True)["evidence"][0]["content"] == "The red car passed at noon."


def test_evidence_bounds_are_normalized_and_locators_persist_per_claim():
    cid = case()
    bounds = {"kind": "pdf", "lines_per_page": [2, 4]}
    assert L.add_evidence(cid, "Page text.", locator_bounds=bounds)["ref"] == "E1"
    assert L.evidence_bounds(cid, ["E1"]) == {"ok": True, "bounds": {"E1": bounds}}
    locator = {"kind": "pdf", "page": 2, "line": 4}
    claim = L.add_claim(cid, "The claim.", ["E1"], evidence_locators={"E1": locator})
    assert claim == {"ok": True, "ref": "C1", "status": "supported", "evidence": ["E1"]}
    assert L.list_claims(cid)["claims"][0]["evidence_locators"] == {"E1": locator}
    assert L.case_file(cid)["claims"][0]["evidence_locators"] == {"E1": locator}
    assert L.add_claim(cid, "Outside the source.", ["E1"], evidence_locators={
        "E1": {"kind": "pdf", "page": 3, "line": 1}
    }) == {"ok": False, "error": "locator_out_of_bounds", "ref": "E1"}
    assert L.add_claim(cid, "No bounds.", ["E1"], evidence_locators={
        "E1": {"kind": "image", "x": 0, "y": 0, "w": 1, "h": 1}
    }) == {"ok": False, "error": "locator_bounds_unavailable", "ref": "E1"}
    assert len(L.list_claims(cid)["claims"]) == 1


def test_bad_locator_bounds_are_refused_without_storing_evidence():
    cid = case()
    for bounds in (
        {"kind": "pdf", "lines_per_page": [1, True]},
        {"kind": "image", "width": 10},
        {"kind": "disk_image", "members": ["../escape.txt"]},
        {"kind": "video", "duration_ms": 1.5},
    ):
        assert L.add_evidence(cid, "source " + str(bounds), locator_bounds=bounds) == {
            "ok": False, "error": "bad_locator_bounds"
        }
    assert L.list_evidence(cid)["evidence"] == []


def test_the_hash_covers_the_text_as_written_including_non_ascii():
    cid = case()
    text = "Zeugenaussage: \u00fcber 3\u00a0km entfernt \u2014 \u201ezehn\u201c"
    assert L.add_evidence(cid, text)["sha256"] == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert L.list_evidence(cid, include_content=True)["evidence"][0]["content"] == text


def test_ids_are_ordered_by_number_not_by_text():
    cid = case()
    for i in range(12):
        assert L.add_evidence(cid, "item %d" % i)["ref"] == "E%d" % (i + 1)
    assert [e["ref"] for e in L.list_evidence(cid)["evidence"]] == ["E%d" % i for i in range(1, 13)]


def test_the_same_content_twice_is_refused_with_its_id_but_the_same_content_in_another_case_is_fine():
    a, b = case("a"), case("b")
    assert L.add_evidence(a, "same text")["ref"] == "E1"
    assert L.add_evidence(a, "same text") == {"ok": False, "error": "duplicate_evidence", "ref": "E1"}
    assert L.add_evidence(a, "same text ")["ref"] == "E2"                                  # a different text is a different item
    assert L.add_evidence(b, "same text")["ref"] == "E1"


@pytest.mark.parametrize("args,code", [
    (dict(content=""), "bad_content"), (dict(content="   "), "bad_content"), (dict(content=None), "bad_content"), (dict(content=5), "bad_content"),
    (dict(content="x" * 1_000_001), "bad_content"), (dict(content="x", kind="rumour"), "bad_kind"), (dict(content="x", reliability="trust me"), "bad_reliability"),
    (dict(content="x", source="s" * 501), "bad_source"), (dict(content="x", added_by="a" * 101), "bad_added_by"),
])
def test_bad_evidence_is_refused_and_nothing_is_stored(args, code):
    cid = case()
    assert L.add_evidence(cid, **args) == {"ok": False, "error": code}
    assert L.list_evidence(cid)["evidence"] == []


def test_the_largest_allowed_item_is_stored_and_every_kind_and_reliability_is_accepted():
    cid = case()
    assert L.add_evidence(cid, "x" * 1_000_000)["ok"]
    for i, kind in enumerate(L.KINDS):
        assert L.add_evidence(cid, "k%d" % i, kind=kind)["ok"]
    for i, rel in enumerate(L.RELIABILITY):
        assert L.add_evidence(cid, "r%d" % i, reliability=rel)["ok"]


def test_evidence_texts_for_the_digest_builder():
    cid = case()
    L.add_evidence(cid, "alpha text")
    L.add_evidence(cid, "beta text")
    r = L.evidence_texts(cid, ["E2", "E1", "E9"])
    assert r == {"ok": True, "texts": {"E1": "alpha text", "E2": "beta text"}}
    ctx = tokens.build_context(r["texts"], ["E2", "E1", "E9"])
    assert ctx["included"] == ["E2", "E1"] and ctx["missing"] == ["E9"] and ctx["text"].startswith("[E2] beta text")
    for bad in (["e1"], ["E01"], ["E0"], ["X1"], "E1", ["E1"] * 201, [1], None):
        assert L.evidence_texts(cid, bad) == {"ok": False, "error": "bad_refs"}
    assert L.evidence_texts("nope", ["E1"]) == {"ok": False, "error": "bad_refs"}


def test_a_change_made_in_the_database_is_found():
    cid = case()
    L.add_evidence(cid, "original one")
    L.add_evidence(cid, "original two")
    assert L.verify_integrity(cid) == {"ok": True, "intact": True, "checked": 2, "changed": []}
    _sql("UPDATE court_evidence SET content = 'altered' WHERE case_id = %s AND ref = 'E2'", (cid,))
    assert L.verify_integrity(cid) == {"ok": True, "intact": False, "checked": 2, "changed": ["E2"]}


def test_a_change_to_admitted_locator_bounds_is_found():
    cid = case()
    bounds = {"kind": "pdf", "lines_per_page": [2]}
    assert L.add_evidence(cid, "page text", locator_bounds=bounds)["ok"]
    assert L.verify_integrity(cid) == {"ok": True, "intact": True, "checked": 1, "changed": []}
    _sql("UPDATE court_evidence SET locator_bounds = %s::jsonb WHERE case_id = %s AND ref = 'E1'",
         ('{"kind":"pdf","lines_per_page":[99]}', cid))
    assert L.verify_integrity(cid) == {"ok": True, "intact": False, "checked": 1, "changed": ["E1"]}


def test_concurrent_adds_never_share_an_id():
    cid = case()
    out, lock = [], threading.Lock()

    def work(i):
        r = L.add_evidence(cid, "parallel item %d" % i)
        with lock:
            out.append(r)
    threads = [threading.Thread(target=work, args=(i,)) for i in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert all(r["ok"] for r in out) and sorted(int(r["ref"][1:]) for r in out) == list(range(1, 13))


# ---------------------------------------------------------------- claims

def test_claim_status_follows_the_evidence_rule():
    cid = case()
    L.add_evidence(cid, "doc one")
    L.add_evidence(cid, "doc two")
    a = L.add_claim(cid, "The car was red.", ["E2", "E1", "E1"], agent="adv1", role="advocate")
    b = L.add_claim(cid, "Probably a local.")
    c = L.add_claim(cid, "Assume the clock was right.", ["E1"], assumption=True)
    d = L.add_claim(cid, "An assumption with nothing behind it.", assumption=True)
    assert a == {"ok": True, "ref": "C1", "status": "supported", "evidence": ["E1", "E2"]}
    assert b == {"ok": True, "ref": "C2", "status": "unsupported", "evidence": []}
    assert c["status"] == "assumption" and c["evidence"] == ["E1"] and d["status"] == "assumption" and d["ref"] == "C4"
    claims = L.list_claims(cid)["claims"]
    assert [x["ref"] for x in claims] == ["C1", "C2", "C3", "C4"] and claims[0]["agent"] == "adv1" and claims[0]["role"] == "advocate"
    assert claims[0]["evidence"] == ["E1", "E2"] and claims[1]["evidence"] == [] and claims[2]["evidence"] == ["E1"]


def test_claims_are_listed_in_numeric_order_and_ids_of_any_length_up_to_the_limit_are_read():
    cid = case()
    for i in range(11):
        assert L.add_claim(cid, "claim %d" % i)["ref"] == "C%d" % (i + 1)
    assert [c["ref"] for c in L.list_claims(cid)["claims"]] == ["C%d" % i for i in range(1, 12)]
    assert L._ref_ok("E1234", "E") and L._ref_ok("E" + "1" * 11, "E") and not L._ref_ok("E" + "1" * 12, "E") and not L._ref_ok("E", "E") and not L._ref_ok("C1", "E")


def test_a_citation_that_does_not_exist_refuses_the_whole_claim_and_uses_no_number():
    cid = case()
    L.add_evidence(cid, "doc one")
    assert L.add_claim(cid, "Cites a ghost.", ["E1", "E7", "E8"]) == {"ok": False, "error": "unknown_evidence", "unknown": ["E7", "E8"]}
    assert L.list_claims(cid)["claims"] == []
    assert L.add_claim(cid, "Fine.", ["E1"])["ref"] == "C1"                                # the refused claim did not use up C1


def test_a_claim_cannot_cite_evidence_of_another_case():
    a, b = case("a"), case("b")
    L.add_evidence(b, "belongs to b")
    assert L.add_claim(a, "Borrowed proof.", ["E1"]) == {"ok": False, "error": "unknown_evidence", "unknown": ["E1"]}
    assert _sql("SELECT count(*) FROM court_claim_evidence", fetch=True)[0][0] == 0


@pytest.mark.parametrize("args,code", [
    (dict(text=""), "bad_claim"), (dict(text="  "), "bad_claim"), (dict(text="x" * 5001), "bad_claim"), (dict(text=None), "bad_claim"),
    (dict(text="t", evidence_refs=["e1"]), "bad_refs"), (dict(text="t", evidence_refs=["E01"]), "bad_refs"), (dict(text="t", evidence_refs="E1"), "bad_refs"),
    (dict(text="t", evidence_refs=[1]), "bad_refs"), (dict(text="t", evidence_refs=["E%d" % i for i in range(201)]), "bad_refs"),
    (dict(text="t", assumption="yes"), "bad_assumption"), (dict(text="t", agent="a" * 101), "bad_agent"), (dict(text="t", role="r" * 101), "bad_role"),
])
def test_bad_claims_are_refused(args, code):
    cid = case()
    assert L.add_claim(cid, **args) == {"ok": False, "error": code}
    assert L.list_claims(cid)["claims"] == []


# ---------------------------------------------------------------- verdicts

def _ready():
    cid = case()
    L.add_evidence(cid, "doc one")
    return cid


def test_proven_and_likely_need_a_supported_claim_and_existing_evidence():
    for verdict in ("proven", "likely"):
        cid = _ready()
        assert L.record_verdict(cid, verdict, evidence_refs=["E1"]) == {"ok": False, "error": "verdict_needs_evidence"}              # no claim at all
        L.add_claim(cid, "no proof", [])
        L.add_claim(cid, "just assumed", ["E1"], assumption=True)
        assert L.record_verdict(cid, verdict, evidence_refs=["E1"]) == {"ok": False, "error": "verdict_needs_evidence"}              # only unsupported and assumed
        L.add_claim(cid, "shown by doc one", ["E1"])
        assert L.record_verdict(cid, verdict) == {"ok": False, "error": "verdict_needs_evidence"}                                    # no evidence cited
        assert L.record_verdict(cid, verdict, evidence_refs=["E5"]) == {"ok": False, "error": "unknown_evidence"}
        assert L.get_case(cid)["case"]["status"] == "open"
        r = L.record_verdict(cid, verdict, summary="Doc one shows it.", votes=[{"judge": "j1", "verdict": verdict}], dissent=["j3"], evidence_refs=["E1", "E1"])
        assert r == {"ok": True, "verdict": verdict, "evidence": ["E1"]} and L.get_case(cid)["case"]["status"] == "decided"


def test_every_cited_evidence_id_of_a_verdict_must_exist_not_just_one():
    cid = _ready()
    L.add_claim(cid, "shown", ["E1"])
    assert L.record_verdict(cid, "likely", evidence_refs=["E1", "E5"]) == {"ok": False, "error": "unknown_evidence"}
    assert L.record_verdict(cid, "not proven", evidence_refs=["E5"]) == {"ok": False, "error": "unknown_evidence"}
    assert L.get_case(cid)["case"]["status"] == "open"


def test_not_proven_and_cannot_decide_need_no_evidence():
    for verdict in ("not proven", "cannot decide"):
        cid = case()
        assert L.record_verdict(cid, verdict, summary="Nothing to go on.") == {"ok": True, "verdict": verdict, "evidence": []}
        assert L.get_case(cid)["case"]["status"] == "decided"


@pytest.mark.parametrize("args,code", [
    (dict(verdict="guilty"), "bad_verdict"), (dict(verdict=None), "bad_verdict"), (dict(verdict="cannot decide", summary="s" * 5001), "bad_summary"),
    (dict(verdict="cannot decide", votes="x"), "bad_votes"), (dict(verdict="cannot decide", dissent=[object()]), "bad_votes"),
    (dict(verdict="cannot decide", votes=[1] * 201), "bad_votes"), (dict(verdict="cannot decide", evidence_refs=["x"]), "bad_refs"),
])
def test_bad_verdicts_are_refused(args, code):
    cid = case()
    assert L.record_verdict(cid, **args) == {"ok": False, "error": code}
    assert L.get_case(cid)["case"]["status"] == "open"


def test_a_decided_or_closed_case_is_frozen():
    cid = _ready()
    L.add_claim(cid, "shown", ["E1"])
    assert L.record_verdict(cid, "likely", evidence_refs=["E1"])["ok"]
    frozen = {"ok": False, "error": "case_not_open", "status": "decided"}
    assert L.add_evidence(cid, "late") == frozen and L.add_claim(cid, "late") == frozen and L.record_verdict(cid, "cannot decide") == frozen and L.close_case(cid) == frozen
    assert len(L.list_evidence(cid)["evidence"]) == 1 and len(L.list_claims(cid)["claims"]) == 1
    other = case("closed")
    assert L.close_case(other) == {"ok": True, "status": "closed"}
    closed = {"ok": False, "error": "case_not_open", "status": "closed"}
    assert L.add_evidence(other, "late") == closed and L.add_claim(other, "late") == closed and L.record_verdict(other, "cannot decide") == closed and L.close_case(other) == closed


# #1882: after_write, a step of the caller inside the transaction of the verdict

@pytest.mark.parametrize("answer", [{"ok": True, "more": 1}, None], ids=["ok", "none"])
def test_after_write_ac14_runs_once_after_both_writes_and_adds_nothing_to_the_answer(answer):
    cid, seen = case(), []

    def step(cur):
        cur.execute("SELECT status, (SELECT count(*) FROM court_verdicts WHERE case_id = c.id) FROM court_cases c WHERE id = %s", (cid,))
        seen.append(cur.fetchone())
        return answer
    assert L.record_verdict(cid, "cannot decide", after_write=step) == {"ok": True, "verdict": "cannot decide", "evidence": []}
    assert seen == [("decided", 1)] and L.get_case(cid)["case"]["status"] == "decided"


@pytest.mark.parametrize("raises,expected", [(False, {"ok": False, "error": "x", "more": 1}), (True, {"ok": False, "error": "database"})], ids=["refuses", "raises"])
def test_after_write_ac14_a_step_that_fails_takes_the_verdict_back(raises, expected):
    cid = case()

    def step(_cur):
        if raises:
            raise RuntimeError("password=hunter2")
        return {"ok": False, "error": "x", "more": 1}
    assert L.record_verdict(cid, "cannot decide", after_write=step) == expected
    f = L.case_file(cid)
    assert f["case"]["status"] == "open" and f["verdict"] is None


def test_after_write_ac14_is_not_called_when_the_ledger_refuses():
    cid, calls = _ready(), []
    for args, error in ((dict(verdict="likely", evidence_refs=["E1"]), "verdict_needs_evidence"), (dict(verdict="not proven", evidence_refs=["E5"]), "unknown_evidence"),
                        (dict(verdict="not proven", summary="s" * 5001), "bad_summary")):
        assert L.record_verdict(cid, after_write=calls.append, **args) == {"ok": False, "error": error}
    assert L.close_case(cid)["ok"]
    assert L.record_verdict(cid, "not proven", after_write=calls.append)["error"] == "case_not_open"
    assert calls == []


def test_after_write_ac14_is_keyword_only_and_the_ledger_itself_knows_no_log():
    p = inspect.signature(L.record_verdict).parameters.get("after_write")
    assert p is not None and p.kind is p.KEYWORD_ONLY and p.default is None
    cid = case()
    assert L.record_verdict(cid, "cannot decide")["ok"]
    assert _sql("SELECT count(*) FROM court_log WHERE case_id = %s", (cid,), fetch=True) == [(0,)]
    imports = [n for n in ast.walk(ast.parse(inspect.getsource(L))) if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = [getattr(n, "module", None) or "" for n in imports] + [a.name for n in imports for a in n.names]
    assert not [n for n in names if "prooflog" in n]                                          # prooflog imports the ledger, not the other way round


def test_the_case_file_has_everything_a_report_needs():
    cid = _ready()
    L.add_claim(cid, "shown", ["E1"], agent="adv1", role="advocate")
    L.record_verdict(cid, "likely", summary="Likely.", votes=[{"judge": "j1", "verdict": "likely"}], dissent=["j2"], evidence_refs=["E1"])
    f = L.case_file(cid)
    assert f["ok"] and f["case"]["status"] == "decided" and [e["ref"] for e in f["evidence"]] == ["E1"] and "content" not in f["evidence"][0]
    assert f["claims"][0]["evidence"] == ["E1"] and f["verdict"]["verdict"] == "likely" and f["verdict"]["votes"] == [{"judge": "j1", "verdict": "likely"}]
    assert f["verdict"]["dissent"] == ["j2"] and f["verdict"]["evidence"] == ["E1"] and f["verdict"]["summary"] == "Likely."
    assert L.case_file(case("empty"))["verdict"] is None


# ---------------------------------------------------------------- tenants

def test_a_tenant_cannot_see_or_change_the_case_file_of_another(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("tcl-a"):
        cid = case("tenant-a")
        L.add_evidence(cid, "a secret")
        L.add_claim(cid, "a claim", ["E1"])
        assert L.get_case(cid)["ok"] and len(L.list_cases()["cases"]) >= 1
    with tenant.use_tenant("tcl-b"):
        assert [c for c in L.list_cases()["cases"] if c["title"] == P + "tenant-a"] == []
        for call in (lambda: L.get_case(cid), lambda: L.list_evidence(cid), lambda: L.list_claims(cid), lambda: L.verify_integrity(cid), lambda: L.case_file(cid),
                     lambda: L.close_case(cid), lambda: L.add_evidence(cid, "intrusion"), lambda: L.add_claim(cid, "intrusion"),
                     lambda: L.record_verdict(cid, "cannot decide")):
            assert call() == {"ok": False, "error": "not_found"}
        assert L.evidence_texts(cid, ["E1"]) == {"ok": True, "texts": {}}
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    with tenant.use_tenant("tcl-a"):
        pass
    assert _sql("SELECT tenant_id FROM court_cases WHERE id = %s", (cid,), fetch=True) == [("tcl-a",)]
    for table in ("court_evidence", "court_claims", "court_claim_evidence"):
        assert set(_sql("SELECT tenant_id FROM %s WHERE tenant_id <> 'tcl-a' AND tenant_id <> 'default'" % table, fetch=True)) == set()


def test_rows_are_stamped_with_the_tenant_of_the_connection(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("tcl-c"):
        cid = case("stamp")
        L.add_evidence(cid, "x")
        L.add_claim(cid, "c", ["E1"])
        L.record_verdict(cid, "likely", evidence_refs=["E1"])
    for table in ("court_cases", "court_evidence", "court_claims", "court_claim_evidence", "court_verdicts"):
        assert _sql("SELECT DISTINCT tenant_id FROM %s WHERE tenant_id = 'tcl-c'" % table, fetch=True) == [("tcl-c",)], table


# ---------------------------------------------------------------- failure and the module itself

def test_a_database_problem_is_reported_without_its_message(monkeypatch):
    def boom():
        raise RuntimeError("password=hunter2 host=db")
    monkeypatch.setattr(L, "_connect", boom)
    for r in (L.create_case("t", "q"), L.get_case(str(uuid.uuid4())), L.list_cases(), L.add_evidence(str(uuid.uuid4()), "x")):
        assert r == {"ok": False, "error": "database"}


def test_a_statement_that_fails_rolls_everything_back(monkeypatch):
    cid = _ready()
    real = L._run

    def failing(work):
        def wrapped(cur):
            res = work(cur)
            raise RuntimeError("after the insert")
        return real(wrapped)
    monkeypatch.setattr(L, "_run", failing)
    assert L.add_claim(cid, "will not stay", ["E1"]) == {"ok": False, "error": "database"}
    monkeypatch.setattr(L, "_run", real)
    assert L.list_claims(cid)["claims"] == [] and _sql("SELECT count(*) FROM court_claim_evidence", fetch=True)[0][0] == 0


def test_the_module_never_updates_or_deletes_evidence_or_claims():
    import inspect
    src = inspect.getsource(L)
    for token in ("UPDATE court_evidence", "DELETE FROM court_evidence", "UPDATE court_claims", "DELETE FROM court_claims", "UPDATE court_claim_evidence",
                  "DELETE FROM court_claim_evidence", "DELETE FROM court_cases", "DELETE FROM court_verdicts", "UPDATE court_verdicts", "ev" + "al(", "ex" + "ec("):
        assert token not in src, token
    assert src.count("UPDATE court_cases") == 2                                                # closing a case and recording its verdict; nothing else changes a row
