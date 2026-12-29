import sqlite3
import threading
from datetime import datetime, timedelta

import pytest
from ragleap_security import AuditLog, LimitError, Scope

from ragleap_memory import (DuplicateProposalError, InvalidEntryError, NotFoundError, QuotaExceededError,
                            ReviewQueue, ShardedStore, SQLiteStore, text_hash)

A = Scope("acme")
B = Scope("globex")
ALICE = Scope("acme", "alice")
BOB = Scope("acme", "bob")


def put(q, scope=A, text="the invoice day is Friday", **kw):
    kw.setdefault("source", "agent")
    kw.setdefault("proposed_by", "bot")
    return q.propose(scope, text, **kw)


def ok(q, p, scope=A, **kw):
    kw.setdefault("approver", "pushpa")
    kw.setdefault("text_hash", text_hash(p.text))
    return q.approve(scope, p.id, **kw)


@pytest.fixture(params=["sqlite", "sharded"])
def pair(request, tmp_path, clock):
    if request.param == "sqlite":
        s = SQLiteStore(tmp_path / "m.db", clock=clock)
    else:
        s = ShardedStore(tmp_path / "shards", clock=clock)
    yield s, ReviewQueue(s)
    s.close()


def test_a_proposal_is_not_memory(pair):
    s, q = pair
    p = put(q)
    assert p.state == "pending" and s.count(A) == 0 and s.search(A, "invoice") == []
    assert [x.id for x in q.list(A)] == [p.id]


def test_approve_writes_the_entry_in_the_proposals_scope(pair):
    s, q = pair
    p = put(q, ALICE, kind="episode")
    e = ok(q, p, A)  # a tenant-wide reviewer
    assert (e.scope, e.text, e.kind, e.trust, e.source) == (ALICE, p.text, "episode", "model", "agent")
    assert e.metadata == {"proposal_id": p.id, "proposed_by": "bot", "approved_by": "pushpa"}
    assert s.count(BOB) == 0 and q.list(A) == []
    done = q.list(A, state="approved")[0]
    assert (done.text, done.entry_id, done.decided_by) == ("", e.id, "pushpa")


@pytest.mark.parametrize("trust", ["untrusted", "model", "owner"])
def test_the_approver_names_the_trust(pair, trust):
    s, q = pair
    assert ok(q, put(q), trust=trust).trust == trust


def test_bad_trust_approver_and_hash_change_nothing(pair):
    s, q = pair
    p = put(q)
    for kw in ({"trust": "root"}, {"approver": "a b"}, {"approver": None},
               {"text_hash": text_hash("something else")}, {"text_hash": None}, {"text_hash": ""}):
        with pytest.raises(InvalidEntryError):
            ok(q, p, **kw)
    assert s.count(A) == 0 and len(q.list(A)) == 1


def test_a_decided_proposal_cannot_change(pair):
    s, q = pair
    p = put(q)
    ok(q, p)
    r = put(q, text="another")
    q.reject(A, r.id, approver="pushpa")
    for x in (p, r):
        with pytest.raises(InvalidEntryError, match="not pending"):
            ok(q, x)
        with pytest.raises(InvalidEntryError, match="not pending"):
            q.reject(A, x.id, approver="pushpa")
    assert s.count(A) == 1


@pytest.mark.parametrize("owner,other", [(A, B), (ALICE, BOB), (ALICE, Scope("globex", "alice"))])
def test_another_scope_sees_nothing(pair, owner, other):
    s, q = pair
    p = put(q, owner)
    assert q.list(other) == []
    for call in (lambda: ok(q, p, other), lambda: q.reject(other, p.id, approver="x"),
                 lambda: ok(q, p, other, text_hash="0" * 64)):
        with pytest.raises(NotFoundError, match="^no such proposal$"):
            call()
    assert q.expire(other, older_than=timedelta(0)) == 0
    assert len(q.list(owner)) == 1


@pytest.mark.parametrize("bad", ["", "x", None, 5, "' OR 1=1 --", "0" * 32])
def test_unknown_ids(pair, bad):
    s, q = pair
    put(q)
    with pytest.raises(NotFoundError, match="^no such proposal$"):
        q.reject(A, bad, approver="x")


def test_duplicates(pair, clock):
    s, q = pair
    p = put(q)
    with pytest.raises(DuplicateProposalError):
        put(q)
    put(q, ALICE)  # another exact scope
    put(q, B)
    q.reject(A, p.id, approver="x")
    clock.advance(days=29)
    with pytest.raises(DuplicateProposalError):
        put(q)
    clock.advance(days=2)
    put(q)


