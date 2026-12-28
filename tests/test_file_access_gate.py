"""The file tools at the gate: what is logged, audited and told to the owner when a list, read, preview, write, delete or access request did
not happen, or may have. The runner is replaced; needs a Postgres DB with db/schema.sql applied (same convention as tests/test_autonomy.py)."""
import json
import logging

import pytest
import requests

from core import agent_loop, autonomy, file_access
from core.employees._db import get_connection
from tests.test_agent_loop import DONE, FakeService, plan

A, B = "a" * 64, "b" * 64
QUERY = "TEST-FILES: look at the notes"
FAILED = "failed; see server logs"

PREVIEW = {"op": "preview", "exists": True, "old_size": 4, "new_size": 4, "old_sha256": A, "new_sha256": B, "identical": False, "added": 1,
           "removed": 1, "diff": "-old\n+new\n"}
STAT = {"op": "stat", "exists": True, "size": 4, "sha256": A, "binary": False, "head": "old\n"}
WRITTEN = {"op": "write", "changed": True, "created": False, "old_sha256": A, "new_sha256": B, "trash": ".ragleap-trash/s/todo.txt"}
MOVED = {"op": "delete", "deleted": True, "old_sha256": A, "size": 4, "trash": ".ragleap-trash/s/todo.txt"}


class Resp:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


def ok(result):
    return Resp(200, {"ok": True, "result": result})


def said(error):
    return Resp(200, {"ok": False, "error": error})


def sql(*statements, fetch=None):
    conn = get_connection()
    try:
        cur = conn.cursor()
        for statement in statements:
            cur.execute(statement)
        if fetch:
            cur.execute(fetch)
        out = cur.fetchall() if fetch else None
        conn.commit()
        cur.close()
        return out
    finally:
        conn.close()


CLEAN = [f"DELETE FROM {t}" for t in ("autonomy_settings", "autonomy_pending", "autonomy_log")] + [
    "DELETE FROM agent_runs WHERE query LIKE 'TEST-FILES%'"]


@pytest.fixture
def sandbox(monkeypatch, caplog):
    """The file tools are on for one write grant. Returns the runner's answers, one per operation: a response, or an exception to raise."""
    for name in ("FILE_TOOLS_ENABLED", "FILE_WRITE_ENABLED", "FILE_DELETE_ENABLED", "AGENT_LOOP_ENABLED"):
        monkeypatch.setenv(name, "true")
    monkeypatch.setenv("SANDBOX_TOKEN", "example-token")
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    file_access._cache.update({"at": 0.0, "names": [], "modes": {}})
    answers = {"preview": ok(PREVIEW), "stat": ok(STAT)}

    def fake_post(url, json=None, **kwargs):
        answer = answers[json["op"]]
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(file_access.requests, "get", lambda *a, **k: Resp(200, {"grants": [{"name": "notes", "mode": "write"}]}))
    monkeypatch.setattr(file_access.requests, "post", fake_post)
    monkeypatch.setattr(autonomy.employee_learning, "learn_from_owner_approval", lambda *a, **k: None)
    sql(*CLEAN)
    yield answers
    sql(*CLEAN)
    file_access._cache.update({"at": 0.0, "names": [], "modes": {}})


def mode(name):
    autonomy.set_autonomy(mode=name, actions=[], channels=[], approval_channel="telegram", approval_target="")


def audit_lines(caplog, *events):
    lines = [json.loads(r.getMessage().split("AUDIT ", 1)[1]) for r in caplog.records if r.name == "ragleap.audit"]
    return [line for line in lines if line["audit"] in events]


def logged():
    return sql(fetch="SELECT result, approved FROM autonomy_log")


# ---------------- full mode: the tools that only read ----------------

# action, channel, content, operation, a good result
READS = [("list_files", "files_list", ".", "list", {"op": "list", "entries": [{"name": "a.txt", "type": "file", "size": 5}]}),
         ("read_file", "files_read", "a.txt", "read", {"op": "read", "size": 13, "bytes_read": 13, "text": "build: failed"}),
         ("preview_change", "files_preview", "a.txt\nnew", "preview", dict(PREVIEW, diff="+build: failed"))]

# answer of the runner, effect, reason
NOT_READ = [(Resp(429, {}), "not_run", "sandbox_busy"), (Resp(403, {"error": "computer control is off"}), "unknown", "sandbox_rejected"),
            (said("not a file"), "unknown", "outcome_unknown"), (said("timed out"), "unknown", "timed_out"),
            (Resp(500, {}), "unknown", "outcome_unknown")]


@pytest.mark.parametrize("action,channel,content,op,_good", READS, ids=[r[0] for r in READS])
@pytest.mark.parametrize("answer,effect,reason", NOT_READ, ids=["busy", "refused", "script error", "container timeout", "500"])
def test_a_file_that_was_not_read_is_an_error_and_not_executed(sandbox, caplog, action, channel, content, op, _good, answer, effect, reason):
    mode("full")
    sandbox[op] = answer
    res = autonomy.execute_or_request(action_type=action, channel=channel, target="notes", content=content)
    assert (res["status"], res.get("effect"), res.get("reason")) == ("error", effect, reason)
    (line,) = audit_lines(caplog, "action_executed", "action_error")
    assert (line["audit"], line.get("effect"), line.get("reason")) == ("action_error", effect, reason)
    assert logged() == [(str(res["result"]), True)]


@pytest.mark.parametrize("action,channel,content,op,good", READS, ids=[r[0] for r in READS])
def test_a_file_that_was_read_is_executed_whatever_it_says(sandbox, caplog, action, channel, content, op, good):
    mode("full")
    sandbox[op] = ok(good)
    res = autonomy.execute_or_request(action_type=action, channel=channel, target="notes", content=content)
    assert res["status"] == "executed" and "reason" not in res
    (line,) = audit_lines(caplog, "action_executed", "action_error")
    assert line["audit"] == "action_executed" and "effect" not in line and "reason" not in line


