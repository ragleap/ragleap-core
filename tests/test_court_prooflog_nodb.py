"""AI court: the proof log, checked without a database.

ledger._run is replaced by a fake that hands `work` an in-memory cursor, and ledger.case_file by a function that returns a prepared case
file. Like the real ledger._run, the fake keeps the rows that `work` inserted only when `work` returns an ok result and does not raise; an
exception becomes {"ok": False, "error": "database"} and its rows are dropped. The fake counts its runs, its inserts and how many times the
log rows were selected, and can run a hook after a select (a record "from another writer").

The tests are grouped by the commit they belong to: commit 1 (AC-1 to AC-10), commit 2 (AC-11 to AC-19), commit 3 (AC-20 to AC-22).
"""
import json
import re
import unicodedata
from datetime import datetime, timezone

import pytest

from core.court import ledger as L
from core.court import prooflog as G

CID = "11111111-1111-4111-8111-111111111111"
WITHHELD = "[withheld: this text uses wording the report does not print]"
FIXED_GUILT_SENTENCE = "It is not a finding about the guilt of any person."


# ---------------------------------------------------------------- the fake database

def _stamp(moment):
    return moment.astimezone(timezone.utc).isoformat()


class FakeCursor:
    def __init__(self, db):
        self.db = db
        self.pending = []
        self.result = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, sql, args=()):
        db, flat = self.db, " ".join(sql.split())
        if flat.startswith("INSERT INTO court_log"):
            db.inserts += 1
            if db.fail_insert_at == db.inserts:
                raise RuntimeError("the database went away")
            columns = [c.strip() for c in flat[flat.index("(") + 1:flat.index(")")].split(",")]
            v = dict(zip(columns, args))
            self.pending.append((v["seq"], v["prev_digest"], v["digest"], v["kind"], v["agent"], v["payload"], v["tokens"], v["created_at"]))
            self.result = None
        elif "FROM court_cases" in flat:
            self.result = [(CID, "t", "q", "", "open", 0, "", datetime.now(timezone.utc))]
        elif "FROM court_log" in flat and " DESC" in flat:
            every = db.rows + self.pending
            self.result = [(every[-1][0], every[-1][2])] if every else []
        elif "FROM court_log" in flat:
            db.selects += 1
            after = args[1]
            limit = args[2] if len(args) > 2 else None
            got = [r for r in db.rows + self.pending if r[0] > after]
            self.result = got[:limit] if limit else got
            if db.after_select:
                hook, db.after_select = db.after_select, None
                hook()
        else:
            raise AssertionError("SQL the fake does not know: " + flat)

    def fetchone(self):
        return self.result[0] if self.result else None

    def fetchall(self):
        return list(self.result or [])


class FakeDB:
    def __init__(self):
        self.rows = []                  # committed: (seq, prev_digest, digest, kind, agent, payload_text, tokens, created_at)
        self.runs = 0
        self.inserts = 0
        self.selects = 0
        self.fail_insert_at = None
        self.after_select = None
        self.file = case_file()

    def run(self, work):
        self.runs += 1
        cur = FakeCursor(self)
        try:
            result = work(cur)
        except Exception:
            return {"ok": False, "error": "database"}
        if not (isinstance(result, dict) and not result.get("ok")):
            self.rows.extend(cur.pending)
        return result

    def put(self, kind, agent="", text="{}", tokens=0):
        """Store a row directly, with a digest that fits the chain (the payload text may be anything)."""
        seq = len(self.rows) + 1
        prev = self.rows[-1][2] if self.rows else G.GENESIS
        at = datetime.now(timezone.utc)
        digest = G.record_digest(prev, CID, seq, kind, agent, text, tokens, _stamp(at))
        self.rows.append((seq, prev, digest, kind, agent, text, tokens, at))
        return seq, digest

    def record(self, kind, agent="", payload=None, tokens=0):
        return self.put(kind, agent, G.canonical(payload or {}), tokens)