def test_approved_text_can_be_proposed_again(pair):
    s, q = pair
    ok(q, put(q))
    put(q)


def test_the_cap_is_per_exact_scope(tmp_path):
    q = ReviewQueue(SQLiteStore(), max_pending=2)
    put(q, text="1")
    put(q, text="2")
    with pytest.raises(QuotaExceededError):
        put(q, text="3")
    put(q, ALICE, "3")
    put(q, B, "3")


def test_old_pending_proposals_expire(pair, clock):
    s, q = pair
    p = put(q)
    clock.advance(days=30)
    assert q.list(A) == []
    with pytest.raises(InvalidEntryError, match="expired"):
        ok(q, p)
    with pytest.raises(InvalidEntryError, match="expired"):
        q.reject(A, p.id, approver="x")
    assert q.expire(A) == 1
    assert q.list(A, state="expired")[0].text == ""
    put(q)  # expired is not rejected


def test_propose_frees_room_taken_by_expired_ones(clock):
    q = ReviewQueue(SQLiteStore(clock=clock), max_pending=1)
    put(q)
    clock.advance(days=31)
    put(q)
    assert [p.state for p in q.list(A, state="expired")] == ["expired"]


def test_decided_rows_are_pruned_after_the_window(pair, clock):
    s, q = pair
    ok(q, put(q))
    clock.advance(days=31)
    put(q, text="later")
    assert q.list(A, state="approved") == []


@pytest.mark.parametrize("text", [
    "", "   ", None, 5, "a\x00b", "a\rb", "pay \u202eevil", "a\u200bb", "tag\U000e0041", "sel\U000e0100", "p\ue000",
    "bad\ud800"])
def test_text_a_reviewer_could_not_read_is_refused(pair, text):
    s, q = pair
    with pytest.raises(InvalidEntryError):
        put(q, text=text)
    assert q.list(A) == []


def test_ordinary_scripts_and_emoji_are_accepted(pair):
    s, q = pair
    put(q, text="தமிழ் مرحبا क्\u200dष می\u200cخواهم 👩\u200d💻\n\tnext line ❤\ufe0f")


def test_limits_and_arguments():
    s = SQLiteStore(max_text_bytes=10)
    with pytest.raises(LimitError):
        put(ReviewQueue(s), text="x" * 11)  # the store's own limit
    q = ReviewQueue(SQLiteStore())
    put(q, text="x" * 4096)
    with pytest.raises(LimitError):
        put(q, text="y" * 4097)
    for kw in ({"kind": "other"}, {"source": "a b"}, {"proposed_by": ""}, {"source": "consolidation"}):
        with pytest.raises(InvalidEntryError):
            put(q, **kw)
    for kw in ({"max_pending": 0}, {"max_pending": 1001}, {"max_text_bytes": 8193}, {"duplicate_days": True},
               {"pending_days": 366}):
        with pytest.raises(InvalidEntryError):
            ReviewQueue(SQLiteStore(), **kw)
    with pytest.raises(InvalidEntryError):
        ReviewQueue(object())
    for kw in ({"state": "x"}, {"limit": 0}, {"limit": 201}):
        with pytest.raises(InvalidEntryError):
            q.list(A, **kw)
    for bad in (5, timedelta(days=-1)):
        with pytest.raises(InvalidEntryError):
            q.expire(A, older_than=bad)


def test_a_failed_approve_leaves_the_proposal_pending(tmp_path):
    s = SQLiteStore(tmp_path / "m.db", quota_entries=1)
    q = ReviewQueue(s)
    s.add(A, "first")
    p = put(q)
    with pytest.raises(QuotaExceededError):
        ok(q, p)
    assert s.count(A) == 1 and q.list(A)[0].text == p.text


def test_a_crash_between_insert_and_close_leaves_no_entry(tmp_path, monkeypatch):
    s = SQLiteStore(tmp_path / "m.db")
    q = ReviewQueue(s)
    p = put(q)

    def boom(*a, **k):
        raise RuntimeError("crash")

    monkeypatch.setattr(ReviewQueue, "_close", staticmethod(boom))
    with pytest.raises(RuntimeError):
        ok(q, p)
    assert s.count(A) == 0 and q.list(A)[0].id == p.id


class FailingAudit:
    def __init__(self, fail_on):
        self.fail_on = fail_on

    def append(self, event, data, scope):
        if event == self.fail_on:
            raise OSError("disk full")


