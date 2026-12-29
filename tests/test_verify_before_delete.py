"""Verify-before-delete approval semantics under SELECT ... FOR UPDATE (PR #1654)."""
import os
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import autonomy  # noqa: E402


class _FakePendingDB:
    """Thread-safe transactional fake DB modeling READ COMMITTED SELECT ... FOR UPDATE."""

    def __init__(self):
        self._table_lock = threading.Lock()
        self._row_locks: dict[str, threading.Lock] = {}
        self.rows: dict[str, dict] = {}
        self.active_holders: dict[str, int] = {}

    def insert(self, action_id: str, action_type: str, channel: str, target: str,
               content: str, subject: str, role: str | None, expired: bool = False):
        ahash, asig = autonomy.approval_binding(
            action_id, action_type, channel, target, content, subject, role
        )
        apol = autonomy.approval_policy(action_type, target)
        with self._table_lock:
            self._row_locks.setdefault(action_id, threading.Lock())
            self.rows[action_id] = {
                "action_type": action_type,
                "channel": channel,
                "target": target,
                "content": content,
                "subject": subject,
                "role": role,
                "expired": expired,
                "action_hash": ahash,
                "action_sig": asig,
                "policy_hash": apol,
            }

    def is_locked(self, action_id: str) -> bool:
        with self._table_lock:
            return self.active_holders.get(action_id, 0) > 0

    def connect(self):
        return _FakeConn(self)


class _FakeCursor:
    def __init__(self, conn: "_FakeConn"):
        self._conn = conn
        self._result = None
        self.closed = False

    def execute(self, sql: str, params=()):
        if "FOR UPDATE" in sql and "autonomy_pending" in sql:
            action_id = params[-1]
            self._conn.acquire_row(action_id)
            with self._conn.db._table_lock:
                r = self._conn.db.rows.get(action_id)
                if r is None:
                    self._result = None
                else:
                    self._result = (
                        r["action_type"],
                        r["channel"],
                        r["target"],
                        r["content"],
                        r["subject"],
                        r["role"],
                        r["expired"],
                        r["action_hash"],
                        r["action_sig"],
                        r["policy_hash"],
                    )
        elif sql.lstrip().upper().startswith("DELETE FROM AUTONOMY_PENDING"):
            action_id = params[0]
            self._conn.staged_deletes.add(action_id)
            self._result = None
        elif sql.lstrip().upper().startswith("UPDATE AGENT_RUNS SET UPDATED_AT"):
            # P1-H-b: the claim restarts the clock of the run that waits on this action (same transaction as the delete)
            self._conn.db.__dict__.setdefault("refreshed", []).append(params[0])
            self._result = None
        elif sql.lstrip().upper().startswith("SELECT ID FROM AGENT_RUNS"):
            self._result = None          # no agent run waits on the action (#2339 run-id capture)
        elif sql.lstrip().upper().startswith("SELECT 1 FROM AGENT_RUNS"):
            self._result = None          # no cancelled run waits on the action
        elif sql.lstrip().upper().startswith("SELECT COALESCE(PARENT_ID, ID) FROM AGENT_RUNS"):
            self._result = None          # no run waits on the action: only the daily limit applies
        else:
            raise AssertionError(f"Unexpected SQL in fake DB: {sql}")

    def fetchone(self):
        return self._result

    def close(self):
        self.closed = True


