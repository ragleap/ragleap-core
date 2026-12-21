"""#729: the create_office_file tool at the gate, in the planner, and on the download route.
Needs a Postgres DB with db/schema.sql applied (same convention as tests/test_autonomy.py)."""
import json
import logging
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core import api as api_module
from core import autonomy
from core import office_files as of
from core import permissions as perm
from core.employees import actions
from core.employees._db import get_connection

SPEC = json.dumps({"kind": "docx", "title": "T", "blocks": [{"type": "paragraph", "text": "hello"}]})


@pytest.fixture(autouse=True)
def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("OFFICE_FILES_ENABLED", "true")
    monkeypatch.setenv("OFFICE_FILES_DIR", str(tmp_path / "out"))
    conn = get_connection()
    try:
        cur = conn.cursor()
        for t in ("autonomy_settings", "autonomy_pending", "autonomy_log"):
            cur.execute(f"DELETE FROM {t}")
        conn.commit()
        cur.close()
    finally:
        conn.close()
    return tmp_path / "out"


def _files(folder):
    return [n for n in os.listdir(folder) if of.NAME_RE.fullmatch(n)] if folder.exists() else []


# ---- the gate ----

def test_semi_mode_needs_approval_and_builds_nothing_before_it(_env):
    autonomy.set_autonomy(mode="semi", actions=[], channels=[], approval_channel="telegram", approval_target="")
    res = autonomy.execute_or_request(action_type="create_office_file", channel="office_file", target="", content=SPEC)
    assert res["status"] == "pending_approval"
    assert _files(_env) == []


def test_an_approved_request_builds_the_file(_env):
    autonomy.set_autonomy(mode="semi", actions=[], channels=[], approval_channel="telegram", approval_target="")
    res = autonomy.execute_or_request(action_type="create_office_file", channel="office_file", target="", content=SPEC)
    reply = autonomy.process_approval_response(f"YES {res['action_id']}")
    assert reply is not None and len(_files(_env)) == 1


def test_off_mode_builds_nothing(_env):
    autonomy.set_autonomy(mode="off", actions=[], channels=[], approval_channel="telegram", approval_target="")
    res = autonomy.execute_or_request(action_type="create_office_file", channel="office_file", target="", content=SPEC)
    assert res["status"] != "executed" and _files(_env) == []


def test_the_executor_refuses_when_the_flag_is_off(monkeypatch, _env):
    monkeypatch.delenv("OFFICE_FILES_ENABLED")
    assert "not enabled" in of.create_office_file(SPEC) and _files(_env) == []


# ---- what the gate and the owner are told about a file that was not made ----

def _boom(spec, path):
    raise RuntimeError("x")


# name, what goes wrong, effect, reason
NOT_MADE = [
    ("flag off", lambda mp: mp.delenv("OFFICE_FILES_ENABLED"), "not_run", "not_enabled"),
    ("too large", lambda mp: mp.setattr(of, "MAX_FILE_BYTES", 10), "not_run", "too_large"),
    ("build error", lambda mp: mp.setitem(of._BUILDERS, "docx", _boom), "unknown", "outcome_unknown"),
]


def _outcomes(caplog):
    """The action_executed and action_error audit lines written so far."""
    lines = [json.loads(r.getMessage().split("AUDIT ", 1)[1]) for r in caplog.records if r.name == "ragleap.audit"]
    return [line for line in lines if line["audit"] in ("action_executed", "action_error")]


@pytest.mark.parametrize("name,setup,effect,reason", NOT_MADE, ids=[c[0] for c in NOT_MADE])
def test_full_mode_records_a_file_that_was_not_made_as_an_error(monkeypatch, caplog, _env, name, setup, effect, reason):
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    autonomy.set_autonomy(mode="full", actions=[], channels=[], approval_channel="telegram", approval_target="")
    setup(monkeypatch)
    res = autonomy.execute_or_request(action_type="create_office_file", channel="office_file", target="", content=SPEC)
    assert (res["status"], res.get("reason"), res.get("effect")) == ("error", reason, effect)
    (line,) = _outcomes(caplog)
    assert (line["audit"], line.get("reason"), line.get("effect")) == ("action_error", reason, effect)
    if effect == "not_run":
        assert _files(_env) == []