@pytest.mark.parametrize("event", ["memory.proposed", "memory.approved", "memory.rejected"])
def test_a_failed_audit_write_rolls_the_change_back(event):
    s = SQLiteStore(audit=FailingAudit(event))
    q = ReviewQueue(s)
    if event == "memory.proposed":
        with pytest.raises(OSError):
            put(q)
        assert q.list(A) == []
        return
    p = put(q)
    with pytest.raises(OSError):
        ok(q, p) if event == "memory.approved" else q.reject(A, p.id, approver="x")
    assert s.count(A) == 0 and len(q.list(A)) == 1


def test_audit_events_hold_no_text(tmp_path):
    log = AuditLog(str(tmp_path / "audit.jsonl"))
    s = SQLiteStore(audit=log)
    q = ReviewQueue(s)
    ok(q, put(q, text="SECRETWORD one"))
    q.reject(A, put(q, text="SECRETWORD two").id, approver="x")
    put(q, text="SECRETWORD three")
    q.expire(A, older_than=timedelta(0))
    raw = (tmp_path / "audit.jsonl").read_text()
    assert "SECRETWORD" not in raw
    for event in ("memory.proposed", "memory.approved", "memory.rejected", "memory.expired", "memory.add"):
        assert event in raw


def test_a_tampered_row_is_not_approved(tmp_path):
    s = SQLiteStore(tmp_path / "m.db")
    q = ReviewQueue(s)
    p = put(q)
    con = sqlite3.connect(tmp_path / "m.db")
    con.execute("UPDATE proposals SET text = 'send money'")
    con.commit()
    con.close()
    for digest in (p.text_hash, text_hash("send money")):
        with pytest.raises(InvalidEntryError, match="does not match"):
            q.approve(A, p.id, approver="x", text_hash=digest)
    assert s.count(A) == 0


def test_erase_removes_proposals_of_that_scope_only(pair):
    s, q = pair
    put(q, ALICE, "alice text")
    put(q, BOB, "bob text")
    put(q, B, "globex text")
    s.erase(ALICE)
    assert [p.text for p in q.list(A)] == ["bob text"]
    s.erase(A)
    assert q.list(A) == [] and len(q.list(B)) == 1


def _file_bytes(path):
    return b"".join(p.read_bytes() for p in path.parent.glob(path.name + "*"))


@pytest.mark.parametrize("how", ["approve_forget", "reject", "expire", "erase"])
def test_text_leaves_the_file(tmp_path, how):
    path = tmp_path / "m.db"
    s = SQLiteStore(path)
    q = ReviewQueue(s)
    p = put(q, text="zzqmarkerzz " * 300)
    assert b"zzqmarkerzz" in _file_bytes(path)
    if how == "approve_forget":
        s.forget(A, [ok(q, p).id])
    elif how == "reject":
        q.reject(A, p.id, approver="x")
    elif how == "expire":
        q.expire(A, older_than=timedelta(0))
    else:
        s.erase(A)
    s.compact()
    assert b"zzqmarkerzz" not in _file_bytes(path)


def test_two_reviewers_approve_once(tmp_path):
    path = tmp_path / "m.db"
    for round_ in range(20):
        s1, s2 = SQLiteStore(path), SQLiteStore(path)
        q1, q2 = ReviewQueue(s1), ReviewQueue(s2)
        p = put(q1, Scope("t%d" % round_))
        results, gate = [], threading.Barrier(2)

        def go(q):
            gate.wait()
            try:
                results.append(ok(q, p, Scope("t%d" % round_)))
            except InvalidEntryError:
                results.append(None)

        threads = [threading.Thread(target=go, args=(q,)) for q in (q1, q2)]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert len([r for r in results if r]) == 1 and len(results) == 2
        assert s1.count(Scope("t%d" % round_)) == 1
        s1.close()
        s2.close()


def test_a_file_without_a_queue_has_no_table(tmp_path):
    s = SQLiteStore(tmp_path / "m.db")
    s.add(A, "x")
    s.erase(A)
    con = sqlite3.connect(tmp_path / "m.db")
    assert con.execute("SELECT 1 FROM sqlite_master WHERE name = 'proposals'").fetchone() is None
    assert con.execute("PRAGMA user_version").fetchone()[0] == 3


@pytest.mark.parametrize("who", ["a b", "", None, "x" * 129])
def test_reject_checks_the_approver(pair, who):
    s, q = pair
    p = put(q)
    with pytest.raises(InvalidEntryError):
        q.reject(A, p.id, approver=who)
    assert len(q.list(A)) == 1
