"""AI court: the proof log, a hash chain of what happened in a case, on the real database."""
import json
import threading
import uuid

import pytest

from core import document_store, tenant
from core.court import ledger as L
from core.court import proof as P
from core.court import prooflog as G

T = "pytest-courtlog-"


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
    r = L.create_case(T + name + "-" + str(uuid.uuid4())[:6], "Who painted the barn?", **kw)
    assert r["ok"], r
    return r["case"]["id"]


def filled(n=4, cid=None):
    cid = cid or case()
    for i in range(n):
        assert G.append(cid, "note", "clerk", {"i": i}, tokens=i)["ok"]
    return cid


# ---------------------------------------------------------------- the chain

def test_the_first_record_points_to_the_start_and_each_next_one_to_the_one_before():
    cid = case()
    assert G.verify(cid) == {"ok": True, "length": 0, "head": G.GENESIS}
    a = G.append(cid, "case", "clerk", {"opened": True})
    b = G.append(cid, "note", "clerk")
    c = G.append(cid, "message", "adv1", {"digest": "x" * 3}, tokens=40)
    assert (a["seq"], b["seq"], c["seq"]) == (1, 2, 3) and len({a["digest"], b["digest"], c["digest"]}) == 3
    recs = G.read(cid)["records"]
    assert [r["seq"] for r in recs] == [1, 2, 3] and recs[0]["prev"] == G.GENESIS and recs[1]["prev"] == a["digest"] and recs[2]["prev"] == b["digest"]
    assert recs[2]["agent"] == "adv1" and recs[2]["tokens"] == 40 and recs[2]["payload"] == {"digest": "xxx"} and recs[1]["payload"] == {}
    assert G.verify(cid) == {"ok": True, "length": 3, "head": c["digest"]}
    for r in recs:
        assert r["digest"] == G.record_digest(r["prev"], cid, r["seq"], r["kind"], r["agent"], G.canonical(r["payload"]), r["tokens"], r["at"])


def test_the_digest_of_a_known_record_never_changes():
    """A fixed value: a change in the format of the record (field names, order, separators, version) would break every log already written."""
    assert G.record_digest("0" * 64, "11111111-1111-4111-8111-111111111111", 1, "note", "clerk", '{"a":1}', 5, "2026-12-15T00:00:00+00:00") == "029f9fc45a250b8c1be3f9da5fd7b2461aab6570fcbda2b5e8943474faeb9129"


def test_the_digest_covers_every_field():
    base = ("0" * 64, "c", 1, "note", "a", "{}", 0, "2026-01-01T00:00:00+00:00")
    d = G.record_digest(*base)
    assert len(d) == 64 and G.record_digest(*base) == d
    for i, other in enumerate(("1" * 64, "d", 2, "check", "b", '{"x":1}', 1, "2026-01-01T00:00:01+00:00")):
        changed = list(base)
        changed[i] = other
        assert G.record_digest(*changed) != d, i


def test_a_decided_or_closed_case_still_takes_log_records():
    cid = case()
    assert L.record_verdict(cid, "cannot decide")["ok"]
    assert G.append(cid, "verdict", "chief", {"verdict": "cannot decide"})["ok"]
    cid2 = case("closed")
    assert L.close_case(cid2)["ok"] and G.append(cid2, "human", "reviewer", {"signed": True})["ok"]


