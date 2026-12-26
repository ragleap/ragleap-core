"""App side of writing a file (tool write_file): the kill switch, plan checks, the preview bound to the action,
approval always (even in full mode), the human display, what is logged, and the exact call to the runner.
The runner and the database are replaced. Some tests open loopback sockets; no Docker, no network, and no user file is touched."""
import datetime
import importlib.util
import json
import pathlib
import re
import time

import pytest
import requests as real_requests

from core import agent_loop, autonomy, file_access
from core.action_result import ActionResult
from core.employees import actions
from tests.test_action_result import listener, no_proxy, refused_connection  # noqa: F401
from tests.test_file_tools import check_request

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("sandbox_runner_write_app", ROOT / "sandbox" / "runner.py")
sandbox_runner = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sandbox_runner)
A, B, C = "a" * 64, "b" * 64, "c" * 64


class Resp:
    def __init__(self, code, body):
        self.status_code, self._b = code, body

    def json(self):
        if isinstance(self._b, Exception):
            raise self._b
        return self._b


@pytest.fixture(autouse=True)
def _fresh_cache():
    file_access._cache.update({"at": 0.0, "names": [], "modes": {}})
    yield
    file_access._cache.update({"at": 0.0, "names": [], "modes": {}})


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("FILE_TOOLS_ENABLED", "true")
    monkeypatch.setenv("FILE_WRITE_ENABLED", "true")
    monkeypatch.setenv("SANDBOX_TOKEN", "t")
    grants = {"grants": [{"name": "notes", "mode": "write", "purpose": "use", "expires": None},
                         {"name": "ro", "mode": "read", "purpose": "use", "expires": None}]}
    monkeypatch.setattr(file_access.requests, "get", lambda *a, **k: Resp(200, grants))


def preview_ok(**kw):
    d = {"op": "preview", "exists": True, "old_size": 6, "new_size": 7, "old_sha256": A, "new_sha256": B,
         "identical": False, "added": 1, "removed": 1, "diff": "--- a/todo.txt\n+++ b/todo.txt\n-old\n+new!\n"}
    d.update(kw)
    return {"ok": True, "result": d}


def runner(monkeypatch, replies):
    """Fake runner: replies maps an op to (status, body). Records every call."""
    seen = []

    def fake_post(url, json=None, headers=None, timeout=None, allow_redirects=None):
        seen.append(json)
        code, body = replies[json["op"]]
        return Resp(code, body)
    monkeypatch.setattr(file_access.requests, "post", fake_post)
    return seen


# ---------------- the tool and its plan checks ----------------

def test_the_tool_needs_the_kill_switch_and_a_write_grant(on, monkeypatch):
    assert "write_file" in actions.available_tools()
    monkeypatch.delenv("FILE_WRITE_ENABLED")
    assert "write_file" not in actions.available_tools() and "preview_change" in actions.available_tools()
    monkeypatch.setenv("FILE_WRITE_ENABLED", "true")
    file_access._cache.update({"at": 0.0})
    only_read = {"grants": [{"name": "ro", "mode": "read", "purpose": "use", "expires": None}]}
    monkeypatch.setattr(file_access.requests, "get", lambda *a, **k: Resp(200, only_read))
    assert "write_file" not in actions.available_tools()


def plan(content, target="notes"):
    return actions._validate_plan({"tool": "write_file", "target": target, "content": content}, actions.available_tools())


def test_a_good_plan_and_the_bad_ones(on, monkeypatch):
    p = plan("todo.txt\nnew text\n")
    assert p["channel"] == "files_write" and p["target"] == "notes" and p["content"] == "todo.txt\nnew text"
    assert plan("todo.txt\nx", target="ro") is None and plan("todo.txt\nx", target="nope") is None
    assert plan("../x\ntext") is None and plan("/etc/passwd\ntext") is None and plan("a\\b\ntext") is None
    assert plan("todo.txt\n" + "x" * 2000) is None  # never silently cut
    assert plan("todo.txt") is None and plan("todo.txt\n   \n") is None  # no empty file by accident
    monkeypatch.delenv("FILE_WRITE_ENABLED")
    assert plan("todo.txt\nx") is None