def case_file(title="t", question="q", status="open", evidence=(), claims=(), verdict=None):
    return {"ok": True,
            "case": {"id": CID, "title": title, "question": question, "rules_of_proof": "", "status": status, "token_budget": 0, "created_by": "",
                     "created_at": "2026-12-15T00:00:00+00:00"},
            "evidence": list(evidence), "claims": list(claims), "verdict": verdict}


def evidence(ref="E1", source="lease", kind="document", reliability="primary_record"):
    return {"ref": ref, "kind": kind, "source": source, "sha256": "a" * 64, "reliability": reliability, "added_by": "",
            "added_at": "2026-12-15T00:00:00+00:00", "length": 10}


def claim(ref="C1", text="The flat costs 1200.", agent="adv1", status="supported", refs=("E1",)):
    return {"ref": ref, "agent": agent, "role": "advocate", "text": text, "status": status, "created_at": "2026-12-15T00:00:00+00:00",
            "evidence": list(refs)}


def table_verdict(word, summary: str | None = "", votes=None, dissent=None):
    return {"verdict": word, "summary": summary, "votes": [] if votes is None else votes, "dissent": [] if dissent is None else dissent,
            "evidence": [], "at": "2026-12-15T00:00:00+00:00"}


@pytest.fixture
def db(monkeypatch):
    fake = FakeDB()
    monkeypatch.setattr(L, "_run", fake.run)
    monkeypatch.setattr(L, "case_file", lambda _case_id: fake.file)
    return fake


def report(_db):
    r = G.report(CID)
    assert r["ok"] is True and isinstance(r["text"], str), r
    return r


def lines_of(text):
    return text.splitlines()


def log_block(text):
    """The lines that are not empty from the LOG line up to the EVIDENCE heading."""
    lines = lines_of(text)
    start = next(i for i, l in enumerate(lines) if l.startswith("LOG: "))
    end = next(i for i, l in enumerate(lines) if l.startswith("EVIDENCE"))
    return [l for l in lines[start:end] if l.strip()]


# ================================================================ commit 1: nothing raises, a gate result is written whole or not at all

# ---------------------------------------------------------------- AC-1, AC-2: replay

@pytest.mark.parametrize("kind", [["a"], {}, 5, None], ids=["list", "dict", "number", "none"])
def test_ac1_replay_counts_a_kind_that_is_not_text_as_unknown(kind):
    s = G.replay([{"kind": kind}])
    assert s["by_kind"] == {"unknown": 1} and s["records"] == 1
    assert G.replay([]) == {"records": 0, "by_kind": {}, "tokens": 0, "agents": [], "refusals": [], "checks": [], "votes": [], "verdict": None, "missing": []}


@pytest.mark.parametrize("codes,expected", [
    (5, []), (None, []), ({"a": 1}, []), ("one_code", ["one_code"]), (["a", 5, None], ["a", "5", "None"]),
    (["x" * 70] + ["y"] * 60, ["x" * 60] + ["y"] * 49),
], ids=["number", "none", "dict", "string", "mixed-list", "long-list"])
def test_ac2_replay_gives_refusal_codes_as_a_list_of_text(codes, expected):
    s = G.replay([{"seq": 1, "kind": "refusal", "payload": {"gate": "proof", "subject": "C1", "codes": codes}}])
    assert s["refusals"][0]["codes"] == expected


def test_ac2_replay_gives_a_verdict_basis_that_is_not_a_list_as_an_empty_list():
    assert G.replay([{"seq": 1, "kind": "verdict", "payload": {"verdict": "proven", "basis": 5}}])["verdict"]["basis"] == []
    assert G.replay([{"seq": 1, "kind": "verdict", "payload": {"verdict": "proven", "basis": ["C1"]}}])["verdict"]["basis"] == ["C1"]


# ---------------------------------------------------------------- AC-3, AC-4: report never raises

