"""
Typed results of the code and shell tools and of the page fetch: what the sandbox client and the page fetch return, and what the
autonomy gate, the approval reply, the audit line, the agent loop and sub-agents make of it. Uses the test database and loopback
sockets; no Docker, no LLM, no network.
"""
import importlib
import json
import logging
import pathlib
import socket
import threading
from types import SimpleNamespace

import pytest
import requests as real_requests

from core import agent_loop, autonomy, code_exec, http_client, page_fetch, subagents
from core.employees import actions
from core.employees._db import get_connection

ROOT = pathlib.Path(__file__).resolve().parent.parent
MARK = "TEST-RESULT"
CODE = f"# {MARK}\nprint(1)"
QUERY = f"{MARK}: run something"
DONE = json.dumps({"tool": "done"})
TOOLS = [("run_code", "Code run", "CODE_EXEC_ENABLED"), ("run_shell", "Shell run", "SHELL_EXEC_ENABLED")]


def typed():
    """The module under test, imported when a test runs, so that each test reports on its own."""
    return importlib.import_module("core.action_result")


def sql(statement, params=None, fetch=False):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(statement, params)
        out = cur.fetchall() if fetch else None
        conn.commit()
        cur.close()
        return out
    finally:
        conn.close()


# ---------------- fakes ----------------

class FakeResp:
    def __init__(self, status=200, body=None, raw_error=None):
        self.status_code, self._body, self._raw_error = status, body, raw_error

    def json(self):
        if self._raw_error:
            raise self._raw_error
        return self._body


def ran(stdout="42\n", **extra):
    return FakeResp(body={"exit_code": 0, "stdout": stdout, "stderr": "", **extra})


def not_json():
    return FakeResp(raw_error=ValueError("Expecting value: line 1 column 1 (char 0)"))


def stub_post(monkeypatch, answer):
    """The sandbox gives this answer: a response, or an exception to raise. Returns the list of calls."""
    calls = []

    def fake(url, **kwargs):
        calls.append(url)
        if isinstance(answer, BaseException):
            raise answer
        return answer
    monkeypatch.setattr(code_exec.requests, "post", fake)
    return calls


class FakeService:
    primary_config = {"provider": "fake"}

    def __init__(self, replies):
        self.replies, self.prompts = list(replies), []

    def _call_provider(self, cfg, prompt, temperature, max_tokens):
        self.prompts.append(prompt)
        if not self.replies:
            raise RuntimeError("no scripted reply left")
        return self.replies.pop(0), {}


def plan(tool, target="", content=CODE):
    return json.dumps({"tool": tool, "target": target, "content": content})


@pytest.fixture(autouse=True)
def sandbox_on(monkeypatch):
    monkeypatch.setenv("CODE_EXEC_ENABLED", "true")
    monkeypatch.setenv("SHELL_EXEC_ENABLED", "true")
    monkeypatch.setenv("SANDBOX_TOKEN", "tok123")
    monkeypatch.delenv("SANDBOX_URL", raising=False)


@pytest.fixture
def gate(monkeypatch, caplog):
    """The real gate, log table and audit logger; only the settings, the approval message and the learning store are replaced."""
    import core.employees.sensitivity as sens
    state = {"mode": "full"}
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    monkeypatch.setattr(autonomy, "get_autonomy_settings", lambda: {
        "mode": state["mode"], "channels": [], "actions": [], "approval_channel": "telegram", "approval_target": "+10000000000"})
    monkeypatch.setattr(autonomy, "request_approval", lambda *a, **k: True)
    monkeypatch.setattr(autonomy.employee_learning, "learn_from_owner_approval", lambda *a, **k: None)
    monkeypatch.setattr(sens, "is_sensitive_role", lambda r: False)

    def audit_lines():
        """The action_executed and action_error lines written so far."""
        lines = [json.loads(r.getMessage().split("AUDIT ", 1)[1]) for r in caplog.records if r.name == "ragleap.audit"]
        return [line for line in lines if line["audit"] in ("action_executed", "action_error")]
    state["audit"] = audit_lines
    yield state
    for table in ("autonomy_pending", "autonomy_log"):
        sql(f"DELETE FROM {table} WHERE content LIKE %s", (f"%{MARK}%",))


def run_now():
    return autonomy.execute_or_request("run_code", "code", "", CODE)


# ---------------- the type ----------------

def test_a_typed_result_behaves_like_the_same_string():
    r = typed().not_run("Code run: refused (empty)", "refused_input")
    assert isinstance(r, str) and r == "Code run: refused (empty)"
    assert hash(r) == hash("Code run: refused (empty)") and {r: 1}["Code run: refused (empty)"] == 1
    assert json.dumps({"result": r}) == '{"result": "Code run: refused (empty)"}'
    assert r[:8] == "Code run" and f"{r}!" == "Code run: refused (empty)!"