class _FakeConn:
    def __init__(self, db: _FakePendingDB):
        self.db = db
        self.held_locks: dict[str, threading.Lock] = {}
        self.staged_deletes: set[str] = set()
        self.closed = False

    def cursor(self):
        return _FakeCursor(self)

    def acquire_row(self, action_id: str):
        with self.db._table_lock:
            lock = self.db._row_locks.setdefault(action_id, threading.Lock())
        if action_id not in self.held_locks:
            lock.acquire()
            self.held_locks[action_id] = lock
            with self.db._table_lock:
                self.db.active_holders[action_id] = self.db.active_holders.get(action_id, 0) + 1

    def commit(self):
        with self.db._table_lock:
            for aid in self.staged_deletes:
                self.db.rows.pop(aid, None)
            self.staged_deletes.clear()
        self._release_locks()

    def rollback(self):
        self.staged_deletes.clear()
        self._release_locks()

    def _release_locks(self):
        for aid, lock in list(self.held_locks.items()):
            with self.db._table_lock:
                self.db.active_holders[aid] = max(0, self.db.active_holders.get(aid, 0) - 1)
            lock.release()
            del self.held_locks[aid]

    def close(self):
        self._release_locks()
        self.closed = True


def _setup_world(monkeypatch, *, settings_fn=None):
    db = _FakePendingDB()
    sent, logs, learned, notified, audits = [], [], [], [], []
    base_settings = {
        "mode": "semi",
        "actions": [],
        "channels": [],
        "approval_channel": "telegram",
        "approval_target": "",
    }
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", "verify-before-delete-test-key")
    monkeypatch.delenv("SPAWN_SIGNING_KEY", raising=False)
    monkeypatch.delenv("SPAWN_SIGNING_KEY_PREVIOUS", raising=False)
    monkeypatch.setattr(autonomy, "get_connection", db.connect)
    monkeypatch.setattr(
        autonomy,
        "_settings_for_digest",
        settings_fn if settings_fn is not None else (lambda: dict(base_settings)),
    )
    monkeypatch.setattr(autonomy, "_send_via_channel", lambda ch, t, c: sent.append((ch, t, c)) or f"{ch} '{t}': sent")
    monkeypatch.setattr(autonomy, "log_autonomous_action", lambda *a, **k: logs.append((a, k)))
    monkeypatch.setattr(autonomy.employee_learning, "learn_from_owner_approval", lambda *a, **k: learned.append((a, k)))
    monkeypatch.setattr(autonomy, "_notify_agent_loop", lambda *a, **k: notified.append((a, k)))
    monkeypatch.setattr(autonomy, "_audit_event", lambda event, **f: audits.append((event, f)))
    return db, base_settings, sent, logs, notified, audits


def test_transient_settings_unreadable_preserves_row_and_skips_agent_loop_notify(monkeypatch):
    fail = True

    def read_settings():
        if fail:
            raise autonomy.SettingsUnreadable("db read timeout")
        return {
            "mode": "semi",
            "actions": [],
            "channels": [],
            "approval_channel": "telegram",
            "approval_target": "",
        }

    db, base, sent, _, notified, audits = _setup_world(monkeypatch, settings_fn=lambda: dict(base))
    db.insert("AAAA1111", "followup", "telegram", "999", "hello", "subj", "support")
    monkeypatch.setattr(autonomy, "_settings_for_digest", read_settings)

    reply = autonomy.process_approval_response("YES AAAA1111")
    assert "NOT run" in reply and "could not be read" in reply
    assert sent == []
    assert notified == []
    assert "AAAA1111" in db.rows
    assert not db.is_locked("AAAA1111")
    assert any(e == "approval_mismatch" and f["reason"] == "settings_unreadable" for e, f in audits)

    fail = False
    retry_reply = autonomy.process_approval_response("YES AAAA1111")
    assert "approved and executed" in retry_reply
    assert sent == [("telegram", "999", "hello")]
    assert "AAAA1111" not in db.rows
    assert len(notified) == 1 and notified[0][0][:2] == ("AAAA1111", True)