MALFORMED_RECORDS = (
    [("refusal codes " + repr(c), ("refusal", {"gate": "proof", "subject": "C1", "codes": c})) for c in (5, None, "abc", {"a": 1})]
    + [("vote %s %r" % (f, x), ("vote", dict({"judge": "j1", "verdict": "proven", "reason": "r"}, **{f: x})))
       for f in ("judge", "verdict", "reason") for x in (5, None, ["x"], {"a": 1})]
    + [("verdict word " + repr(x), ("verdict", {"verdict": x, "basis": ["C1"]})) for x in (5, None, ["proven"])]
    + [("verdict basis 5", ("verdict", {"verdict": "proven", "basis": 5}))]
    + [("check %s %r" % (f, x), ("check", dict({"checker": "numbers", "subject": "C1", "ok": True}, **{f: x})))
       for f in ("checker", "subject") for x in (5, None, [1])]
    + [("payload text " + repr(t), t) for t in ("not json", "5", "[1,2]", "null")]
)


def test_ac3_report_never_raises_on_a_malformed_record(monkeypatch):
    """Every case runs on a fresh fake log; the test lists every case that raised or was not ok."""
    failures = []
    for label, item in MALFORMED_RECORDS:
        fake = FakeDB()
        monkeypatch.setattr(L, "_run", fake.run)
        monkeypatch.setattr(L, "case_file", lambda _case_id, fake=fake: fake.file)
        if isinstance(item, str):
            fake.put("note", "clerk", item)
        else:
            fake.record(item[0], "agent1", item[1])
        try:
            r = G.report(CID)
        except Exception as e:                                   # noqa: BLE001 - the point is that nothing escapes
            failures.append("%s: raised %s: %s" % (label, type(e).__name__, e))
            continue
        if r.get("ok") is not True or not isinstance(r.get("text"), str):
            failures.append("%s: answered %r" % (label, r))
    assert failures == []


def test_ac3_a_refusal_whose_codes_are_one_string_shows_that_string(db):
    db.record("refusal", "adv", {"gate": "proof", "subject": "C1", "codes": "abc"})
    text = report(db)["text"]
    assert "abc" in text and "a, b, c" not in text


@pytest.mark.parametrize("codes", [5, None, {"a": 1}, []], ids=["number", "none", "dict", "empty"])
def test_ac3_a_refusal_without_usable_codes_says_so(db, codes):
    db.record("refusal", "adv", {"gate": "proof", "subject": "C1", "codes": codes})
    report(db)                                                  # a first call must not break the second
    r = report(db)
    refused = [l for l in lines_of(r["text"]) if "refused" in l and "C1" in l]
    assert len(refused) == 1 and "no codes recorded" in refused[0], refused


@pytest.mark.parametrize("field,value", [
    ("votes", 5), ("votes", "xy"), ("votes", None), ("votes", {"a": 1}),
    ("dissent", 5), ("dissent", "xy"), ("dissent", None), ("dissent", {"a": 1}),
])
def test_ac4_report_never_raises_on_a_malformed_verdict_row(db, field, value):
    """A value that is not a list is shown as one entry; None is shown as no entry. The summary is None in every case."""
    v = table_verdict("likely", summary=None)
    v[field] = value
    db.file = case_file(verdict=v)
    text = report(db)["text"]
    prefix = "vote: " if field == "votes" else "dissent: "
    shown = [l.strip() for l in lines_of(text) if l.strip().startswith(prefix)]
    assert shown == ([] if value is None else [prefix + json.dumps(value, sort_keys=True, default=str)])
    assert "No summary was written." in text


# ---------------------------------------------------------------- AC-6, AC-7, AC-8: log_gate_result