def test_the_three_constructors_set_the_effect_and_the_reason():
    m = typed()
    for r, effect, failure in ((m.done("x"), "done", None), (m.not_run("x", "sandbox_busy"), "not_run", "sandbox_busy"),
                               (m.unknown("x", "outcome_unknown"), "unknown", "outcome_unknown"), (m.ActionResult("x"), "done", None)):
        assert isinstance(r, m.ActionResult) and r == "x"
        assert r.effect == effect and r.failure == failure


def test_a_reason_outside_the_list_or_one_that_does_not_fit_the_effect_is_refused():
    m = typed()
    for make in (lambda: m.not_run("x", "no_such_reason"), lambda: m.unknown("x", "no_such_reason"),
                 lambda: m.not_run("x", None), lambda: m.unknown("x", None),
                 lambda: m.ActionResult("x", failure="sandbox_busy", effect="done"),
                 lambda: m.ActionResult("x", failure=None, effect="not_run"),
                 lambda: m.ActionResult("x", failure=None, effect="unknown"),
                 lambda: m.ActionResult("x", failure="sandbox_busy", effect="perhaps")):
        with pytest.raises(ValueError):
            make()


def test_every_reason_the_sandbox_client_reports_is_in_the_list():
    assert {reason for _name, _answer, _effect, reason, _text in OUTCOMES if reason} | {"refused_input", "not_enabled"} <= set(typed().REASONS)


def test_converting_or_cutting_a_typed_result_gives_a_plain_string():
    # This is why the outcome has to be read from the object as received, before any of these.
    r = typed().not_run("Code run: exit 0 ", "sandbox_busy")
    for plain in (str(r), r[:5], r.strip(), f"{r}"):
        assert type(plain) is str


# ---------------- the sandbox client ----------------

REJECTED = "not run, the sandbox rejected the request (HTTP {n}); see server logs."
UNREACHABLE = "not run, the sandbox could not be reached; see server logs."
UNKNOWN = "failed; it may or may not have run. See server logs."

# name, answer of the sandbox, effect, reason, text after the label
OUTCOMES = [
    ("exit 0", lambda: ran(), "done", None, "exit 0\nstdout:\n42\n"),
    ("exit 1", lambda: FakeResp(body={"exit_code": 1, "stdout": "", "stderr": "boom"}), "done", None, "exit 1\nstderr:\nboom"),
    ("timed out", lambda: FakeResp(body={"exit_code": -1, "timed_out": True}), "done", None, "exit -1 (timed out)"),
    ("out of memory", lambda: FakeResp(body={"exit_code": 137, "oom": True}), "done", None, "exit 137 (out of memory)"),
    ("output that is not text", lambda: FakeResp(body={"exit_code": 0, "stdout": 5, "stderr": ["x"]}), "done", None, "exit 0\nstdout:\n5\nstderr:\n['x']"),
    ("429", lambda: FakeResp(429), "not_run", "sandbox_busy", "sandbox busy, try again"),
    ("400", lambda: FakeResp(400), "not_run", "sandbox_rejected", REJECTED.format(n=400)),
    ("401", lambda: FakeResp(401), "not_run", "sandbox_rejected", REJECTED.format(n=401)),
    ("404", lambda: FakeResp(404), "not_run", "sandbox_rejected", REJECTED.format(n=404)),
    ("413", lambda: FakeResp(413), "not_run", "sandbox_rejected", REJECTED.format(n=413)),
    ("connect timeout", lambda: real_requests.exceptions.ConnectTimeout("no answer"), "not_run", "sandbox_unreachable", UNREACHABLE),
    ("read timeout", lambda: real_requests.exceptions.ReadTimeout("no answer"), "unknown", "outcome_unknown", UNKNOWN),
    ("500", lambda: FakeResp(500), "unknown", "outcome_unknown", UNKNOWN),
    ("302", lambda: FakeResp(302), "unknown", "outcome_unknown", UNKNOWN),
    ("503", lambda: FakeResp(503), "unknown", "outcome_unknown", UNKNOWN),
    ("200, not JSON", not_json, "unknown", "outcome_unknown", UNKNOWN),
    ("200, a list", lambda: FakeResp(body=[1]), "unknown", "outcome_unknown", UNKNOWN),
    ("200, an object without an exit code", lambda: FakeResp(body={}), "unknown", "outcome_unknown", UNKNOWN),
    ("200, null", lambda: FakeResp(body=None), "unknown", "outcome_unknown", UNKNOWN),
    ("builtin connection error", lambda: ConnectionError("down"), "unknown", "outcome_unknown", UNKNOWN),
    ("any other exception", lambda: RuntimeError("boom"), "unknown", "outcome_unknown", UNKNOWN),
]