def test_transient_check_failed_preserves_row_and_skips_agent_loop_notify(monkeypatch):
    db, _, sent, _, notified, audits = _setup_world(monkeypatch)
    db.insert("BBBB2222", "followup", "telegram", "999", "hello", "subj", "support")

    real_digest = autonomy.policy_digest
    fail = True

    def flaky_digest(*a, **k):
        if fail:
            raise RuntimeError("transient check failure")
        return real_digest(*a, **k)

    monkeypatch.setattr(autonomy, "policy_digest", flaky_digest)

    reply = autonomy.process_approval_response("YES BBBB2222")
    assert "NOT run" in reply
    assert sent == []
    assert notified == []
    assert "BBBB2222" in db.rows
    assert any(e == "approval_mismatch" and f["reason"] == "check_failed" for e, f in audits)

    fail = False
    assert "approved and executed" in autonomy.process_approval_response("YES BBBB2222")
    assert len(sent) == 1
    assert "BBBB2222" not in db.rows


@pytest.mark.parametrize("tamper", ["field", "policy"])
def test_permanent_refusals_consume_row_and_notify_agent_loop(monkeypatch, tamper):
    db, base, sent, _, notified, audits = _setup_world(monkeypatch)
    db.insert("CCCC3333", "followup", "telegram", "999", "hello", "subj", "support")
    if tamper == "field":
        db.rows["CCCC3333"]["content"] = "tampered"
        expected_reason = "hash_mismatch"
    else:
        base["mode"] = "full"
        expected_reason = "policy_changed"

    reply = autonomy.process_approval_response("YES CCCC3333")
    assert "NOT run" in reply and expected_reason in reply
    assert sent == []
    assert "CCCC3333" not in db.rows
    assert len(notified) == 1 and notified[0][0][:2] == ("CCCC3333", False)
    assert any(e == "approval_mismatch" and f["reason"] == expected_reason for e, f in audits)
    assert "not found" in autonomy.process_approval_response("YES CCCC3333")


def test_wrong_expected_hash_preserves_row_and_skips_notify(monkeypatch):
    db, _, sent, _, notified, _ = _setup_world(monkeypatch)
    db.insert("DDDD4444", "followup", "telegram", "999", "hello", "subj", "support")
    ref = db.rows["DDDD4444"]["action_hash"]
    wrong = "0" * 12 if not ref.startswith("0" * 12) else "1" * 12

    bad_reply = autonomy.process_approval_response("YES DDDD4444", expected_hash=wrong)
    assert "was not run" in bad_reply
    assert sent == []
    assert notified == []
    assert "DDDD4444" in db.rows
    assert not db.is_locked("DDDD4444")

    good_reply = autonomy.process_approval_response("YES DDDD4444", expected_hash=ref[:12])
    assert "approved and executed" in good_reply
    assert len(sent) == 1
    assert "DDDD4444" not in db.rows


def test_live_path_uses_execute_approved_and_releases_lock_before_send(monkeypatch):
    db, _, _, _, _, _ = _setup_world(monkeypatch)
    db.insert("EEEE5555", "followup", "telegram", "999", "hello", "subj", "support")

    real_exec = autonomy._execute_approved
    exec_calls = []

    def spy_exec(*args, **kwargs):
        exec_calls.append((args, kwargs))
        return real_exec(*args, **kwargs)

    seen_inside_send = []

    def inspect_send(ch, t, c):
        seen_inside_send.append(("EEEE5555" in db.rows, db.is_locked("EEEE5555")))
        return "sent"

    monkeypatch.setattr(autonomy, "_execute_approved", spy_exec)
    monkeypatch.setattr(autonomy, "_send_via_channel", inspect_send)

    reply = autonomy.process_approval_response("YES EEEE5555")
    assert "approved and executed" in reply
    assert len(exec_calls) == 1
    assert seen_inside_send == [(False, False)]