@pytest.mark.parametrize("bad", [5, "abc", {"a": 1}, True], ids=["number", "string", "dict", "bool"])
@pytest.mark.parametrize("field,ok", [("checks", True), ("violations", False)])
def test_ac6_a_gate_result_whose_list_is_not_a_list_is_refused_and_nothing_is_written(db, field, ok, bad):
    db.record("note", "clerk", {"before": 1})
    before = list(db.rows)
    assert G.log_gate_result(CID, "a", "S", {"ok": ok, field: bad}) == {"ok": False, "error": "bad_result"}
    assert db.rows == before
    # None, [] and () behave as today: one "none" check, or one refusal with the error code or "unknown"
    for empty in (None, [], ()):
        n = len(db.rows)
        assert G.log_gate_result(CID, "a", "S", {"ok": ok, field: empty}) == {"ok": True, "seqs": [n + 1]}
        payload = json.loads(db.rows[-1][5])
        if ok:
            assert db.rows[-1][3] == "check" and payload == {"checker": "none", "subject": "S", "ok": True, "detail": {}}
        else:
            assert db.rows[-1][3] == "refusal" and payload == {"gate": "proof", "subject": "S", "codes": ["unknown"]}
    assert G.log_gate_result(CID, "a", "S", {"ok": False, "violations": [], "error": "unknown_evidence"})["ok"]
    assert json.loads(db.rows[-1][5])["codes"] == ["unknown_evidence"]


@pytest.mark.parametrize("second,error", [
    ({"kind": "numbers", "x": float("nan")}, "bad_payload"),
    ({"kind": "big", "d": "x" * 30000}, "payload_too_big"),
    ({"kind": "keys", 1: "a", "b": 2}, "bad_payload"),
], ids=["nan", "too-big", "non-text-key"])
def test_ac7_a_gate_result_with_one_refused_payload_writes_nothing(db, second, error):
    result = {"ok": True, "checks": [{"kind": "quote", "found": 1}, second]}
    assert G.log_gate_result(CID, "a", "C1", result) == {"ok": False, "error": error}
    assert db.rows == [] and db.runs == 0                      # refused before any database call
    assert G.log_gate_result(CID, "a" * 101, "C1", {"ok": True, "checks": [{"kind": "quote"}, {"kind": "numbers"}]}) == {"ok": False, "error": "bad_agent"}
    assert db.rows == [] and db.runs == 0


def test_ac8_a_gate_result_is_written_in_one_transaction(db):
    result = {"ok": True, "checks": [{"kind": "quote", "found": 1}, {"kind": "numbers", "checked": 2}, {"kind": "dates", "checked": 3}]}
    assert G.log_gate_result(CID, "a", "C1", result) == {"ok": True, "seqs": [1, 2, 3]}
    assert db.runs == 1
    assert [json.loads(r[5])["checker"] for r in db.rows] == ["quote", "numbers", "dates"]
    v = G.verify(CID)
    assert v["ok"] is True and v["length"] == 3 and v["head"] == db.rows[-1][2]


def test_ac8_a_database_failure_in_the_middle_of_a_gate_result_writes_nothing(db):
    db.fail_insert_at = 2
    result = {"ok": True, "checks": [{"kind": "quote", "found": 1}, {"kind": "numbers", "checked": 2}, {"kind": "dates", "checked": 3}]}
    assert G.log_gate_result(CID, "a", "C1", result) == {"ok": False, "error": "database"}
    assert db.rows == []


# ================================================================ commit 2: the report is built from one read of the log

EXPLAIN = ("  This shows that no record in the middle was changed, removed or moved. It does not show that the last records are all there, "
           "or that the whole chain was not rewritten: for that, compare this head and length with a copy kept outside the database.")


def _warning(table, seq, log):
    return ("WARNING: THE CASE FILE TABLE AND THE LOG DISAGREE ABOUT THE RESULT. Table: %s. Log record %d: %s. The log's result is shown below."
            % (table, seq, log))


# ---------------------------------------------------------------- AC-11: one read

def test_ac11_the_report_reads_the_log_once_and_describes_the_rows_it_read(db, monkeypatch):
    _, d1 = db.record("note", "clerk", {"i": 1})
    calls = []
    monkeypatch.setattr(G, "verify", lambda *a, **_k: calls.append(a) or {"ok": True, "length": 99, "head": "f" * 64})
    db.after_select = lambda: db.record("refusal", "adv", {"gate": "proof", "subject": "C9", "codes": ["fabricated_quote"]})
    r = report(db)
    assert db.selects == 1 and calls == []
    assert len(db.rows) == 2                                    # the other writer did add its record
    assert r["length"] == 1 and r["head"] == d1
    assert "LOG: 1 records, head %s." % d1 in r["text"]
    assert "WHAT WAS REFUSED (0)" in r["text"] and "fabricated_quote" not in r["text"]