@pytest.mark.parametrize("func,label,_flag", TOOLS, ids=[t[0] for t in TOOLS])
@pytest.mark.parametrize("name,answer,effect,reason,text", OUTCOMES, ids=[o[0] for o in OUTCOMES])
def test_each_answer_of_the_sandbox_has_one_typed_outcome(monkeypatch, func, label, _flag, name, answer, effect, reason, text):
    stub_post(monkeypatch, answer())
    r = getattr(code_exec, func)("x")
    assert isinstance(r, typed().ActionResult)
    assert (r.effect, r.failure) == (effect, reason)
    assert r == f"{label}: {text}"


@pytest.mark.parametrize("func,label,flag", TOOLS, ids=[t[0] for t in TOOLS])
def test_a_refusal_is_typed_as_not_run_and_makes_no_call(monkeypatch, func, label, flag):
    m = typed()
    calls = stub_post(monkeypatch, ran())
    run = getattr(code_exec, func)
    for text in ("  ", None, "x" * (code_exec.MAX_CODE_CHARS + 1), "a\x00b"):
        r = run(text)
        assert isinstance(r, m.ActionResult) and r.startswith(f"{label}: refused")
        assert (r.effect, r.failure) == ("not_run", "refused_input")
    monkeypatch.delenv(flag)
    switched_off = run("x")
    monkeypatch.setenv(flag, "true")
    monkeypatch.delenv("SANDBOX_TOKEN")
    for r in (switched_off, run("x")):
        assert isinstance(r, m.ActionResult) and r == f"{label}: refused (not enabled)"
        assert (r.effect, r.failure) == ("not_run", "not_enabled")
    assert calls == []


def test_a_long_result_is_cut_and_keeps_its_type(monkeypatch):
    stub_post(monkeypatch, ran("y" * 10000))
    r = code_exec.run_code("x")
    assert len(r) == code_exec.MAX_RESULT_CHARS
    assert isinstance(r, typed().ActionResult) and r.effect == "done"


# ---------------- never connected, or lost after sending (real requests errors over loopback) ----------------