def test_it_is_outbound_style_and_not_external_content():
    assert "write_file" in agent_loop.OUTBOUND_TOOLS and "write_file" not in agent_loop.TAINTING_TOOLS


# ---------------- the preview bound to the action ----------------

def test_preview_raw_returns_the_dict_and_sends_only_op_grant_path_text(on, monkeypatch):
    seen = runner(monkeypatch, {"preview": (200, preview_ok())})
    d, why = file_access.preview_raw("notes", "todo.txt", "new!")
    assert why is None and d["new_sha256"] == B
    assert seen == [{"op": "preview", "grant": "notes", "path": "todo.txt", "text": "new!"}]


@pytest.mark.parametrize("grant,rel,text", [("ro", "a.txt", "x"), ("nope", "a.txt", "x"), ("notes", "../a", "x"),
                                            ("notes", "a.txt", "  ")])
def test_preview_raw_refuses_bad_input_without_a_call(on, monkeypatch, grant, rel, text):
    seen = runner(monkeypatch, {})
    d, why = file_access.preview_raw(grant, rel, text)
    assert d is None and why and seen == []


def test_preview_raw_refuses_an_incomplete_preview_and_runner_errors(on, monkeypatch):
    runner(monkeypatch, {"preview": (200, preview_ok(new_sha256="short"))})
    assert file_access.preview_raw("notes", "a.txt", "x")[0] is None
    runner(monkeypatch, {"preview": (200, {"ok": False, "error": "that is a binary file"})})
    assert file_access.preview_raw("notes", "a.txt", "x") == (None, "that is a binary file")


class _Cur:
    inserts = []
    rows = []

    def execute(self, sql, params=None):
        if sql.lstrip().upper().startswith("INSERT"):
            _Cur.inserts.append(params)

    def fetchone(self):
        return ("stored",)          # INSERT ... RETURNING action_id: a row came back, so the action was stored

    def fetchall(self):
        return _Cur.rows

    def close(self):
        pass


class _Conn:
    def cursor(self):
        return _Cur()

    def commit(self):
        pass

    def close(self):
        pass


@pytest.fixture
def gate(monkeypatch):
    _Cur.inserts, _Cur.rows = [], []
    state = {"mode": "full"}
    monkeypatch.setattr(autonomy, "get_autonomy_settings", lambda: {
        "mode": state["mode"], "actions": [], "channels": [], "approval_channel": "", "approval_target": ""})
    monkeypatch.setattr(autonomy, "get_connection", lambda: _Conn())
    monkeypatch.setattr(autonomy, "request_approval", lambda *a, **k: None)

    def boom(*a, **k):
        raise AssertionError("a write must not run without approval")
    monkeypatch.setattr(autonomy, "_send_via_channel", boom)
    return state


def propose(content="todo.txt\nnew!"):
    return autonomy.execute_or_request(action_type="write_file", channel="files_write", target="notes", content=content)


@pytest.mark.parametrize("mode", ["full", "semi"])
def test_a_write_always_waits_for_approval_and_stores_the_bound_preview(on, gate, monkeypatch, mode):
    gate["mode"] = mode
    runner(monkeypatch, {"preview": (200, preview_ok())})
    res = propose()
    assert res["status"] == "pending_approval"
    stored = json.loads(_Cur.inserts[0][4])
    assert stored["path"] == "todo.txt" and stored["base"] == A and stored["new"] == B and stored["text"] == "new!"
    assert "+new!" in stored["diff"] and stored["added"] == 1 and stored["removed"] == 1


def test_a_new_file_has_base_dash(on, gate, monkeypatch):
    runner(monkeypatch, {"preview": (200, preview_ok(exists=False, old_sha256=None, old_size=None))})
    propose()
    assert json.loads(_Cur.inserts[0][4])["base"] == "-"


def test_identical_or_refused_previews_create_no_pending_action(on, gate, monkeypatch):
    runner(monkeypatch, {"preview": (200, preview_ok(identical=True, new_sha256=A))})
    res = propose()
    assert res["status"] == "skipped" and "identical" in res["result"] and _Cur.inserts == []
    runner(monkeypatch, {"preview": (403, {"error": "this grant is read-only"})})
    res = propose()
    assert res["status"] == "skipped" and "read-only" in res["result"] and _Cur.inserts == []