# ---------------------------------------------------------------- AC-12: the LOG line

def test_ac12_the_log_line_says_what_was_checked_and_what_was_not(db):
    db.record("note", "clerk", {"i": 1})
    _, head = db.record("note", "clerk", {"i": 2})
    text = report(db)["text"]
    assert "LOG: 2 records, head %s. The chain is consistent with itself.\n%s\n" % (head, EXPLAIN) in text
    assert "chain intact" not in text
    # the broken-chain line is unchanged
    seq, prev, digest, kind, agent, _, tokens, at = db.rows[0]
    db.rows[0] = (seq, prev, digest, kind, agent, '{"i":9}', tokens, at)
    r = report(db)
    assert "THE CHAIN IS BROKEN at record 1 (digest). Do not rely on this report." in r["text"]
    assert "consistent with itself" not in r["text"] and "chain intact" not in r["text"]
    assert r["length"] is None and r["head"] is None


# ---------------------------------------------------------------- AC-13 to AC-16: the result

def test_ac13_the_result_comes_from_the_log(db):
    db.record("note", "clerk")
    n, _ = db.record("verdict", "chief", {"verdict": "proven", "basis": ["C1"]})
    db.file = case_file(status="decided", verdict=table_verdict("proven"))
    r = report(db)
    text = r["text"]
    assert "On the evidence in this case file the result is: proven." in text
    assert "Source: log record %d, covered by the chain." % n in text
    assert "The case file table says the same." in text
    assert r["result"] == "proven" and r["result_source"] == "log" and r["mismatch"] is False


def test_ac14_a_table_that_disagrees_with_the_log_is_flagged_and_the_log_wins(db):
    db.record("note", "clerk")
    n, _ = db.record("verdict", "chief", {"verdict": "proven", "basis": ["C1"]})
    db.record("vote", "j1", {"verdict": "proven"})
    db.file = case_file(status="decided", verdict=table_verdict("not proven", summary="Not enough."))
    r = report(db)
    lines = lines_of(r["text"])
    warning = _warning("not proven", n, "proven")
    at = [i for i, l in enumerate(lines) if l.strip() == warning]
    assert len(at) == 2, at
    assert lines[at[0] - 1] == EXPLAIN and lines[at[0] - 2].startswith("LOG: ")
    assert at[1] > lines.index("RESULT")
    assert "the result is: proven." in r["text"] and "the result is: not proven" not in r["text"]
    assert r["result"] == "proven" and r["result_source"] == "log" and r["mismatch"] is True


def test_ac15_a_result_only_in_the_table_is_labelled(db):
    db.record("note", "clerk")
    db.file = case_file(status="decided", verdict=table_verdict("likely", summary="It fits."))
    r = report(db)
    assert "On the evidence in this case file the result is: likely." in r["text"]
    assert "Source: the case file table only. No verdict record is in the log, so the chain does not cover this result." in r["text"]
    assert "WARNING" not in r["text"]
    assert r["result"] == "likely" and r["result_source"] == "case_file" and r["mismatch"] is False


def test_ac15_a_result_only_in_the_log_says_the_table_holds_none(db):
    n, _ = db.record("verdict", "chief", {"verdict": "cannot decide"})
    r = report(db)
    assert "On the evidence in this case file the result is: cannot decide." in r["text"]
    assert "Source: log record %d, covered by the chain." % n in r["text"] and "The case file table holds no result." in r["text"]
    assert r["result"] == "cannot decide" and r["result_source"] == "log" and r["mismatch"] is False