@pytest.fixture
def no_proxy(monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def listener(no_proxy, monkeypatch):
    """A loopback server that reads one whole request and then does what the test says with the connection."""
    srv = socket.create_server(("127.0.0.1", 0))
    srv.settimeout(10)
    monkeypatch.setenv("SANDBOX_URL", f"http://127.0.0.1:{srv.getsockname()[1]}")
    seen, release, threads = [], threading.Event(), []

    def start(hold):
        def serve():
            conn, _ = srv.accept()
            with conn:
                conn.settimeout(10)
                data = b""
                while b'"}' not in data:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                seen.append(data)
                if hold:
                    release.wait(10)
        t = threading.Thread(target=serve, daemon=True)
        t.start()
        threads.append(t)
        return seen
    yield start
    release.set()
    for t in threads:
        t.join(10)
    srv.close()


def test_a_refused_connection_is_reported_as_never_reached(no_proxy, monkeypatch):
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    monkeypatch.setenv("SANDBOX_URL", f"http://127.0.0.1:{port}")      # closed again: nobody listens there
    r = code_exec.run_code("print(1)")
    assert (r.effect, r.failure) == ("not_run", "sandbox_unreachable")


def test_a_failed_name_lookup_is_reported_as_never_reached(no_proxy, monkeypatch):
    def no_such_name(*a, **k):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
    monkeypatch.setattr(socket, "getaddrinfo", no_such_name)
    r = code_exec.run_code("print(1)")
    assert (r.effect, r.failure) == ("not_run", "sandbox_unreachable")


def test_a_connection_closed_after_the_request_was_read_has_an_unknown_outcome(listener):
    seen = listener(hold=False)
    r = code_exec.run_code("print(1)")
    assert b"print(1)" in seen[0]
    assert (r.effect, r.failure) == ("unknown", "outcome_unknown")


def test_a_read_timeout_has_an_unknown_outcome(listener, monkeypatch):
    monkeypatch.setattr(code_exec, "HTTP_TIMEOUT", 0.5)
    seen = listener(hold=True)
    r = code_exec.run_code("print(1)")
    assert b"print(1)" in seen[0]
    assert (r.effect, r.failure) == ("unknown", "outcome_unknown")


# ---------------- reading a result ----------------

def test_a_typed_result_is_never_judged_by_its_text():
    m = typed()
    text = "Code run: exit 0\nstdout:\nbuild: failed"
    assert autonomy.result_failed(m.done(text)) is None
    assert autonomy.result_failed(m.done("ERROR: x")) is None
    assert autonomy.result_failed(m.not_run("Code run: exit 0", "sandbox_busy")) == "sandbox_busy"
    assert autonomy.result_failed(m.unknown("Code run: exit 0", "outcome_unknown")) == "outcome_unknown"
    assert autonomy.result_failed(text) == "send_failed"               # a plain string is still read by the text rules


# ---------------- the gate in full mode ----------------

@pytest.mark.parametrize("answer", [
    lambda: ran("step 1: failed\n"),
    lambda: ran("Code run: refused (not enabled)"),
    lambda: FakeResp(body={"exit_code": 1, "stdout": "", "stderr": "build: failed"}),
    lambda: FakeResp(body={"exit_code": -1, "stdout": "step 1: failed", "timed_out": True}),
    lambda: FakeResp(body={"exit_code": 137, "stdout": "step 1: failed", "oom": True}),
], ids=["output ends in failed", "output looks like a refusal", "exit 1", "timed out", "out of memory"])
def test_a_program_that_ran_is_executed_whatever_it_printed_or_returned(gate, monkeypatch, answer):
    stub_post(monkeypatch, answer())
    r = run_now()
    assert r["status"] == "executed" and "reason" not in r
    assert r["result"].effect == "done"
    (line,) = gate["audit"]()
    assert line["audit"] == "action_executed" and line["outcome"] == "executed"
    assert "reason" not in line and "effect" not in line


def refused_connection():
    """The error requests raises when nobody listens on the port."""
    with socket.create_server(("127.0.0.1", 0)) as s:
        port = s.getsockname()[1]
    try:
        with real_requests.Session() as session:
            session.trust_env = False
            session.post(f"http://127.0.0.1:{port}/run", timeout=5)
    except real_requests.exceptions.ConnectionError as e:
        return e
    raise AssertionError("the closed port answered")


@pytest.mark.parametrize("case,reason", [("off", "not_enabled"), ("429", "sandbox_busy"), ("401", "sandbox_rejected"),
                                         ("refused", "sandbox_unreachable")])
def test_a_run_that_did_not_happen_is_an_error_and_not_executed(gate, monkeypatch, case, reason):
    if case == "off":
        monkeypatch.delenv("CODE_EXEC_ENABLED")
    else:
        stub_post(monkeypatch, refused_connection() if case == "refused" else FakeResp(int(case)))
    r = run_now()
    assert (r["status"], r.get("effect"), r.get("reason")) == ("error", "not_run", reason)
    (line,) = gate["audit"]()
    assert line["audit"] == "action_error" and line["outcome"] == "error"
    assert line["reason"] == reason and line["effect"] == "not_run"


@pytest.mark.parametrize("answer", [lambda: real_requests.exceptions.ReadTimeout("no answer"), lambda: FakeResp(500), not_json],
                         ids=["read timeout", "HTTP 500", "200, not JSON"])
def test_an_unknown_outcome_is_an_error_that_says_it_may_have_run(gate, monkeypatch, answer):
    stub_post(monkeypatch, answer())
    r = run_now()
    assert (r["status"], r.get("effect"), r.get("reason")) == ("error", "unknown", "outcome_unknown")
    assert "may or may not have run" in r["result"]
    (line,) = gate["audit"]()
    assert line["audit"] == "action_error" and line["reason"] == "outcome_unknown" and line["effect"] == "unknown"


def test_the_type_survives_the_gate_when_the_text_says_something_else(gate, monkeypatch):
    m = typed()
    monkeypatch.setattr(code_exec, "run_code", lambda code: m.not_run("Code run: exit 0", "sandbox_busy"))
    assert run_now()["status"] == "error"
    monkeypatch.setattr(code_exec, "run_code", lambda code: m.done("x: failed"))
    assert run_now()["status"] == "executed"
    assert [line["outcome"] for line in gate["audit"]()] == ["error", "executed"]


def test_the_audit_line_of_a_failed_send_carries_its_reason_and_no_effect(gate):
    r = autonomy.execute_or_request("send_slack", "slack", "ops", MARK, execute_fn=lambda: "Slack 'ops': failed")
    assert r["status"] == "error" and r["reason"] == "send_failed"
    (line,) = gate["audit"]()
    assert line["audit"] == "action_error" and line["reason"] == "send_failed" and "effect" not in line


# ---------------- the approval path ----------------

@pytest.mark.parametrize("kind", ["not_run", "unknown", "done"])
def test_the_owner_is_told_what_became_of_an_approved_run(gate, monkeypatch, kind):
    m = typed()
    result, reply_start, outcome = {
        "not_run": (m.not_run("Code run: exit 0", "sandbox_busy"), "was approved, but it was NOT run (sandbox_busy).", "error"),
        "unknown": (m.unknown("Code run: exit 0", "outcome_unknown"),
                    "was approved, but its outcome is unknown (outcome_unknown): it may have run. Check before you ask for it again.", "error"),
        "done": (m.done("Code run: exit 0\nstdout:\nx: failed"), "approved and executed.", "executed"),
    }[kind]
    gate["mode"] = "semi"
    monkeypatch.setattr(code_exec, "run_code", lambda code: result)
    pending = run_now()
    assert pending["status"] == "pending_approval"
    reply = autonomy.process_approval_response(f"YES {pending['action_id']}")
    assert reply == f"Action {pending['action_id']} {reply_start}\n{result}"
    assert sql("SELECT result, approved FROM autonomy_log WHERE content = %s", (CODE,), fetch=True) == [(str(result), True)]
    (line,) = gate["audit"]()
    assert line["outcome"] == outcome and line["action_id"] == pending["action_id"]
    assert (line.get("reason"), line.get("effect")) == ((result.failure, kind) if kind != "done" else (None, None))


# ---------------- the agent loop ----------------

@pytest.fixture
def loop(gate, monkeypatch):
    monkeypatch.setenv("AGENT_LOOP_ENABLED", "true")
    monkeypatch.setattr(agent_loop.budget, "check_budget", lambda role=None: None)
    monkeypatch.setattr(agent_loop, "_spawn", lambda fn: fn())
    yield gate
    sql("DELETE FROM agent_runs WHERE query LIKE %s", (f"{MARK}%",))


def start_run_that_waits(loop, monkeypatch, replies):
    loop["mode"] = "semi"
    svc = FakeService([plan("run_code"), *replies])
    monkeypatch.setattr(agent_loop, "_service", lambda: svc)
    out = agent_loop.run(QUERY, "d", svc, None)
    assert out["status"] == "pending_approval" and len(svc.prompts) == 1
    return out, svc


@pytest.mark.parametrize("kind,reason,summary", [
    ("not_run", "sandbox_busy", "Stopped: the approved step was not run (sandbox_busy)."),
    ("unknown", "outcome_unknown", "Stopped: the outcome of the approved step is unknown (outcome_unknown); it may have run."),
])
def test_an_approved_step_that_did_not_surely_run_ends_the_run(loop, monkeypatch, kind, reason, summary):
    result = getattr(typed(), kind)("Code run: exit 0", reason)
    out, svc = start_run_that_waits(loop, monkeypatch, [DONE, "Summary."])
    agent_loop.on_resolved(out["action_id"], True, result)
    r = agent_loop.get_run(out["run_id"])
    assert r["status"] == "failed" and [s["status"] for s in r["steps"]] == ["failed"]
    assert summary in r["summary"] and r["steps"][0]["observation"] == "Code run: exit 0"
    assert len(svc.prompts) == 1                                       # the model is not asked again


def test_an_approved_program_whose_output_ends_in_failed_does_not_stop_the_run(loop, monkeypatch):
    result = typed().done("Code run: exit 0\nstdout:\nx: failed")
    out, svc = start_run_that_waits(loop, monkeypatch, [DONE, "Summary."])
    agent_loop.on_resolved(out["action_id"], True, result)
    r = agent_loop.get_run(out["run_id"])
    assert r["status"] == "done" and [s["status"] for s in r["steps"]] == ["executed"]
    assert len(svc.prompts) == 3 and "x: failed" in svc.prompts[1]     # planned on, then wrote its summary


def test_in_full_mode_a_busy_sandbox_ends_the_run_as_failed(loop, monkeypatch):
    stub_post(monkeypatch, FakeResp(429))
    svc = FakeService([plan("run_code"), DONE, "Summary."])
    out = agent_loop.run(QUERY, "d", svc, None)
    r = agent_loop.get_run(out["run_id"])
    assert r["status"] == "failed" and [s["status"] for s in r["steps"]] == ["error"]
    assert len(svc.prompts) == 1


def test_in_full_mode_a_program_whose_output_ends_in_failed_does_not_stop_the_run(loop, monkeypatch):
    stub_post(monkeypatch, ran("step 1: failed\n"))
    svc = FakeService([plan("run_code"), DONE, "Summary."])
    out = agent_loop.run(QUERY, "d", svc, None)
    r = agent_loop.get_run(out["run_id"])
    assert r["status"] == "done" and [s["status"] for s in r["steps"]] == ["executed"]
    assert len(svc.prompts) == 3 and "step 1: failed" in svc.prompts[1]


def test_a_sub_agent_whose_code_did_not_run_ends_failed_and_so_does_the_step_of_its_parent(loop, monkeypatch):
    monkeypatch.setenv("SUBAGENTS_ENABLED", "true")
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", "test-key-for-spawn-records")
    monkeypatch.setattr(subagents, "_active_roles", lambda: ["support"])
    monkeypatch.setattr(subagents, "_sem", None)
    stub_post(monkeypatch, FakeResp(429))
    svc = FakeService([plan("delegate", "support", f"{MARK} task: count"), plan("run_code"), DONE, "Summary.", DONE, "Summary."])
    out = agent_loop.run(QUERY, "d", svc, None)
    parent = agent_loop.get_run(out["run_id"])
    (step,) = parent["steps"]
    child = agent_loop.get_run(step["child_run_id"])
    assert child["status"] == "failed" and [s["status"] for s in child["steps"]] == ["error"]
    assert step["tool"] == "delegate" and step["status"] == "failed"
    assert parent["status"] == "done"                                  # the parent goes on, as after any failed child


# ---------------- the one-action path ----------------

def test_run_action_keeps_the_type_in_the_detail(gate, monkeypatch):
    stub_post(monkeypatch, FakeResp(500))
    out = actions.run_action({"tool": "run_code", "channel": "code", "target": "", "content": CODE, "subject": ""}, None)
    assert out["status"] == "error" and isinstance(out["detail"], typed().ActionResult) and out["detail"].effect == "unknown"
    assert json.loads(json.dumps(out))["detail"] == "Code run: " + UNKNOWN


def test_the_description_of_an_action_does_not_judge_program_output():
    m = typed()

    def describe(status, detail):
        return actions.describe_action({"tool": "run_code", "target": "", "status": status, "detail": detail})
    assert describe("executed", m.done("Code run: exit 1\nstdout:\n3 tests failed")) == "Action done (run_code)."
    assert describe("error", m.unknown("Code run: " + UNKNOWN, "outcome_unknown")) == "Action (run_code) has an unknown outcome: it may have run."
    assert describe("error", m.not_run("Code run: sandbox busy, try again", "sandbox_busy")) == "Action (run_code) could not be completed."
    # plain text is described as before
    assert describe("executed", "Slack 'ops': failed") == "Action attempted (run_code) but it could not be completed."
    assert describe("executed", "Slack 'ops': sent") == "Action done (run_code)."
    assert describe("error", "Slack 'ops': failed") == "Action (run_code) could not be completed."


# ---------------- the page fetch ----------------

PAGE = "https://docs.example.com/x"
FETCH_FAILED = "Page fetch: failed; see server logs."


def refused(wording):
    """The text of a page fetch refusal with this wording."""
    return f"Page fetch: refused ({wording})"


def page(status=200, ctype="text/html", body=b"", location=""):
    """One answer of the shared client to page_fetch."""
    headers = {"content-type": ctype} if ctype else {}
    if location:
        headers["location"] = location
    return SimpleNamespace(status=status, headers=headers, body=body)


def redirect(location="/y"):
    """A redirect answer of the shared client to this location."""
    return page(302, "", location=location)


def off(monkeypatch):
    """The page fetch is switched off; no request is expected."""
    monkeypatch.delenv("BROWSER_FETCH_ENABLED")
    return []


def other_tenant(monkeypatch):
    """The resolved tenant is not the default one; no request is expected."""
    monkeypatch.setattr(page_fetch.egress_scope, "not_default_tenant", lambda: True)
    return []


def budget_gone_after_a_redirect(monkeypatch):
    """The redirect comes back when the whole time budget is used up (a fake clock; nothing waits), so the next hop never starts."""
    clock = [0.0]
    monkeypatch.setattr(page_fetch, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    return [lambda: (clock.__setitem__(0, 1000.0), redirect())[1]]


# name, address asked for, setup (returns the answers of the shared client, in order), effect, reason, text
PAGE_OUTCOMES = [
    ("200, html", PAGE, lambda mp: [page(body=b"<p>Hi there</p>")], "done", None, "Page fetch: https://docs.example.com/x (HTTP 200)\nHi there"),
    ("200, after a redirect", PAGE, lambda mp: [redirect(), page(ctype="text/plain", body=b"done")], "done", None,
     "Page fetch: https://docs.example.com/y (HTTP 200)\ndone"),
    ("200, a page that ends in failed", PAGE, lambda mp: [page(ctype="text/plain", body=b"build: failed")], "done", None,
     "Page fetch: https://docs.example.com/x (HTTP 200)\nbuild: failed"),
    # nothing was sent
    ("not enabled", PAGE, off, "not_run", "not_enabled", refused("not enabled")),
    ("not for this tenant", PAGE, other_tenant, "not_run", "not_for_tenant", refused("not available for this tenant yet")),
    ("empty address", "", lambda mp: [], "not_run", "refused_input", refused("bad url length")),
    ("address too long", PAGE + "a" * 300, lambda mp: [], "not_run", "refused_input", refused("bad url length")),
    ("space in the address", "https://docs.example.com/a b", lambda mp: [], "not_run", "refused_input", refused("invalid characters in url")),
    ("http", "http://docs.example.com/x", lambda mp: [], "not_run", "refused_target", refused("https only")),
    ("credentials", "https://u:p@docs.example.com/x", lambda mp: [], "not_run", "refused_target", refused("credentials not allowed")),
    ("port", "https://docs.example.com:8443/x", lambda mp: [], "not_run", "refused_target", refused("port not allowed")),
    ("bad host", "https://d\u00f3cs.example.com/x", lambda mp: [], "not_run", "refused_target", refused("bad host")),
    ("unclosed bracket in the host", "https://[docs.example.com/x", lambda mp: [], "not_run", "refused_target", refused("bad host")),
    ("stray bracket in the host", "https://docs.example.com]/x", lambda mp: [], "not_run", "refused_target", refused("bad host")),
    ("bracketed host that is not an address", "https://[docs.example.com]/x", lambda mp: [], "not_run", "refused_target",
     refused("bad host")),
    ("ip address", "https://127.0.0.1/x", lambda mp: [], "not_run", "refused_target", refused("ip addresses not allowed")),
    ("off the allow list", "https://evil.example.net/x", lambda mp: [], "not_run", "refused_target", refused("host not on the allowlist")),
    ("non-public address", PAGE, lambda mp: [http_client.Refused("private_refused")], "not_run", "refused_target",
     refused("host resolves to a non-public address")),
    ("the client refuses the request", PAGE, lambda mp: [http_client.Refused("header")], "not_run", "refused_target",
     refused("request not allowed")),
    ("no name lookup", PAGE, lambda mp: [http_client.Failed("no_resolve")], "not_run", "host_unreachable", refused("host did not resolve")),
    ("no connection", PAGE, lambda mp: [http_client.Failed("connect")], "not_run", "host_unreachable", FETCH_FAILED),
    ("TLS failed", PAGE, lambda mp: [http_client.Failed("tls")], "not_run", "host_unreachable", FETCH_FAILED),
    # a request was sent, or may have been, and no page came back
    ("404", PAGE, lambda mp: [page(404)], "unknown", "outcome_unknown", "Page fetch: HTTP 404 from docs.example.com"),
    ("500", PAGE, lambda mp: [page(500)], "unknown", "outcome_unknown", "Page fetch: HTTP 500 from docs.example.com"),
    ("content type not allowed", PAGE, lambda mp: [page(ctype="application/octet-stream", body=b"x")], "unknown", "outcome_unknown",
     refused("content type application/octet-stream not allowed")),
    ("too large", PAGE, lambda mp: [http_client.Failed("too_large")], "unknown", "outcome_unknown", refused("response too large")),
    ("too slow", PAGE, lambda mp: [http_client.Failed("timeout")], "unknown", "outcome_unknown", refused("response too slow")),
    ("budget used up during a request", PAGE, lambda mp: [http_client.Failed("budget")], "unknown", "outcome_unknown",
     refused("time budget used up")),
    ("budget used up before the next hop", PAGE, budget_gone_after_a_redirect, "unknown", "outcome_unknown", refused("time budget used up")),
    ("protocol error", PAGE, lambda mp: [http_client.Failed("protocol")], "unknown", "outcome_unknown", FETCH_FAILED),
    ("any other exception", PAGE, lambda mp: [RuntimeError("boom")], "unknown", "outcome_unknown", FETCH_FAILED),
    ("redirect without a location", PAGE, lambda mp: [redirect("")], "unknown", "outcome_unknown", refused("redirect without a location")),
    ("too many redirects", PAGE, lambda mp: [redirect("/a")] * 4, "unknown", "outcome_unknown", refused("too many redirects")),
    # after a redirect a request went out, so the effect is unknown; a refusal keeps its own reason
    ("redirect off the allow list", PAGE, lambda mp: [redirect("https://evil.example.net/")], "unknown", "refused_target",
     refused("host not on the allowlist")),
    ("redirect to a non-public address", PAGE, lambda mp: [redirect(), http_client.Refused("private_refused")], "unknown",
     "refused_target", refused("host resolves to a non-public address")),
    ("redirect to a name that does not resolve", PAGE, lambda mp: [redirect(), http_client.Failed("no_resolve")], "unknown",
     "host_unreachable", refused("host did not resolve")),
    ("redirect, then no connection", PAGE, lambda mp: [redirect(), http_client.Failed("connect")], "unknown", "outcome_unknown",
     FETCH_FAILED),
]


@pytest.fixture
def web(monkeypatch):
    """page_fetch is on for docs.example.com, and the shared client gives the answers in the list, one per request: a response, an
    exception to raise, or a function that returns the response. Returns the list and the addresses requested."""
    monkeypatch.setenv("BROWSER_FETCH_ENABLED", "true")
    monkeypatch.setenv("BROWSER_ALLOWED_DOMAINS", "docs.example.com")
    state = {"answers": [], "calls": []}

    def fake(method, url, **kwargs):
        state["calls"].append(url)
        answer = state["answers"].pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer() if callable(answer) else answer
    monkeypatch.setattr(page_fetch.http_client, "request", fake)
    return state


@pytest.mark.parametrize("name,url,setup,effect,reason,text", PAGE_OUTCOMES, ids=[o[0] for o in PAGE_OUTCOMES])
def test_each_outcome_of_a_page_fetch_is_typed_and_read_by_the_gate(web, monkeypatch, name, url, setup, effect, reason, text):
    web["answers"] = setup(monkeypatch)
    r = page_fetch.fetch_page(url)
    assert autonomy.result_failed(r) == reason
    assert isinstance(r, typed().ActionResult)
    assert (r.effect, r.failure) == (effect, reason)
    assert r == text
    assert web["answers"] == []                                        # every scripted answer was used


@pytest.mark.parametrize("code", ["timeout", "budget", "too_large", "protocol"])
def test_a_first_hop_failure_that_can_follow_a_written_request_is_unknown_and_taints(web, code):
    web["answers"] = [http_client.Failed(code)]
    r = page_fetch.fetch_page(PAGE)
    assert r.effect == "unknown"
    assert agent_loop._taints("fetch_page", "error", r.effect)
    # _hop maps most of these codes first, so the result alone does not show a wrong entry in this list
    assert code not in page_fetch._NEVER_WRITTEN


def test_every_refusal_wording_of_the_page_fetch_comes_from_a_failed_outcome():
    shown = {text for _name, _url, _setup, effect, _reason, text in PAGE_OUTCOMES if effect != "done"}
    assert {refused(wording) for wording in page_fetch._REASONS.values()} <= shown


def test_every_reason_the_page_fetch_reports_is_in_the_list():
    assert {reason for *_rest, reason, _text in PAGE_OUTCOMES if reason} <= set(typed().REASONS)


@pytest.mark.parametrize("case,status,effect,reason", [
    ("off", "error", "not_run", "not_enabled"), ("404", "error", "unknown", "outcome_unknown"), ("200", "executed", None, None)])
def test_a_page_fetch_that_brought_no_page_is_an_error_and_not_executed(gate, web, monkeypatch, case, status, effect, reason):
    if case == "off":
        monkeypatch.delenv("BROWSER_FETCH_ENABLED")
    else:
        web["answers"] = [page(int(case), ctype="text/plain", body=b"hello")]
    r = autonomy.execute_or_request("fetch_page", "fetch", PAGE, f"{MARK} read the page")
    assert (r["status"], r.get("effect"), r.get("reason")) == (status, effect, reason)
    (line,) = gate["audit"]()
    assert line["audit"] == ("action_error" if reason else "action_executed")
    assert (line.get("reason"), line.get("effect")) == (reason, effect)


# ---------------- what the docs say ----------------

def test_the_audit_page_explains_an_action_error_with_its_fields():
    page = (ROOT / "docs" / "audit-log-lines.md").read_text(encoding="utf-8")
    (line,) = [row for row in page.splitlines() if row.startswith("| `action_error` |")]
    assert "an action did not take effect, or its outcome is unknown" in line
    assert "`reason`" in line and "`effect`" in line
    assert "approved document deletion" in line
    effects = next(row for row in page.splitlines() if row.startswith("| `effect` |"))
    assert "approved document deletion" in effects


def test_the_description_of_result_failed_covers_typed_results():
    doc = autonomy.result_failed.__doc__
    assert "ActionResult" in doc and "code, shell" not in doc
    assert "approved document deletion" in doc