# ---------------- approved changes ----------------

# action, channel, content, operation, result of a change that worked, its own audit event, what a change is called
CHANGES = [("write_file", "files_write", "todo.txt\nnew", "write", WRITTEN, "file_write", "written"),
           ("delete_file", "files_delete", "todo.txt", "delete", MOVED, "file_delete", "moved")]

# name, answer of the runner, effect, reason, what is said about it
NOT_CHANGED = [
    ("writing is off", Resp(403, {"error": "writing is off"}), "not_run", "sandbox_rejected", "writing is off"),
    ("changed since", said("the file changed since the preview"), "not_run", "sandbox_rejected", "the file changed since the preview"),
    ("connect timeout", requests.exceptions.ConnectTimeout("x"), "not_run", "sandbox_unreachable", FAILED),
    ("read timeout", requests.exceptions.ReadTimeout("x"), "unknown", "outcome_unknown", FAILED),
    ("container timeout", said("timed out"), "unknown", "timed_out", "timed out"),
]


def approve(action, channel, content):
    """Propose the action, let the owner say yes, and return (action id, reply)."""
    mode("semi")
    res = autonomy.execute_or_request(action_type=action, channel=channel, target="notes", content=content)
    assert res["status"] == "pending_approval"
    return res["action_id"], autonomy.process_approval_response(f"YES {res['action_id']}")


def reply_start(action_id, effect, reason):
    return {
        "not_run": f"Action {action_id} was approved, but it was NOT run ({reason}).",
        "unknown": f"Action {action_id} was approved, but its outcome is unknown ({reason}): it may have run. "
                   "Check before you ask for it again.",
        "done": f"Action {action_id} approved and executed.",
    }[effect]


@pytest.mark.parametrize("action,channel,content,op,_good,event,done", CHANGES, ids=[c[0] for c in CHANGES])
@pytest.mark.parametrize("name,answer,effect,reason,why", NOT_CHANGED, ids=[n[0] for n in NOT_CHANGED])
def test_the_owner_is_told_what_became_of_an_approved_change(sandbox, caplog, action, channel, content, op, _good, event, done, name, answer,
                                                            effect, reason, why):
    sandbox[op] = answer
    action_id, reply = approve(action, channel, content)
    first, text = reply.split("\n", 1)
    assert first == reply_start(action_id, effect, reason)
    assert (f"nothing was {done}" in text) is (effect == "not_run") and why in text
    (line,) = audit_lines(caplog, "action_executed", "action_error", event)
    assert (line["audit"], line["action_id"], line.get("effect"), line.get("reason")) == ("action_error", action_id, effect, reason)
    assert logged() == [(text, True)]


@pytest.mark.parametrize("action,channel,content,op,good,event,_done", CHANGES, ids=[c[0] for c in CHANGES])
def test_a_change_that_worked_is_executed(sandbox, caplog, action, channel, content, op, good, event, _done):
    sandbox[op] = ok(good)
    action_id, reply = approve(action, channel, content)
    assert reply.split("\n", 1)[0] == reply_start(action_id, "done", None)
    assert [line["audit"] for line in audit_lines(caplog, "action_executed", "action_error", event)] == [event, "action_executed"]


@pytest.mark.parametrize("target,effect,reason", [("notes", "done", None), ("../etc", "not_run", "refused_input")])
def test_an_approved_access_request_says_whether_there_is_a_command(sandbox, caplog, target, effect, reason):
    mode("semi")
    res = autonomy.execute_or_request(action_type="request_access", channel="files_request", target=target, content="why")
    reply = autonomy.process_approval_response(f"YES {res['action_id']}")
    assert reply.split("\n", 1)[0] == reply_start(res["action_id"], effect, reason)
    (line,) = audit_lines(caplog, "action_executed", "action_error")
    assert (line["audit"], line.get("reason")) == ("action_error" if reason else "action_executed", reason)


# ---------------- a run of the agent ----------------

@pytest.mark.parametrize("action,_channel,content,op,_good", READS, ids=[r[0] for r in READS])
@pytest.mark.parametrize("answer,tainted", [(said("not a file"), True), (Resp(500, {}), True), (Resp(429, {}), False)],
                         ids=["script error", "500", "busy"])
def test_a_run_whose_read_failed_stops_as_failed_and_stays_tainted(sandbox, action, _channel, content, op, _good, answer, tainted):
    mode("full")
    sandbox[op] = answer
    out = agent_loop.run(QUERY, "d", FakeService([plan(action, "notes", content), DONE, "ok"]), None)
    run = agent_loop.get_run(out["run_id"])
    assert (run["status"], [s["status"] for s in run["steps"]], run["tainted"]) == ("failed", ["error"], tainted)


@pytest.mark.parametrize("action,_channel,content,op,_good", READS, ids=[r[0] for r in READS])
@pytest.mark.parametrize("answer,tainted", [(said("not a file"), True), (Resp(429, {}), False)], ids=["script error", "busy"])
def test_an_approved_read_that_failed_ends_the_run_and_taints_it(sandbox, action, _channel, content, op, _good, answer, tainted):
    mode("semi")
    out = agent_loop.run(QUERY, "d", FakeService([plan(action, "notes", content)]), None)
    assert out["status"] == "pending_approval"
    sandbox[op] = answer
    autonomy.process_approval_response(f"YES {out['action_id']}")
    run = agent_loop.get_run(out["run_id"])
    assert (run["status"], [s["status"] for s in run["steps"]], run["tainted"]) == ("failed", ["failed"], tainted)
