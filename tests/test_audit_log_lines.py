"""Structured audit log lines: one JSON line per agent-audit event, content only as a sha256."""
import hashlib
import json
import logging

from core import audit, autonomy
from core.failure_warnings import FailureWarnings

BODY = "send the invoice to the customer"
BODY_SHA = hashlib.sha256(BODY.encode()).hexdigest()


class FakeCur:
    def execute(self, *a, **k): pass
    def fetchone(self): return ("stored",)
    def close(self): pass


class FakeConn:
    def cursor(self): return FakeCur()
    def commit(self): pass
    def close(self): pass


def _lines(caplog):
    out = []
    for r in caplog.records:
        if r.name == "ragleap.audit":
            out.append(json.loads(r.getMessage().split("AUDIT ", 1)[1]))
    return out


def test_emit_writes_hash_and_never_the_text(caplog):
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    audit.emit("action_proposed", content=BODY, action_id="AB12CD34", role="sales")
    text = " ".join(r.getMessage() for r in caplog.records)
    assert BODY not in text
    (line,) = _lines(caplog)
    assert line["content_sha256"] == BODY_SHA and line["action_id"] == "AB12CD34"
    assert line["audit"] == "action_proposed" and line["ts"].endswith("Z")


def test_emit_can_be_turned_off_and_never_raises(caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    monkeypatch.setenv("AUDIT_LOG_LINES", "false")
    audit.emit("x", content=BODY)
    assert _lines(caplog) == []
    monkeypatch.delenv("AUDIT_LOG_LINES")
    audit.emit("x", content=object(), weird=object(), n=3, none=None, empty="")
    (line,) = _lines(caplog)
    assert line["n"] == 3 and "none" not in line and "empty" not in line


def test_execution_and_rejection_lines_carry_the_approver(caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="ragleap.audit")

    monkeypatch.setattr(autonomy, "get_connection", lambda: FakeConn())
    who = {"name": "Asha", "role": "owner", "kind": "personal_key", "user_id": "u1"}
    autonomy.log_autonomous_action("send_email", "email", "a@b.c", BODY, "sent", approved=True, role="sales",
                                   decided_by=who, action_id="AB12CD34")
    autonomy.log_autonomous_action("send_email", "email", "a@b.c", BODY, "REJECTED by owner", approved=False,
                                   decided_by=who, action_id="EF56GH78")
    autonomy.log_autonomous_action("send_email", "email", "a@b.c", BODY, "ERROR: boom", approved=True)
    ok, rej, err = _lines(caplog)
    assert ok["audit"] == "action_executed" and ok["approver"] == "Asha" and ok["autonomous"] is False
    assert ok["content_sha256"] == BODY_SHA and ok["action_id"] == "AB12CD34"
    assert rej["audit"] == "action_rejected" and rej["action_id"] == "EF56GH78"
    assert err["audit"] == "action_error" and err["autonomous"] is True and "approver" not in err


def test_skip_and_proposal_lines(caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    monkeypatch.setattr(autonomy, "get_autonomy_settings",
                        lambda: {"mode": "off", "actions": [], "channels": []})
    assert autonomy.execute_or_request("send_email", "email", "a@b.c", BODY)["status"] == "skipped"
    monkeypatch.setattr(autonomy, "get_autonomy_settings",
                        lambda: {"mode": "semi", "actions": ["notify"], "channels": []})
    autonomy.execute_or_request("send_email", "email", "a@b.c", BODY)

    monkeypatch.setattr(autonomy, "get_connection", lambda: FakeConn())
    monkeypatch.setattr(autonomy, "request_approval", lambda *a, **k: True)
    monkeypatch.setattr(autonomy, "get_autonomy_settings",
                        lambda: {"mode": "semi", "actions": [], "channels": []})
    res = autonomy.execute_or_request("send_email", "email", "a@b.c", BODY, role="sales")
    off, not_allowed, proposed = _lines(caplog)
    assert off["audit"] == "action_skipped" and off["reason"] == "autonomy off"
    assert not_allowed["reason"] == "action not allowed"
    assert proposed["audit"] == "action_proposed" and proposed["action_id"] == res["action_id"]
    assert proposed["content_sha256"] == BODY_SHA


def _audit_warnings(caplog):
    return [r.getMessage() for r in caplog.records
            if r.name == "core.audit" and r.levelno == logging.WARNING]


def test_emit_warns_once_per_interval_when_the_audit_sink_fails(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.audit")
    monkeypatch.setattr(audit, "_warnings", FailureWarnings())
    secret = "sink exploded while writing hunter2"

    def boom(*a, **k):
        raise RuntimeError(secret)

    monkeypatch.setattr(audit.audit_logger, "info", boom)
    audit.emit("action_executed", content=BODY, action_id="AB12CD34")   # must not raise
    audit.emit("action_executed", content=BODY, action_id="AB12CD34")
    (warning,) = _audit_warnings(caplog)
    assert "action_executed" in warning and "RuntimeError" in warning
    assert secret not in warning and BODY not in warning   # no exception text, no payload


def test_emit_writes_no_warning_when_the_sink_works(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.audit")
    monkeypatch.setattr(audit, "_warnings", FailureWarnings())
    audit.emit("action_executed", content=BODY, action_id="AB12CD34")
    assert _audit_warnings(caplog) == []


def test_emit_warns_and_still_writes_when_the_request_context_fails(caplog, monkeypatch):
    from core import request_context
    caplog.set_level(logging.WARNING, logger="core.audit")
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    monkeypatch.setattr(audit, "_warnings", FailureWarnings())

    def boom():
        raise RuntimeError("context gone")

    monkeypatch.setattr(request_context, "current", boom)
    audit.emit("action_proposed", action_id="AB12CD34")
    (warning,) = _audit_warnings(caplog)
    assert "request id" in warning and "context gone" not in warning
    (line,) = _lines(caplog)
    assert "request_id" not in line and line["action_id"] == "AB12CD34"


def _fake_clock(monkeypatch, start=1000.0):
    import time
    now = [start]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    return now


def test_emit_rewarns_after_the_interval_with_the_failure_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.audit")
    monkeypatch.setattr(audit, "_warnings", FailureWarnings(60.0))
    now = _fake_clock(monkeypatch)
    secret = "sink exploded while writing hunter2"

    def boom(*a, **k):
        raise RuntimeError(secret)

    monkeypatch.setattr(audit.audit_logger, "info", boom)
    audit.emit("action_executed", content=BODY)      # first failure: warns
    now[0] += 10
    audit.emit("action_executed", content=BODY)      # inside the interval: silent
    now[0] += 10
    audit.emit("action_executed", content=BODY)      # still silent
    now[0] += 41                                     # 61s after the first warning
    audit.emit("action_executed", content=BODY)      # re-warns with the count
    first, second = _audit_warnings(caplog)
    assert "since the last warning" not in first
    assert "3 failures since the last warning" in second
    assert secret not in second and BODY not in second   # still no exception text, no payload


def test_a_recovered_sink_warns_at_once_on_the_next_failure(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.audit")
    monkeypatch.setattr(audit, "_warnings", FailureWarnings())
    real_info = audit.audit_logger.info

    def boom(*a, **k):
        raise RuntimeError("sink down")

    monkeypatch.setattr(audit.audit_logger, "info", boom)
    audit.emit("action_executed", content=BODY)      # warns
    monkeypatch.setattr(audit.audit_logger, "info", real_info)
    audit.emit("action_executed", content=BODY)      # succeeds: the episode ends
    monkeypatch.setattr(audit.audit_logger, "info", boom)
    audit.emit("action_executed", content=BODY)      # fails again: warns at once, as a first warning
    first, second = _audit_warnings(caplog)
    assert "since the last warning" not in second


def test_record_rewarns_after_the_interval_and_never_raises(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.audit")
    monkeypatch.setattr(audit, "_warnings", FailureWarnings(60.0))
    now = _fake_clock(monkeypatch)

    def boom():
        raise RuntimeError("db down hunter2")

    monkeypatch.setattr(audit, "_connect", boom)
    who = {"name": "Asha", "role": "owner", "kind": "personal_key"}
    audit.record(who, "POST", "/users", 200)         # warns, does not raise
    audit.record(who, "POST", "/users", 200)         # silent inside the interval
    now[0] += 61
    audit.record(who, "POST", "/users", 200)         # re-warns with the count
    first, second = _audit_warnings(caplog)
    assert "RuntimeError" in first and "hunter2" not in first
    assert "2 failures since the last warning" in second