def test_autonomy_off_asks_the_runner_nothing(on, gate, monkeypatch):
    gate["mode"] = "off"
    seen = runner(monkeypatch, {})
    assert propose()["status"] == "skipped" and seen == []


# ---------------- what people read, what is logged ----------------

BOUND = json.dumps({"path": "todo.txt", "base": A, "new": B, "text": "SECRET-NEW-TEXT", "exists": True,
                    "added": 2, "removed": 1, "diff": "-old\n+new!\n" + "+x\n" * 600})


def test_the_approval_text_shows_path_counts_hashes_and_a_short_diff():
    s = autonomy._approval_preview("files_write", BOUND)
    assert "todo.txt" in s and "replaces an existing file" in s and "2 lines added, 1 removed" in s
    assert A[:16] in s and B[:16] in s and "+new!" in s and len(s) < 1200
    new = json.dumps(dict(json.loads(BOUND), base="-"))
    assert "creates a new file" in autonomy._approval_preview("files_write", new)


def test_other_channels_keep_the_old_300_character_preview():
    assert autonomy._approval_preview("slack", "x" * 500) == "x" * 300
    assert autonomy._approval_preview("files_write", "not json") == "not json"


def test_the_pending_list_carries_a_display_field(monkeypatch):
    _Cur.inserts, _Cur.rows = [], [("ABCD1234", "write_file", "files_write", "notes", BOUND, "", None,
                                    datetime.datetime(2026, 11, 13, tzinfo=datetime.timezone.utc)),
                                   ("EFGH5678", "send_slack", "slack", "x", "hello", "", None, None)]
    monkeypatch.setattr(autonomy, "get_connection", lambda: _Conn())
    got = autonomy.list_pending()
    assert "2 lines added" in got[0]["display"] and got[0]["content"] == BOUND
    assert got[1]["display"] == "hello"


def test_the_log_and_learning_keep_no_file_text():
    s = autonomy._log_content("files_write", BOUND)
    assert "SECRET-NEW-TEXT" not in s and "todo.txt" in s and A[:16] in s
    assert autonomy._log_content("slack", "hello") == "hello"
    assert autonomy._log_content("files_write", "not json") == "not json"


def test_the_dashboard_prefers_the_display_field():
    assert 'p.display || p.content' in (ROOT / "core" / "office_static" / "app.js").read_text()


# ---------------- the write itself ----------------

def test_dispatch_and_the_exact_call_to_the_runner(on, monkeypatch):
    body = {"ok": True, "result": {"op": "write", "changed": True, "created": False, "old_sha256": A, "new_sha256": B,
                                   "bytes": 4, "trash": ".ragleap-trash/20261113T0101-ab/todo.txt"}}
    seen = runner(monkeypatch, {"write": (200, body)})
    emitted = []
    from core import audit
    monkeypatch.setattr(audit, "emit", lambda ev, **f: emitted.append((ev, f)))
    out = autonomy._send_via_channel("files_write", "notes", BOUND)
    assert seen == [{"op": "write", "grant": "notes", "path": "todo.txt", "text": "SECRET-NEW-TEXT",
                     "expect_sha256": A, "new_sha256": B}]
    assert out.startswith("File written: file replaced") and ".ragleap-trash" in out and "SECRET-NEW-TEXT" not in out
    assert emitted[0][0] == "file_write" and emitted[0][1]["old_sha256"] == A and "text" not in emitted[0][1]


def test_the_whole_request_of_a_write(on, monkeypatch):
    check_request(monkeypatch, lambda: file_access.write_file("notes", BOUND),
                  {"op": "write", "grant": "notes", "path": "todo.txt", "text": "SECRET-NEW-TEXT", "expect_sha256": A, "new_sha256": B})


def test_a_new_file_is_reported_as_created(on, monkeypatch):
    body = {"ok": True, "result": {"op": "write", "changed": True, "created": True, "old_sha256": None, "new_sha256": B}}
    runner(monkeypatch, {"write": (200, body)})
    new = json.dumps(dict(json.loads(BOUND), base="-"))
    assert "new file created" in file_access.write_file("notes", new)