def test_ac15_no_result_anywhere(db):
    db.record("note", "clerk")
    r = report(db)
    assert "No result has been recorded. The case is not decided." in r["text"]
    assert "result" in r and r["result"] is None and r["result_source"] is None


@pytest.mark.parametrize("word", ["guilty", 5, None, ""], ids=["guilty", "number", "none", "empty"])
def test_ac16_a_verdict_record_without_one_of_the_four_results_is_never_shown_as_the_result(db, word):
    db.record("note", "clerk")
    n, _ = db.record("verdict", "chief", {"verdict": word})
    db.file = case_file(status="decided", verdict=table_verdict("likely"))
    r = report(db)
    text = r["text"]
    assert "Log record %d is a verdict record that does not hold one of the four results." % n in text
    assert "On the evidence in this case file the result is: likely." in text
    assert "Source: the case file table only. No usable verdict record is in the log, so the chain does not cover this result." in text
    assert "No verdict record is in the log" not in text
    assert "guilty" not in text.lower() and "the result is: None" not in text and "the result is: 5" not in text and "the result is: ." not in text
    assert r["result"] == "likely" and r["result_source"] == "case_file" and r["mismatch"] is True


def test_ac16_of_several_verdict_records_the_last_one_is_used(db):
    db.record("verdict", "chief", {"verdict": "likely"})
    n, _ = db.record("verdict", "chief", {"verdict": "proven"})
    r = report(db)
    assert "The log holds 2 verdict records; the last one is shown." in r["text"]
    assert "the result is: proven." in r["text"] and "Source: log record %d, covered by the chain." % n in r["text"]
    assert r["result"] == "proven" and r["result_source"] == "log"


@pytest.mark.parametrize("table", ["likely", None], ids=["table-result", "no-table"])
def test_ac16_a_last_verdict_record_that_is_not_usable_is_not_said_to_be_shown(db, table):
    db.record("verdict", "chief", {"verdict": "proven"})
    n, _ = db.record("verdict", "chief", {"verdict": "banana"})
    db.file = case_file(verdict=table_verdict(table) if table else None)
    r = report(db)
    text = r["text"]
    assert "The log holds 2 verdict records; the last one does not hold one of the four results." in text
    assert "the last one is shown" not in text and "banana" not in text and "the result is: proven" not in text
    assert "Log record %d is a verdict record that does not hold one of the four results." % n in text
    assert "No verdict record is in the log" not in text
    assert ("Source: the case file table only. No usable verdict record is in the log, so the chain does not cover this result." in text) == bool(table)
    assert r["result"] == table and r["result_source"] == ("case_file" if table else None) and r["mismatch"] is True


# ---------------------------------------------------------------- a broken chain vouches for nothing (AC-13, AC-14, AC-17)

def _tamper(db, seq, payload):
    """Change the payload of a stored record and leave its digest, as someone with access to the table could."""
    row = list(db.rows[seq - 1])
    row[5] = G.canonical(payload)
    db.rows[seq - 1] = tuple(row)


@pytest.mark.parametrize("table", ["proven", "not proven", None], ids=["differs", "same", "no-table"])
def test_a_broken_chain_is_never_said_to_cover_the_result_or_the_votes(db, table):
    db.record("vote", "j1", {"judge": "j1", "verdict": "proven", "reason": "r"})
    n, _ = db.record("verdict", "chief", {"verdict": "proven"})
    _tamper(db, n, {"verdict": "not proven"})
    db.file = case_file(status="decided", verdict=table_verdict(table) if table else None)
    r = report(db)
    text = r["text"]
    assert "THE CHAIN IS BROKEN at record %d (digest). Do not rely on this report." % n in text
    # the heading of the table's votes says "not covered by the chain", which stays true; nothing else may use the words
    assert text.count("(not covered by the chain)") == 1
    assert "covered by the chain" not in text.replace("(not covered by the chain)", "")
    assert "  Source: log record %d. The chain is broken, so the log does not vouch for this record." % n in lines_of(text)
    assert "  From the log (the chain is broken):" in lines_of(text)
    assert "The log's result is shown below." not in text
    warning = ("WARNING: THE CASE FILE TABLE AND THE LOG DISAGREE ABOUT THE RESULT. Table: proven. Log record %d: not proven. "
               "The chain is broken, so neither is confirmed by the log." % n)
    assert text.count(warning) == (2 if table == "proven" else 0) and r["mismatch"] is (table == "proven")
    assert r["chain_ok"] is False and r["length"] is None and r["head"] is None
    assert r["result"] == "not proven" and r["result_source"] == "log"