def test_two_writers_at_once_get_numbers_without_gaps():
    cid = case()
    errors = []

    def work(k):
        for j in range(5):
            r = G.append(cid, "note", "w%d" % k, {"j": j})
            if not r["ok"]:
                errors.append(r)
    threads = [threading.Thread(target=work, args=(k,)) for k in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and G.verify(cid)["length"] == 40
    assert [r["seq"] for r in G.read(cid, limit=100)["records"]] == list(range(1, 41))


# ---------------------------------------------------------------- tampering

def _record_count(cid):
    return _sql("SELECT count(*) FROM court_log WHERE case_id = %s", (cid,), fetch=True)[0][0]


@pytest.mark.parametrize("sql,seq,problem", [
    ("UPDATE court_log SET payload = '{\"i\":99}' WHERE case_id = %s AND seq = 2", 2, "digest"),
    ("UPDATE court_log SET kind = 'check' WHERE case_id = %s AND seq = 3", 3, "digest"),
    ("UPDATE court_log SET agent = 'someone-else' WHERE case_id = %s AND seq = 1", 1, "digest"),
    ("UPDATE court_log SET tokens = tokens + 1 WHERE case_id = %s AND seq = 4", 4, "digest"),
    ("UPDATE court_log SET created_at = created_at + interval '1 second' WHERE case_id = %s AND seq = 2", 2, "digest"),
    ("UPDATE court_log SET digest = repeat('a', 64) WHERE case_id = %s AND seq = 2", 2, "digest"),
    ("UPDATE court_log SET prev_digest = repeat('b', 64) WHERE case_id = %s AND seq = 3", 3, "prev"),
    ("UPDATE court_log SET prev_digest = repeat('0', 64) WHERE case_id = %s AND seq = 2", 2, "prev"),
    ("DELETE FROM court_log WHERE case_id = %s AND seq = 2", 2, "gap"),
    ("DELETE FROM court_log WHERE case_id = %s AND seq = 1", 1, "gap"),
    ("UPDATE court_log SET seq = 9 WHERE case_id = %s AND seq = 3", 3, "gap"),
])
def test_a_changed_removed_or_moved_record_is_found_and_named(sql, seq, problem):
    cid = filled(4)
    assert G.verify(cid)["ok"]
    _sql(sql, (cid,))
    assert G.verify(cid) == {"ok": False, "error": "chain_broken", "seq": seq, "problem": problem}


def test_a_removed_last_record_needs_a_head_written_down_elsewhere():
    cid = filled(4)
    head, length = G.verify(cid)["head"], G.verify(cid)["length"]
    _sql("DELETE FROM court_log WHERE case_id = %s AND seq = 4", (cid,))
    assert G.verify(cid)["ok"] is True                                       # the chain alone cannot show it
    r = G.verify(cid, expected_head=head)
    assert r["ok"] is False and r["error"] == "head_mismatch" and r["head"] != head
    assert G.verify(cid, expected_length=length) == {"ok": False, "error": "length_mismatch", "length": 3, "expected": 4}
    assert G.verify(cid, expected_head=G.verify(cid)["head"], expected_length=3)["ok"] is True


def test_expected_values_are_checked_before_they_are_used():
    cid = filled(2)
    for bad in ("short", "A" * 64, "g" * 64, "a" * 65, "a" * 63, 5, ["a"], ""):
        assert G.verify(cid, expected_head=bad) == {"ok": False, "error": "bad_head"}, bad
    for bad in (-1, True, 1.5, "2"):
        assert G.verify(cid, expected_length=bad) == {"ok": False, "error": "bad_length"}, bad
    assert G.verify(cid, expected_length=0)["error"] == "length_mismatch"


def test_a_rewritten_chain_is_found_with_the_head_but_not_without_it():
    cid = filled(3)
    head = G.verify(cid)["head"]
    recs = G.read(cid)["records"]
    prev = G.GENESIS
    for r in recs:                                    # someone who controls the database changes record 2 and recomputes everything after it
        payload = '{"i":"forged"}' if r["seq"] == 2 else G.canonical(r["payload"])
        d = G.record_digest(prev, cid, r["seq"], r["kind"], r["agent"], payload, r["tokens"], r["at"])
        _sql("UPDATE court_log SET payload = %s, prev_digest = %s, digest = %s WHERE case_id = %s AND seq = %s", (payload, prev, d, cid, r["seq"]))
        prev = d
    assert G.verify(cid)["ok"] is True
    assert G.verify(cid, expected_head=head)["error"] == "head_mismatch"


# ---------------------------------------------------------------- what may be written

def test_bad_requests_are_refused_and_never_raise():
    cid = case()
    ok = lambda **kw: G.append(cid, **dict({"kind": "note"}, **kw))
    assert G.append("nope", "note") == {"ok": False, "error": "bad_id"} and G.append(None, "note") == {"ok": False, "error": "bad_id"}
    assert G.append(str(uuid.uuid4()), "note") == {"ok": False, "error": "not_found"}
    for kind in ("Note", "", None, "verdicts", 5):
        assert G.append(cid, kind) == {"ok": False, "error": "bad_kind"}, kind
    assert ok(agent="a" * 100)["ok"] and ok(agent="a" * 101) == {"ok": False, "error": "bad_agent"} and ok(agent=5) == {"ok": False, "error": "bad_agent"}
    for bad in (-1, True, 1.5, "3", None, 10_000_001):
        assert ok(tokens=bad) == {"ok": False, "error": "bad_tokens"}, bad
    assert ok(tokens=0)["ok"] and ok(tokens=10_000_000)["ok"]
    for bad in ([], "text", 5, ("a",)):
        assert ok(payload=bad) == {"ok": False, "error": "bad_payload"}, bad
    for bad in ({"x": float("nan")}, {"x": float("inf")}, {"x": {1, 2}}, {"x": object()}, {1: "a", "b": 2}):
        assert ok(payload=bad) == {"ok": False, "error": "bad_payload"}, bad


def test_the_payload_may_be_nested_a_few_levels_but_not_deeper():
    cid = case()
    ok_depth = {"a": [{"b": [{"c": [1]}]}]}          # dict, list, dict, list, dict, list = 6 levels
    assert G.append(cid, "note", payload=ok_depth)["ok"]
    for n in (G.MAX_DEPTH, G.MAX_DEPTH + 1, 5000, 200000):
        deep = {}
        for _ in range(n - 1):
            deep = {"k": [deep]} if n % 2 else {"k": deep}
        verdict = G.append(cid, "note", payload=deep)
        assert verdict == {"ok": False, "error": "bad_payload"} or n <= G.MAX_DEPTH, n
    level = {}
    for _ in range(G.MAX_DEPTH - 1):
        level = {"k": level}
    assert G.append(cid, "note", payload=level)["ok"]                    # exactly MAX_DEPTH levels is allowed
    assert G.append(cid, "note", payload={"k": level}) == {"ok": False, "error": "bad_payload"}
    assert G.append(cid, "note", payload={"k": (1, (2, (3,)))})["ok"]      # a tuple counts as a level and is written as a list
    nest = (1,)
    for _ in range(G.MAX_DEPTH):
        nest = (nest,)
    assert G.append(cid, "note", payload={"k": nest}) == {"ok": False, "error": "bad_payload"}


def test_the_payload_limit_is_exact_and_the_text_is_kept_as_hashed():
    cid = case()
    pad = len(G.canonical({"t": ""}))
    assert G.append(cid, "note", payload={"t": "x" * (G.MAX_PAYLOAD - pad)})["ok"]
    assert G.append(cid, "note", payload={"t": "x" * (G.MAX_PAYLOAD - pad + 1)}) == {"ok": False, "error": "payload_too_big"}
    cid2 = case("text")
    G.append(cid2, "note", payload={"b": 1, "a": ["\u00e9", None, True, 2.5]})
    assert _sql("SELECT payload FROM court_log WHERE case_id = %s", (cid2,), fetch=True) == [('{"a":["\\u00e9",null,true,2.5],"b":1}',)]
    assert G.read(cid2)["records"][0]["payload"] == {"a": ["\u00e9", None, True, 2.5], "b": 1} and G.verify(cid2)["ok"]


# ---------------------------------------------------------------- reading

def test_read_gives_a_page_in_order_and_refuses_a_bad_range():
    cid = filled(6)
    assert [r["seq"] for r in G.read(cid, after=2, limit=2)["records"]] == [3, 4]
    assert [r["seq"] for r in G.read(cid, after=5)["records"]] == [6] and G.read(cid, after=6)["records"] == []
    assert len(G.read(cid, limit=10**6)["records"]) == 6
    for after, limit in ((-1, 5), (True, 5), (1.5, 5), (0, 0), (0, -1), (0, True), (0, "5")):
        assert G.read(cid, after=after, limit=limit) == {"ok": False, "error": "bad_range"}, (after, limit)
    assert G.read("nope") == {"ok": False, "error": "bad_id"} and G.read(str(uuid.uuid4())) == {"ok": True, "records": []}


def test_an_unreadable_payload_is_shown_as_such_and_the_chain_says_why():
    cid = filled(2)
    _sql("UPDATE court_log SET payload = 'not json' WHERE case_id = %s AND seq = 1", (cid,))
    assert G.read(cid)["records"][0]["payload"] == {"unreadable": True}
    assert G.verify(cid)["problem"] == "digest"


def test_the_max_read_is_a_thousand():
    assert G.MAX_READ == 1000 and G.MAX_PAYLOAD == 20000 and G.MAX_AGENT == 100 and G.MAX_DEPTH == 8 and G.VERSION == 1 and G.GENESIS == "0" * 64


# ---------------------------------------------------------------- the gates, replay and the report

def test_what_the_gates_answered_goes_into_the_log():
    cid = case()
    L.add_evidence(cid, "The flat is 50 sqm and costs 1200 a month.", source="lease", reliability="primary_record")
    good = P.admit_claim(cid, "The flat costs 1200.", ["E1"], agent="adv1", role="advocate")
    assert good["ok"] and G.log_gate_result(cid, "adv1", "C1", good) == {"ok": True, "seqs": [1]}
    bad = P.admit_claim(cid, "The flat costs 9999.", ["E1"], agent="adv2", role="advocate")
    assert bad["ok"] is False and bad["error"] == "blocked"
    r = G.log_gate_result(cid, "adv2", "C2", bad)
    assert r == {"ok": True, "seqs": [2]}
    recs = G.read(cid)["records"]
    assert recs[0]["kind"] == "check" and recs[0]["payload"] == {"checker": "numbers", "subject": "C1", "ok": True, "detail": {"checked": 1}}
    assert recs[1]["kind"] == "refusal" and recs[1]["payload"]["gate"] == "proof" and recs[1]["payload"]["subject"] == "C2" and recs[1]["payload"]["codes"]
    assert G.verify(cid)["ok"]


def test_gate_results_of_every_shape_are_written_without_raising():
    cid = case()
    assert G.log_gate_result(cid, "a", "S", {"ok": True}) == {"ok": True, "seqs": [1]}
    assert G.read(cid)["records"][0]["payload"] == {"checker": "none", "subject": "S", "ok": True, "detail": {}}
    assert G.log_gate_result(cid, "a", "S", {"ok": True, "checks": [{"kind": "quote", "found": 2}, "junk", 5, {"kind": "numbers", "checked": 1}]})["seqs"] == [2, 3]
    assert G.log_gate_result(cid, "a", "S", {"ok": False, "error": "unknown_evidence"})["seqs"] == [4]
    assert G.read(cid, after=3)["records"][0]["payload"]["codes"] == ["unknown_evidence"]
    assert G.log_gate_result(cid, "a", "S", {"ok": False, "violations": [{"code": "alpha"}, "junk", {"code": "beta"}, {"code": "c" * 70}] + [{"code": "x"}] * 60})["seqs"] == [5]
    codes = G.read(cid, after=4)["records"][0]["payload"]["codes"]
    assert codes[:3] == ["alpha", "beta", "c" * 60] and len(codes) == 50 and G.read(cid, after=4)["records"][0]["payload"]["gate"] == "proof"
    assert G.log_gate_result(cid, "a", 5, {"ok": False})["seqs"] == [6] and G.read(cid, after=5)["records"][0]["payload"] == {"gate": "proof", "subject": "", "codes": ["unknown"]}
    for bad in (None, "x", 5, [], ()):
        assert G.log_gate_result(cid, "a", "S", bad) == {"ok": False, "error": "bad_result"}
    assert G.log_gate_result("nope", "a", "S", {"ok": True}) == {"ok": False, "error": "bad_id"}
    assert G.log_gate_result(cid, "a" * 200, "S", {"ok": True}) == {"ok": False, "error": "bad_agent"}


def test_replay_counts_what_happened():
    recs = [
        {"seq": 1, "kind": "case", "agent": "clerk", "tokens": 10, "payload": {}},
        {"seq": 2, "kind": "check", "agent": "adv1", "tokens": 0, "payload": {"checker": "numbers", "subject": "C1", "ok": True}},
        {"seq": 3, "kind": "check", "agent": "adv1", "tokens": 5, "payload": {"checker": "quote", "subject": "C1", "ok": False}},
        {"seq": 4, "kind": "refusal", "agent": "adv2", "tokens": 0, "payload": {"gate": "proof", "subject": "C2", "codes": ["unsupported_number"]}},
        {"seq": 5, "kind": "vote", "agent": "judge1", "tokens": 7, "payload": {"verdict": "likely", "reason": "r"}},
        {"seq": 6, "kind": "vote", "agent": "judge2", "tokens": 7, "payload": {"judge": "J2", "verdict": "not proven"}},
        {"seq": 7, "kind": "verdict", "agent": "chief", "tokens": 0, "payload": {"verdict": "cannot decide", "basis": ["C1"], "missing": ["the lease", 5]}},
        {"seq": 8, "kind": "note", "agent": "", "tokens": "bad", "payload": {"missing": "not a list"}},
    ]
    s = G.replay(recs)
    assert s["records"] == 8 and s["tokens"] == 29 and s["agents"] == ["adv1", "adv2", "chief", "clerk", "judge1", "judge2"]
    assert s["by_kind"] == {"case": 1, "check": 2, "refusal": 1, "vote": 2, "verdict": 1, "note": 1}
    assert s["checks"] == [{"seq": 2, "checker": "numbers", "subject": "C1", "ok": True}, {"seq": 3, "checker": "quote", "subject": "C1", "ok": False}]
    assert s["refusals"] == [{"seq": 4, "gate": "proof", "subject": "C2", "codes": ["unsupported_number"]}]
    assert s["votes"] == [{"seq": 5, "judge": "judge1", "verdict": "likely", "reason": "r"}, {"seq": 6, "judge": "J2", "verdict": "not proven", "reason": ""}]
    assert s["verdict"] == {"seq": 7, "verdict": "cannot decide", "basis": ["C1"]} and s["missing"] == ["the lease", "5"]
    assert G.replay([]) == {"records": 0, "by_kind": {}, "tokens": 0, "agents": [], "refusals": [], "checks": [], "votes": [], "verdict": None, "missing": []}
    for junk in (None, "x", 5, {}, [None, 5, "x", {"kind": None}]):
        assert G.replay(junk)["verdict"] is None


def _full_case():
    cid = case("report", token_budget=5000)
    L.add_evidence(cid, "The flat is 50 sqm and costs 1200 a month.", source="lease", reliability="primary_record")
    c1 = P.admit_claim(cid, "The flat\ncosts 1200.", ["E1"], agent="adv1", role="advocate")
    G.log_gate_result(cid, "adv1", "C1", c1)
    G.log_gate_result(cid, "adv2", "C2", P.admit_claim(cid, "It costs 9999.", ["E1"], agent="adv2", role="advocate"))
    G.append(cid, "note", "clerk", {"missing": ["the signed lease", "the bank statement"]}, tokens=120)
    return cid


def test_the_report_is_plain_language_and_about_the_evidence():
    cid = _full_case()
    L.record_verdict(cid, "cannot decide", "The lease is not in the file.", votes=[{"judge": "j1", "verdict": "cannot decide"}], dissent=[{"judge": "j2", "verdict": "likely"}])
    r = G.report(cid)
    assert r["ok"] and r["length"] == 3 and r["head"] == G.verify(cid)["head"]
    text = r["text"]
    for part in ("AI COURT REPORT: " + T + "report", "Question: Who painted the barn?", "Case status: decided", "LOG: 3 records, head " + r["head"] + ". The chain is consistent with itself.",
                 "EVIDENCE (1 items", "E1  document, primary_record, source: lease, sha256 ", "C1 [supported] by adv1: The flat costs 1200.  (evidence: E1)",
                 "WHAT WAS CHECKED (1 checks)", "numbers on C1: passed", "WHAT WAS REFUSED (1)", "proof refused C2:", "VOTES AND DISSENT", "vote: ", "dissent: ",
                 "On the evidence in this case file the result is: cannot decide.", "The lease is not in the file.",
                 "This describes the evidence. It is not a finding about the guilt of any person.", "WHAT IS MISSING", "  the signed lease", "  the bank statement",
                 "TOKENS USED (as logged): 120", "a research aid and not a finding of fact"):
        assert part in text, part
    assert "guilty" not in text.lower() and "\n\n\n" not in text


def test_the_report_without_a_result_or_a_log():
    cid = case("bare")
    t = G.report(cid)["text"]
    assert "LOG: 0 records, head " + G.GENESIS + ". The chain is consistent with itself." in t and "No result has been recorded. The case is not decided." in t
    assert "none recorded" in t and "nothing was refused" in t and "no votes recorded in the case file" in t
    assert "nothing was recorded as missing\n" in t and "usually means" not in t
    L.record_verdict(cid, "cannot decide")
    t2 = G.report(cid)["text"]
    assert "No summary was written." in t2 and "with a result of 'cannot decide' that usually means the list was not written down" in t2
    cid2 = case("no-summary-likely")
    L.add_evidence(cid2, "x")
    L.add_claim(cid2, "c", ["E1"])
    L.record_verdict(cid2, "likely", "It fits.", evidence_refs=["E1"])
    t3 = G.report(cid2)["text"]
    assert "the result is: likely." in t3 and "It fits." in t3 and "usually means" not in t3


def test_a_report_of_a_broken_chain_says_so_at_the_top():
    cid = _full_case()
    _sql("UPDATE court_log SET payload = '{}' WHERE case_id = %s AND seq = 3", (cid,))
    t = G.report(cid)["text"]
    assert "THE CHAIN IS BROKEN at record 3 (digest). Do not rely on this report." in t and "consistent with itself" not in t
    assert G.report(cid)["length"] is None and G.report(cid)["head"] is None


def test_the_report_refuses_what_it_cannot_report():
    assert G.report("nope") == {"ok": False, "error": "bad_id"} and G.report(None) == {"ok": False, "error": "bad_id"}
    assert G.report(str(uuid.uuid4())) == {"ok": False, "error": "not_found"}


def test_long_and_odd_text_is_kept_to_one_line_in_the_report():
    cid = case("odd")
    L.add_evidence(cid, "x", source="a\nb\tc " + "z" * 400)
    L.add_claim(cid, "line one\n\nline   two " + "w" * 400, ["E1"], agent="a\nb")
    t = G.report(cid)["text"]
    assert "source: a b c " in t and "line one line two " in t and "C1 [supported] by a b: line one" in t
    assert all(len(line) < 700 for line in t.splitlines())
    assert "w" * 282 + "  (evidence" in t and "w" * 283 not in t      # 300 characters in all, with the 18 of "line one line two "


# ---------------------------------------------------------------- tenants, erase, failure

def test_a_tenant_cannot_see_or_write_the_log_of_another(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("tlg-a"):
        cid = case("tenant-a")
        assert G.append(cid, "note", "clerk", {"secret": 1})["ok"]
        assert G.verify(cid)["length"] == 1 and len(G.read(cid)["records"]) == 1 and G.report(cid)["ok"]
    with tenant.use_tenant("tlg-b"):
        assert G.append(cid, "note", "x") == {"ok": False, "error": "not_found"}
        assert G.read(cid) == {"ok": True, "records": []} and G.verify(cid) == {"ok": True, "length": 0, "head": G.GENESIS}
        assert G.report(cid) == {"ok": False, "error": "not_found"}
        assert G.log_gate_result(cid, "x", "S", {"ok": True}) == {"ok": False, "error": "not_found"}
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert _sql("SELECT DISTINCT tenant_id FROM court_log WHERE case_id = %s", (cid,), fetch=True) == [("tlg-a",)]


def test_erasing_the_case_removes_its_log():
    cid = filled(3)
    assert _record_count(cid) == 3
    _sql("DELETE FROM court_cases WHERE id = %s", (cid,))
    assert _record_count(cid) == 0


def test_a_database_problem_is_an_answer_not_an_error(monkeypatch):
    cid = case()
    monkeypatch.setattr(L, "_connect", lambda: (_ for _ in ()).throw(RuntimeError("down")))
    for call in (lambda: G.append(cid, "note"), lambda: G.read(cid), lambda: G.verify(cid), lambda: G.report(cid), lambda: G.log_gate_result(cid, "a", "S", {"ok": True})):
        assert call() == {"ok": False, "error": "database"}


def test_the_module_is_plain_code():
    import inspect
    src = inspect.getsource(G)
    for word in ("requests", "urllib", "socket", "subprocess", "openai", "anthropic", "os.environ"):
        assert word not in src, word


def test_the_chain_checks_out_whatever_time_zone_the_database_session_uses(monkeypatch):
    cid = filled(3)
    for zone in ("Asia/Kolkata", "America/New_York", "UTC", "Pacific/Chatham"):
        monkeypatch.setenv("PGTZ", zone)
        assert G.verify(cid)["ok"] is True, zone
        assert G.report(cid)["text"].count("The chain is consistent with itself.") == 1


def test_one_read_is_capped_at_the_maximum(monkeypatch):
    cid = filled(5)
    monkeypatch.setattr(G, "MAX_READ", 3)
    assert [r["seq"] for r in G.read(cid, limit=10)["records"]] == [1, 2, 3]
    assert [r["seq"] for r in G.read(cid, after=3, limit=10)["records"]] == [4, 5]


def test_a_subject_is_kept_up_to_a_hundred_characters_and_dropped_beyond():
    cid = case()
    G.log_gate_result(cid, "a", "s" * 100, {"ok": True})
    G.log_gate_result(cid, "a", "s" * 101, {"ok": True})
    G.log_gate_result(cid, "a", 7, {"ok": True})
    assert [r["payload"]["subject"] for r in G.read(cid)["records"]] == ["s" * 100, "", ""]


def test_replay_only_counts_a_check_as_passed_when_it_says_true_and_ignores_odd_agent_names():
    recs = [{"seq": 1, "kind": "check", "agent": 5, "payload": {"checker": "c", "ok": "yes"}}, {"seq": 2, "kind": "check", "agent": "a", "payload": {"checker": "c", "ok": 1}},
            {"seq": 3, "kind": "check", "agent": ["x"], "payload": {"checker": "c", "ok": True}}]
    s = G.replay(recs)
    assert [c["ok"] for c in s["checks"]] == [False, False, True] and s["agents"] == ["a"]


def test_ac11_a_database_failure_while_reading_the_log_is_reported_as_such(monkeypatch):
    cid = filled(1)
    monkeypatch.setattr(G, "_rows", lambda *a, **k: {"ok": False, "error": "database"})
    assert G.report(cid) == {"ok": False, "error": "database"}


# ---------------------------------------------------------------- #1882 PR A, commit 1: nothing raises, a gate result is written whole or not at all

def test_ac3_a_refusal_whose_codes_are_not_a_list_does_not_break_the_report():
    cid = case()
    assert G.append(cid, "refusal", "x", {"codes": 5})["ok"]
    first, second = G.report(cid), G.report(cid)
    assert first["ok"] is True and second["ok"] is True and "no codes recorded" in second["text"]


def test_ac7_a_gate_result_with_one_refused_payload_writes_nothing():
    cid = case()
    result = {"ok": True, "checks": [{"kind": "quote", "found": 1}, {"kind": "numbers", "x": float("nan")}]}
    assert G.log_gate_result(cid, "a", "C1", result) == {"ok": False, "error": "bad_payload"}
    assert G.verify(cid) == {"ok": True, "length": 0, "head": G.GENESIS}


def test_ac8_a_gate_result_is_written_in_one_transaction(monkeypatch):
    cid = case()
    real, runs = L._run, []
    monkeypatch.setattr(L, "_run", lambda work: runs.append(1) or real(work))
    result = {"ok": True, "checks": [{"kind": "quote", "found": 1}, {"kind": "numbers", "checked": 2}, {"kind": "dates", "checked": 3}]}
    assert G.log_gate_result(cid, "a", "C1", result) == {"ok": True, "seqs": [1, 2, 3]} and len(runs) == 1
    v = G.verify(cid)
    assert v["ok"] is True and v["length"] == 3


# ---------------------------------------------------------------- #1882 PR A, commit 2: the report is built from one read of the log

def test_ac14_a_table_that_disagrees_with_the_log_is_flagged_and_the_log_wins():
    cid = case()
    assert L.record_verdict(cid, "cannot decide")["ok"]
    n = G.append(cid, "verdict", "chief", {"verdict": "cannot decide"})["seq"]
    _sql("UPDATE court_verdicts SET verdict = 'proven' WHERE case_id = %s", (cid,))
    r = G.report(cid)
    warning = ("WARNING: THE CASE FILE TABLE AND THE LOG DISAGREE ABOUT THE RESULT. Table: proven. Log record %d: cannot decide. "
               "The log's result is shown below." % n)
    assert r["ok"] and r["text"].count(warning) == 2
    assert "the result is: cannot decide." in r["text"] and "the result is: proven" not in r["text"]
    assert r["result"] == "cannot decide" and r["result_source"] == "log" and r["mismatch"] is True


# ---------------------------------------------------------------- #1882: append inside a transaction of the caller

def test_append_cur_ac13_writes_on_the_given_cursor_and_leaves_the_transaction_to_its_owner(monkeypatch):
    monkeypatch.setenv("PGOPTIONS", "-c lock_timeout=5000")                    # no endless wait if a second connection is opened after all
    cid = filled(2)
    before, real_run, real_connect, calls = G.verify(cid), L._run, L._connect, []

    def attempt(answer):
        got = []

        def work(cur):
            got.append(G.append(str(uuid.uuid4()), "note", cur=cur))
            got.append(G.append(cid, "note", "clerk", {"n": 1}, tokens=3, cur=cur))
            cur.execute("SELECT count(*) FROM court_log WHERE case_id = %s", (cid,))
            got.append((cur.fetchone()[0], _record_count(cid)))
            return answer
        with monkeypatch.context() as m:
            m.setattr(L, "_run", lambda w: calls.append("run") or real_run(w))
            m.setattr(L, "_connect", lambda: calls.append("connect") or real_connect())
            end = L._run(work)
        assert got[0] == {"ok": False, "error": "not_found"} and got[1]["ok"], got
        assert got[2] == (3, 2) and end == answer                              # there for this transaction, not for anyone else
        assert calls == ["run", "connect"]                                     # those of the owner only
        calls.clear()
        return got[1]
    assert attempt({"ok": False, "error": "stop"})["seq"] == 3
    assert G.verify(cid) == before                                             # the owner rolled back
    r = attempt({"ok": True})
    assert set(r) == {"ok", "seq", "digest"} and r["seq"] == 3 and G.verify(cid) == {"ok": True, "length": 3, "head": r["digest"]}