@pytest.mark.parametrize("name,setup,effect,reason", NOT_MADE + [("built", lambda mp: None, "done", None)],
                         ids=[c[0] for c in NOT_MADE] + ["built"])
def test_the_owner_is_told_what_became_of_an_approved_file(monkeypatch, caplog, _env, name, setup, effect, reason):
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    autonomy.set_autonomy(mode="semi", actions=[], channels=[], approval_channel="telegram", approval_target="")
    res = autonomy.execute_or_request(action_type="create_office_file", channel="office_file", target="", content=SPEC)
    assert res["status"] == "pending_approval"
    setup(monkeypatch)
    action_id = res["action_id"]
    reply = autonomy.process_approval_response(f"YES {action_id}")
    assert reply.split("\n", 1)[0] == {
        "not_run": f"Action {action_id} was approved, but it was NOT run ({reason}).",
        "unknown": f"Action {action_id} was approved, but its outcome is unknown ({reason}): it may have run. "
                   "Check before you ask for it again.",
        "done": f"Action {action_id} approved and executed.",
    }[effect]
    (line,) = _outcomes(caplog)
    assert line["action_id"] == action_id
    assert (line["audit"], line.get("reason"), line.get("effect")) == (
        ("action_executed", None, None) if effect == "done" else ("action_error", reason, effect))


# ---- the planner ----

def test_the_tool_is_offered_only_when_enabled(monkeypatch):
    assert "create_office_file" in actions.available_tools()
    monkeypatch.delenv("OFFICE_FILES_ENABLED")
    assert "create_office_file" not in actions.available_tools()


def test_the_model_never_chooses_the_target_or_name():
    tools = actions.available_tools()
    plan = {"tool": "create_office_file", "target": "../../etc/passwd", "content": SPEC}
    valid = actions._validate_plan(plan, tools)
    assert valid and valid["target"] == "" and valid["channel"] == "office_file"


def test_a_bad_or_oversized_spec_is_not_planned():
    tools = actions.available_tools()
    too_long = json.dumps({"kind": "docx", "blocks": [{"type": "paragraph", "text": "x" * 1000}] * 4})
    assert len(too_long) > 3500
    for content in ("not json", json.dumps({"kind": "exe"}), too_long, "   "):
        assert actions._validate_plan({"tool": "create_office_file", "content": content}, tools) is None


def test_the_other_tools_keep_the_old_content_cap():
    assert actions._CONTENT_CAPS == {"create_office_file": 3500} and actions.MAX_ACTION_CONTENT == 2000


# ---- permissions and the download route ----

def test_the_download_route_is_owner_only():
    assert perm.required_role("GET", "/office-files/{name}") == "owner"
    for role in ("viewer", "operator", "admin"):
        assert not perm.allows(role, perm.required_role("GET", "/office-files/{name}"))
    assert perm.allows("owner", "owner")


def test_download_needs_the_api_key_when_one_is_set(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "s3cret")
    assert TestClient(api_module.app).get("/office-files/" + "a" * 32 + ".docx").status_code == 401


def test_download_returns_an_attachment_with_a_fixed_type(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    name = of.create_office_file(SPEC).split("created: ")[1].split(" ")[0]
    r = TestClient(api_module.app).get("/office-files/" + name)
    assert r.status_code == 200
    assert r.headers["content-disposition"] == f'attachment; filename="{name}"'
    assert r.headers["content-type"] == of.CONTENT_TYPES["docx"]
    assert r.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize("name", ["a" * 32 + ".docx", "..%2F..%2Fetc%2Fpasswd", "x.docx", "a" * 32 + ".exe"])
def test_download_of_an_unknown_or_bad_name_is_404(name, monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", "")
    assert TestClient(api_module.app).get("/office-files/" + name).status_code == 404