def test_chain_ok_is_true_for_an_unbroken_chain(db):
    assert report(db)["chain_ok"] is True                       # an empty log
    db.record("verdict", "chief", {"verdict": "proven"})
    r = report(db)
    assert r["chain_ok"] is True and r["length"] == 1 and "The chain is broken" not in r["text"] and "the chain is broken" not in r["text"]


# ---------------------------------------------------------------- AC-17: votes

def _vote_blocks(text):
    lines = lines_of(text)
    a = next(i for i, l in enumerate(lines) if l.strip() == "From the log (covered by the chain):")
    b = next(i for i, l in enumerate(lines) if l.strip() == "From the case file table (not covered by the chain):")
    c = lines.index("RESULT")
    assert a < b < c
    return [l for l in lines[a + 1:b] if l.strip()], [l for l in lines[b + 1:c] if l.strip()]


def test_ac17_votes_come_from_the_log_and_a_differing_vote_is_marked(db):
    s1, _ = db.record("vote", "j1", {"judge": "j1", "verdict": "proven", "reason": "the lease says so"})
    s2, _ = db.record("vote", "j2", {"judge": "j2", "verdict": "likely", "reason": "one page is missing"})
    db.record("verdict", "chief", {"verdict": "proven"})
    text = report(db)["text"]
    from_log, from_table = _vote_blocks(text)
    assert len(from_log) == 2, from_log
    assert re.search(r"\b%d\b" % s1, from_log[0]) and "j1" in from_log[0] and "proven" in from_log[0] and "the lease says so" in from_log[0]
    assert "(differs from the result)" not in from_log[0]
    assert re.search(r"\b%d\b" % s2, from_log[1]) and "j2" in from_log[1] and "likely" in from_log[1] and "one page is missing" in from_log[1]
    assert " (differs from the result)" in from_log[1]
    assert [l.strip() for l in from_table] == ["no votes recorded in the case file"]


def test_ac17_table_votes_are_listed_in_their_own_block(db):
    db.file = case_file(verdict=table_verdict("likely", votes=[{"judge": "j1", "verdict": "likely"}], dissent=[{"judge": "j2", "verdict": "proven"}]))
    from_log, from_table = _vote_blocks(report(db)["text"])
    assert [l.strip() for l in from_log] == ["no vote records in the log"]
    assert [l.strip() for l in from_table] == ['vote: {"judge": "j1", "verdict": "likely"}', 'dissent: {"judge": "j2", "verdict": "proven"}']


def test_ac17_a_vote_word_that_is_not_one_of_the_four_is_not_printed(db):
    db.record("vote", "j1", {"judge": "j1", "verdict": "banana"})
    from_log, _ = _vote_blocks(report(db)["text"])
    assert len(from_log) == 1 and "a value that is not one of the four results" in from_log[0] and "banana" not in from_log[0]


# ---------------------------------------------------------------- AC-18: table data is labelled

def test_ac18_table_data_is_labelled_as_not_covered_by_the_chain(db):
    db.file = case_file(evidence=[evidence()], claims=[claim()], verdict=table_verdict("likely", summary="The lease is not in the file."))
    text = report(db)["text"]
    assert "EVIDENCE (1 items, from the case file, not covered by the log chain; the text is in the case file, the report shows its fingerprint)" in text
    assert "CLAIMS (1, from the case file, not covered by the log chain)" in text
    assert "Summary (from the case file, not covered by the log chain): The lease is not in the file." in text