@pytest.mark.parametrize("reply,want", [
    ((403, {"error": "writing is off"}), "writing is off"),
    ((403, {"error": "this grant is read-only"}), "read-only"),
    ((200, {"ok": False, "error": "the file changed since the preview"}), "changed since the preview"),
    ((200, {"ok": False, "error": "the trash is full; the owner must empty it"}), "trash is full"),
    ((429, {}), "busy"),
])
def test_runner_refusals_are_plain_and_say_nothing_was_written(on, monkeypatch, reply, want):
    runner(monkeypatch, {"write": reply})
    out = file_access.write_file("notes", BOUND)
    assert out.startswith("File write: nothing was written") and want in out


def test_an_invalid_approved_action_is_refused_without_a_call(on, monkeypatch):
    seen = runner(monkeypatch, {})
    bad = [json.dumps(dict(json.loads(BOUND), base="zz")), json.dumps(dict(json.loads(BOUND), new="1")),
           json.dumps(dict(json.loads(BOUND), path="../x")), json.dumps(dict(json.loads(BOUND), text=5)), "nope", "[]"]
    for b in bad:
        assert "refused (the approved action is not valid)" in file_access.write_file("notes", b)
    assert "refused" in file_access.write_file("ro", BOUND) and "refused" in file_access.write_file("nope", BOUND)
    assert seen == []


def test_with_the_kill_switch_off_an_approved_write_is_refused(on, monkeypatch):
    seen = runner(monkeypatch, {})
    monkeypatch.delenv("FILE_WRITE_ENABLED")
    assert "not enabled" in file_access.write_file("notes", BOUND) and seen == []