def _race(messages):
    barrier = threading.Barrier(len(messages))
    out = [None] * len(messages)

    def worker(i, msg):
        barrier.wait()
        out[i] = autonomy.process_approval_response(msg)

    threads = [threading.Thread(target=worker, args=(i, m)) for i, m in enumerate(messages)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return out


def test_concurrent_yes_yes_executes_at_most_once(monkeypatch):
    db, _, sent, _, _, _ = _setup_world(monkeypatch)
    for _ in range(25):
        sent.clear()
        db.insert("FFFF6666", "send_slack", "slack", "ops", "concurrent-yes", "subj", "support")
        out = _race(["YES FFFF6666", "YES FFFF6666"])
        assert len(sent) == 1, out
        assert sum("approved and executed" in o for o in out) == 1
        assert sum("already processed" in o for o in out) == 1


def test_concurrent_yes_no_has_single_winner(monkeypatch):
    db, _, sent, _, _, _ = _setup_world(monkeypatch)
    for _ in range(25):
        sent.clear()
        db.insert("GGGG7777", "send_slack", "slack", "ops", "concurrent-yes-no", "subj", "support")
        out = _race(["YES GGGG7777", "NO GGGG7777"])
        assert sum("already processed" in o for o in out) == 1
        won_yes = any("approved and executed" in o for o in out)
        assert len(sent) == (1 if won_yes else 0)


def test_concurrent_transient_refusal_then_yes_retry(monkeypatch):
    base = {
        "mode": "semi",
        "actions": [],
        "channels": [],
        "approval_channel": "telegram",
        "approval_target": "",
    }
    db, _, sent, _, notified, _ = _setup_world(monkeypatch, settings_fn=lambda: dict(base))
    db.insert("HHHH8888", "followup", "telegram", "999", "hello", "subj", "support")

    first_started = threading.Event()
    calls = 0
    call_lock = threading.Lock()

    def settings_with_first_outage():
        nonlocal calls
        with call_lock:
            calls += 1
            n = calls
        if n == 1:
            first_started.set()
            time.sleep(0.05)
            raise autonomy.SettingsUnreadable("temporary outage")
        return dict(base)

    monkeypatch.setattr(autonomy, "_settings_for_digest", settings_with_first_outage)

    results = {}

    def t1():
        results["first"] = autonomy.process_approval_response("YES HHHH8888")

    def t2():
        first_started.wait()
        results["second"] = autonomy.process_approval_response("YES HHHH8888")

    th1 = threading.Thread(target=t1)
    th2 = threading.Thread(target=t2)
    th1.start()
    th2.start()
    th1.join()
    th2.join()

    assert "NOT run" in results["first"] and "could not be read" in results["first"]
    assert "approved and executed" in results["second"]
    assert len(sent) == 1
    assert len(notified) == 1 and notified[0][0][:2] == ("HHHH8888", True)
    assert "HHHH8888" not in db.rows


def test_cursor_failure_without_rollback_does_not_leak_and_closes(monkeypatch):
    closed = []

    class Boom:
        def cursor(self):
            raise RuntimeError("secret /srv/app path")

        def close(self):
            closed.append(True)

    monkeypatch.setattr(autonomy, "get_connection", lambda: Boom())
    reply = autonomy.process_approval_response("YES ABCD1234")
    assert reply == "Error processing approval; see server logs."
    assert "secret" not in reply
    assert closed == [True]


def test_autocommit_true_connection_is_switched_off_for_for_update(monkeypatch):
    db, _, sent, _, _, _ = _setup_world(monkeypatch)
    db.insert("IIII9999", "followup", "telegram", "999", "hello", "subj", "support")

    real_connect = db.connect
    seen_autocommit_during_query = []

    class AutocommitConn:
        def __init__(self):
            self._inner = real_connect()
            self.autocommit = True

        def cursor(self):
            seen_autocommit_during_query.append(self.autocommit)
            return self._inner.cursor()

        def commit(self):
            return self._inner.commit()

        def rollback(self):
            return self._inner.rollback()

        def close(self):
            return self._inner.close()

    monkeypatch.setattr(autonomy, "get_connection", lambda: AutocommitConn())
    reply = autonomy.process_approval_response("YES IIII9999")
    assert "approved and executed" in reply
    assert seen_autocommit_during_query == [False]
    assert len(sent) == 1
