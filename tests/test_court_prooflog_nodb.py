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