def test_a_runner_crash_never_raises(on, monkeypatch):
    def crash(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(file_access.requests, "post", crash)
    out = file_access.write_file("notes", BOUND)
    assert "may or may not have been written" in out and "nothing was written" not in out


# ---------------- what became of the file: typed results ----------------

FAILED = "failed; see server logs"


def answering(monkeypatch, answer):
    """The runner gives this answer to every call: a response, or an exception to raise. Returns the list of calls."""
    seen = []

    def fake_post(url, json=None, **kwargs):
        seen.append(json)
        if isinstance(answer, Exception):
            raise answer
        return answer
    monkeypatch.setattr(file_access.requests, "post", fake_post)
    return seen


@pytest.fixture
def audited(monkeypatch):
    """The audit events a write or a delete emits itself (file_write, file_delete)."""
    from core import audit
    events = []
    monkeypatch.setattr(audit, "emit", lambda event, **fields: events.append((event, fields)))
    return events


def said(error, **extra):
    """The runner ran its script, and the script stopped with this error."""
    return Resp(200, {"ok": False, "error": error, **extra})


def not_json():
    return ValueError("Expecting value: line 1 column 1 (char 0)")


# name, answer of the runner to a call that changes a file, effect, reason, what is said about it
CHANGE_ANSWERS = [
    # refused before the runner touched anything
    ("429", Resp(429, {}), "not_run", "sandbox_busy", "the sandbox is busy, try again"),
    ("400", Resp(400, {"error": "body must be JSON"}), "not_run", "sandbox_rejected", "body must be JSON"),
    ("403", Resp(403, {"error": "writing is off"}), "not_run", "sandbox_rejected", "writing is off"),
    ("404", Resp(404, {"error": "unknown or expired grant"}), "not_run", "sandbox_rejected", "unknown or expired grant"),
    ("403 without a reason", Resp(403, {}), "not_run", "sandbox_rejected", "refused"),
    ("403 with a long reason", Resp(403, {"error": "x" * 200}), "not_run", "sandbox_rejected", "x" * 120),
    ("401", Resp(401, {"error": "unauthorized"}), "not_run", "sandbox_rejected", FAILED),
    ("413", Resp(413, {"error": "bad body size"}), "not_run", "sandbox_rejected", FAILED),
    ("connect timeout", real_requests.exceptions.ConnectTimeout("no answer"), "not_run", "sandbox_unreachable", FAILED),
    # the request was received, or may have been, and no answer says that nothing changed
    ("read timeout", real_requests.exceptions.ReadTimeout("no answer"), "unknown", "outcome_unknown", FAILED),
    ("connection lost", real_requests.exceptions.ConnectionError("reset by peer"), "unknown", "outcome_unknown", FAILED),
    ("builtin connection error", ConnectionError("down"), "unknown", "outcome_unknown", FAILED),
    ("any other exception", RuntimeError("boom"), "unknown", "outcome_unknown", FAILED),
    ("500", Resp(500, {"error": "sandbox error"}), "unknown", "outcome_unknown", FAILED),
    ("503", Resp(503, {}), "unknown", "outcome_unknown", FAILED),
    ("302", Resp(302, {}), "unknown", "outcome_unknown", FAILED),
    ("403, not JSON", Resp(403, not_json()), "unknown", "outcome_unknown", FAILED),
    ("200, not JSON", Resp(200, not_json()), "unknown", "outcome_unknown", FAILED),
    ("200, a list", Resp(200, [1]), "unknown", "outcome_unknown", FAILED),
    ("200, null", Resp(200, None), "unknown", "outcome_unknown", FAILED),
    ("200, an empty object", Resp(200, {}), "unknown", "outcome_unknown", "could not do it"),
    ("container timeout", said("timed out"), "unknown", "timed_out", "timed out"),
    ("out of memory", said("out of memory"), "unknown", "outcome_unknown", "out of memory"),
    ("script crash", said("could not read (exit 1)"), "unknown", "outcome_unknown", "could not read (exit 1)"),
    ("an error that is not on the list", said("something new"), "unknown", "outcome_unknown", "something new"),
    ("a listed error with more text", said("the file changed since the preview, perhaps"), "unknown", "outcome_unknown",
     "the file changed since the preview, perhaps"),
    ("a long error", said("y" * 200), "unknown", "outcome_unknown", "y" * 150),
]
ANSWER_IDS = [a[0] for a in CHANGE_ANSWERS]


def check_outcome(r, label, done, effect, reason, why):
    """r is the typed result of a change that is not known to have happened, and its text claims no more than that."""
    assert autonomy.result_failed(r) == reason
    assert isinstance(r, ActionResult) and r.effect == effect
    assert r == label + {"not_run": f": nothing was {done} ({why})",
                         "unknown": f": outcome unknown; the file may or may not have been {done} ({why})"}[effect]


@pytest.mark.parametrize("name,answer,effect,reason,why", CHANGE_ANSWERS, ids=ANSWER_IDS)
def test_each_answer_of_the_runner_says_what_became_of_a_write(on, monkeypatch, caplog, audited, name, answer, effect, reason, why):
    seen = answering(monkeypatch, answer)
    check_outcome(file_access.write_file("notes", BOUND), "File write", "written", effect, reason, why)
    assert len(seen) == 1 and audited == []
    assert bool([r for r in caplog.records if r.name == "core.file_access"]) is (why == FAILED)      # "see server logs" is true


@pytest.mark.parametrize("name,answer,_effect,_reason,why", CHANGE_ANSWERS, ids=ANSWER_IDS)
def test_preview_raw_keeps_its_plain_reasons(on, monkeypatch, name, answer, _effect, _reason, why):
    answering(monkeypatch, answer)
    assert file_access.preview_raw("notes", "a.txt", "x") == (None, why)


# What the writer script (sandbox/runner.py) says when it stopped before it replaced the file, and what it says after, or at a point that
# does not show which.
BEFORE_THE_WRITE = [
    "not a file", "that path is not allowed", "a symbolic link is in that path", "that path is outside the granted folder",
    "the folder does not exist", "that file is too large to change (limit 200000 bytes)", "that is a binary file",
    "that file is not UTF-8 text", "the file exists now; preview again", "the file changed since the preview",
    "the file is gone; preview again", "the text is not the text that was previewed", "the trash folder is not usable",
    "the trash is full; the owner must empty it", "the file changed while writing; nothing was replaced"]
NOT_BEFORE_THE_WRITE = ["the file does not match after writing; check the trash", "could not write: PermissionError"]


def script_errors(script):
    """Every error text in a runner script, with its size limit filled in. The class name after a colon is left out."""
    return {t.replace("%d", str(sandbox_runner.PREVIEW_OLD_MAX)) for t in re.findall(r'"error": "([^"]+)"', script)}


def check_every_error_is_classed(script, before, not_before, change):
    """`before` and `not_before` are all the errors of the script, the script raises nothing after `change`, and only `before` is certain."""
    assert script_errors(script) == set(before) | {re.sub(r"(could not \w+: ).*", r"\1", t) for t in not_before}
    assert script.count(change) == 1 and script.rindex("raise RuntimeError") < script.index(change)
    certain = getattr(file_access, "UNCHANGED_ERRORS", frozenset())
    assert set(before) <= certain
    assert not set(not_before) & certain


def test_every_error_of_the_writer_is_on_the_right_side_of_the_change():
    check_every_error_is_classed(sandbox_runner.FILE_WRITER, BEFORE_THE_WRITE, NOT_BEFORE_THE_WRITE, "os.replace(tmp, target)")


@pytest.mark.parametrize("error", BEFORE_THE_WRITE)
def test_an_error_before_the_file_is_replaced_says_nothing_was_written(on, monkeypatch, audited, error):
    answering(monkeypatch, said(error))
    check_outcome(file_access.write_file("notes", BOUND), "File write", "written", "not_run", "sandbox_rejected", error)
    assert audited == []


@pytest.mark.parametrize("error", NOT_BEFORE_THE_WRITE)
def test_an_error_that_can_follow_the_replace_does_not_say_that_nothing_was_written(on, monkeypatch, audited, error):
    answering(monkeypatch, said(error))
    check_outcome(file_access.write_file("notes", BOUND), "File write", "written", "unknown", "outcome_unknown", error)
    assert audited == []


@pytest.mark.parametrize("result", [None, [1], {}, {"op": "write", "created": True}, {"op": "write", "changed": "yes"}],
                         ids=["none", "a list", "empty", "no changed field", "changed is not a yes or no"])
def test_an_answer_that_does_not_say_whether_the_file_changed_is_unknown(on, monkeypatch, caplog, audited, result):
    answering(monkeypatch, Resp(200, {"ok": True, "result": result}))
    check_outcome(file_access.write_file("notes", BOUND), "File write", "written", "unknown", "outcome_unknown", FAILED)
    assert audited == [] and [r for r in caplog.records if r.name == "core.file_access"]


# ---- real errors of the HTTP library, over loopback ----

def not_answered(monkeypatch, listener, hold, call):  # noqa: F811
    """Make the call to a server that reads the whole request and then closes the connection, or holds it until the call times out.
    Returns the result and the request."""
    if hold:
        monkeypatch.setattr(file_access, "HTTP_TIMEOUT", 0.5)
    seen = listener(hold=hold)
    r = call()
    deadline = time.monotonic() + 10
    while not seen and time.monotonic() < deadline:                    # on a busy machine the server can read after the call gave up
        time.sleep(0.01)
    return r, b"".join(seen)


def test_a_refused_connection_is_a_write_that_did_not_happen(on, monkeypatch):
    answering(monkeypatch, refused_connection())
    check_outcome(file_access.write_file("notes", BOUND), "File write", "written", "not_run", "sandbox_unreachable", FAILED)


@pytest.mark.parametrize("hold", [False, True], ids=["connection closed", "read timeout"])
def test_a_write_whose_request_was_received_and_not_answered_is_unknown(on, monkeypatch, listener, hold):  # noqa: F811
    r, request = not_answered(monkeypatch, listener, hold, lambda: file_access.write_file("notes", BOUND))
    assert b"SECRET-NEW-TEXT" in request
    check_outcome(r, "File write", "written", "unknown", "outcome_unknown", FAILED)


# ---- refused in the app ----

INVALID = "refused (the approved action is not valid)"
NO_GRANT = "refused (unknown grant or the grant is read-only)"


def changed_bound(bound, **fields):
    return json.dumps(dict(json.loads(bound), **fields))


@pytest.mark.parametrize("grant,content,reason,text", [
    ("notes", "nope", "refused_input", INVALID),
    ("notes", "[]", "refused_input", INVALID),
    ("notes", changed_bound(BOUND, path=None), "refused_input", INVALID),
    ("notes", changed_bound(BOUND, path="../x"), "refused_input", INVALID),
    ("notes", changed_bound(BOUND, text=5), "refused_input", INVALID),
    ("notes", changed_bound(BOUND, base="zz"), "refused_input", INVALID),
    ("notes", changed_bound(BOUND, new="1"), "refused_input", INVALID),
    ("ro", BOUND, "refused_target", NO_GRANT),
    ("nope", BOUND, "refused_target", NO_GRANT),
    (None, BOUND, "refused_target", NO_GRANT),
], ids=["not JSON", "not an object", "no path", "bad path", "text", "base", "new", "read grant", "unknown grant", "no grant"])
def test_a_write_refused_in_the_app_is_typed_and_makes_no_call(on, monkeypatch, audited, grant, content, reason, text):
    seen = answering(monkeypatch, RuntimeError("not expected"))
    r = file_access.write_file(grant, content)
    assert autonomy.result_failed(r) == reason and r.effect == "not_run"
    assert r == "File write: " + text and seen == [] and audited == []


def test_a_write_with_the_switch_off_is_typed(on, monkeypatch):
    seen = answering(monkeypatch, RuntimeError("not expected"))
    monkeypatch.delenv("FILE_WRITE_ENABLED")
    r = file_access.write_file("notes", BOUND)
    assert autonomy.result_failed(r) == "not_enabled" and r.effect == "not_run"
    assert r == "File write: refused (writing files is not enabled)" and seen == []


# ---- done ----

LONG_PATH, LONG_TRASH = "p" * 250, ".ragleap-trash/x/" + "t" * 250

# path, answer of the runner, the whole text, the fields of the file_write event (None: no event)
WRITES = [
    ("build: failed", {"changed": True, "created": False, "old_sha256": A, "new_sha256": B, "trash": ".ragleap-trash/x/build: failed"},
     ["File written: file replaced", "grant notes, file build: failed", f"old sha256 {A[:16]}; new sha256 {B[:16]}",
      "The old version was kept in the folder's trash: .ragleap-trash/x/build: failed"],
     {"grant": "notes", "path": "build: failed", "old_sha256": A, "new_sha256": B, "created": False, "trash": ".ragleap-trash/x/build: failed"}),
    ("new.txt", {"changed": True, "created": True, "old_sha256": None, "new_sha256": B, "trash": None},
     ["File written: new file created", "grant notes, file new.txt", f"old sha256 -; new sha256 {B[:16]}"],
     {"grant": "notes", "path": "new.txt", "old_sha256": None, "new_sha256": B, "created": True, "trash": None}),
    (LONG_PATH, {"changed": True, "created": False, "old_sha256": A, "new_sha256": B, "trash": LONG_TRASH},
     ["File written: file replaced", f"grant notes, file {LONG_PATH}", f"old sha256 {A[:16]}; new sha256 {B[:16]}",
      f"The old version was kept in the folder's trash: {LONG_TRASH[:160]}"],
     {"grant": "notes", "path": LONG_PATH[:200], "old_sha256": A, "new_sha256": B, "created": False, "trash": LONG_TRASH[:160]}),
    ("todo.txt", {"changed": False, "created": False, "old_sha256": A, "new_sha256": A, "trash": None},
     ["File write: no change, the file already had this text", "grant notes, file todo.txt"], None),
]


@pytest.mark.parametrize("path,result,lines,event", WRITES, ids=["replaced", "created", "long names", "no change"])
def test_a_write_that_worked_is_done_and_audited_whatever_the_file_is_called(on, monkeypatch, audited, path, result, lines, event):
    answering(monkeypatch, Resp(200, {"ok": True, "result": result}))
    r = file_access.write_file("notes", changed_bound(BOUND, path=path))
    assert autonomy.result_failed(r) is None
    assert isinstance(r, ActionResult) and r.effect == "done"
    assert r.splitlines() == lines
    assert audited == ([("file_write", event)] if event else [])
