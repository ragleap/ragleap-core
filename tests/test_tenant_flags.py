"""Multi-tenant: product feature switches can differ per tenant. Only the operator sets them; a tenant's own admin cannot.
Real database; test rows are removed afterwards."""
import importlib
import uuid

import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import document_store, settings, tenant, tenants, users

REAL_TENANT_STATUS = True
P = "tflg-"
MARK = "pytest-tflg-"
SHARED = "shared-key-" + uuid.uuid4().hex
OP = {"x-api-key": SHARED}
MODULES = [("core.office_files", "OFFICE_FILES_ENABLED"), ("core.spellcheck", "SPELLCHECK_ENABLED"),
           ("core.report_templates", "REPORT_TEMPLATES_ENABLED"), ("core.citations", "RESEARCH_ENABLED"),
           ("core.sales_analysis", "SALES_ANALYSIS_ENABLED"), ("core.ad_drafts", "AD_DRAFTS_ENABLED"),
           ("core.memory_admin", "MEMORY_ADMIN_ENABLED"), ("core.channel_documents", "CHANNEL_DOCUMENTS_ENABLED")]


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


def _wipe():
    _sql("DELETE FROM app_settings WHERE key LIKE '%%\\_ENABLED' AND tenant_id LIKE %s", (P + "%",))
    _sql("DELETE FROM user_keys WHERE user_id IN (SELECT id FROM users WHERE name LIKE %s)", (MARK + "%",))
    _sql("DELETE FROM users WHERE name LIKE %s", (MARK + "%",))
    _sql("DELETE FROM tenants WHERE id LIKE %s", (P + "%",))
    settings.invalidate()
    tenant.forget_status()
    users._clear_cache()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    for _m, name in MODULES:
        monkeypatch.delenv(name, raising=False)
    _wipe()
    tenants.create(P + "a", "A")
    tenants.create(P + "b", "B")
    yield
    _wipe()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    monkeypatch.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)
    return TestClient(api_module.app)


def _owner_key(who, name):
    return {"x-api-key": tenants.create_owner(who, MARK + name)["key"]}


def _on(module, who):
    with tenant.use_tenant(who):
        return importlib.import_module(module).enabled()


@pytest.mark.parametrize("module,name", MODULES)
def test_a_switch_the_operator_turns_on_for_one_tenant_is_on_only_there(module, name):
    tenants.set_flags(P + "a", {name: "true"})
    assert _on(module, P + "a") is True
    assert _on(module, P + "b") is False and _on(module, "default") is False


@pytest.mark.parametrize("module,name", MODULES)
def test_a_switch_the_operator_turns_off_for_one_tenant_is_off_only_there(module, name, monkeypatch):
    monkeypatch.setenv(name, "true")
    tenants.set_flags(P + "a", {name: "false"})
    assert _on(module, P + "a") is False
    assert _on(module, P + "b") is True and _on(module, "default") is True


def test_the_environment_spelling_of_each_switch_is_kept(monkeypatch):
    monkeypatch.setenv("CHANNEL_DOCUMENTS_ENABLED", "Yes")
    monkeypatch.setenv("OFFICE_FILES_ENABLED", "yes")                    # only "true" turns this one on
    assert _on("core.channel_documents", P + "b") is True and _on("core.office_files", P + "b") is False
    monkeypatch.setenv("OFFICE_FILES_ENABLED", " TRUE ")
    assert _on("core.office_files", P + "b") is True


def test_flag_off_only_the_environment_counts_and_the_database_is_not_read(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    _sql("INSERT INTO app_settings (key, value, is_secret, tenant_id) VALUES ('OFFICE_FILES_ENABLED', 'true', false, %s)", (P + "a",))
    settings.invalidate()
    monkeypatch.setattr(settings, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError("settings read")))
    monkeypatch.setattr(settings, "_rows", lambda: (_ for _ in ()).throw(AssertionError("settings read")))
    for module, name in MODULES:
        assert importlib.import_module(module).enabled() is False
        monkeypatch.setenv(name, "true")
        assert importlib.import_module(module).enabled() is True
        monkeypatch.delenv(name)
    monkeypatch.undo()
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    assert not set(settings.FLAG_SETTINGS) & set(settings._spec())


def test_a_route_follows_the_tenants_switch(client):
    tenants.set_flags(P + "a", {"REPORT_TEMPLATES_ENABLED": "true"})
    ka, kb = _owner_key(P + "a", "ada"), _owner_key(P + "b", "bob")
    assert client.get("/report-templates", headers=ka).status_code == 200
    r = client.get("/report-templates", headers=kb)
    assert r.status_code == 404 and r.json() == {"detail": "Not enabled."}


def test_a_tenants_own_admin_cannot_switch_anything(client):
    key = _owner_key(P + "a", "olga")
    for value in ("true", "false", ""):
        r = client.put("/settings", headers=key, json={"values": {"OFFICE_FILES_ENABLED": value}})
        assert r.status_code == 403 and r.json() == {"detail": "Only the operator can change usage caps and feature switches."}
    with tenant.use_tenant(P + "a"):
        with pytest.raises(ValueError):
            settings.set_many({"SPELLCHECK_ENABLED": "true"})
    assert _sql("SELECT count(*) FROM app_settings WHERE key LIKE '%%\\_ENABLED'", fetch=True) == [(0,)]


def test_the_operator_may_switch_its_own_features_on_the_settings_page(client):
    r = client.put("/settings", headers=OP, json={"values": {"SPELLCHECK_ENABLED": "TRUE"}})
    assert r.status_code == 200 and r.json()["updated"] == ["SPELLCHECK_ENABLED"]
    assert settings.get("SPELLCHECK_ENABLED") == "true" and _on("core.spellcheck", "default") is True
    _sql("DELETE FROM app_settings WHERE key = 'SPELLCHECK_ENABLED' AND tenant_id = 'default'")
    settings.invalidate()


def test_the_operator_sets_reads_and_clears_a_tenants_switches_by_route(client, monkeypatch):
    monkeypatch.setenv("SPELLCHECK_ENABLED", "true")
    r = client.put("/tenants/%sa/flags" % P, headers=OP, json={"values": {"OFFICE_FILES_ENABLED": "True", "SPELLCHECK_ENABLED": "false"}})
    assert r.status_code == 200 and r.json() == {"tenant": P + "a", "updated": ["OFFICE_FILES_ENABLED", "SPELLCHECK_ENABLED"]}
    flags = client.get("/tenants/%sa/flags" % P, headers=OP).json()["flags"]
    assert flags["OFFICE_FILES_ENABLED"] == {"value": "true", "source": "dashboard"}
    assert flags["SPELLCHECK_ENABLED"] == {"value": "false", "source": "dashboard"}
    assert flags["RESEARCH_ENABLED"] == {"value": "", "source": "default"}
    assert client.get("/tenants/%sb/flags" % P, headers=OP).json()["flags"]["SPELLCHECK_ENABLED"] == {"value": "true", "source": "env"}
    assert client.put("/tenants/%sa/flags" % P, headers=OP, json={"values": {"SPELLCHECK_ENABLED": ""}}).status_code == 200
    assert _on("core.spellcheck", P + "a") is True                       # back to the environment default


@pytest.mark.parametrize("values", [
    {}, {"OFFICE_FILES_ENABLED": "yes"}, {"OFFICE_FILES_ENABLED": "1"}, {"OFFICE_FILES_ENABLED": "maybe"},
    {"FILE_WRITE_ENABLED": "true"}, {"CODE_EXEC_ENABLED": "true"}, {"SUBAGENTS_ENABLED": "true"}, {"AGENT_LOOP_ENABLED": "true"},
    {"BUDGET_DAILY_TOKENS": "5"}, {"NOPE_ENABLED": "true"}, {"OFFICE_FILES_ENABLED": "true", "SHELL_EXEC_ENABLED": "true"}])
def test_bad_switches_and_the_safety_switches_are_refused_and_nothing_is_saved(client, values):
    r = client.put("/tenants/%sa/flags" % P, headers=OP, json={"values": values})
    assert r.status_code == 400
    assert _sql("SELECT count(*) FROM app_settings WHERE tenant_id = %s", (P + "a",), fetch=True) == [(0,)]


def test_unknown_tenant_and_only_the_operator(client):
    assert client.put("/tenants/%snope/flags" % P, headers=OP, json={"values": {"OFFICE_FILES_ENABLED": "true"}}).status_code == 404
    key = _owner_key(P + "a", "tina")
    for method, body in (("get", None), ("put", {"values": {"OFFICE_FILES_ENABLED": "true"}})):
        r = getattr(client, method)("/tenants/%sa/flags" % P, headers=key, **({"json": body} if body else {}))
        assert r.status_code == 403 and r.json() == {"detail": "Only the operator can manage tenants."}
    with tenant.use_tenant("default"):
        viewer = users.create_user(MARK + "vera", "viewer")
        vkey = {"x-api-key": users.create_key(viewer["id"])["key"]}
    assert client.put("/tenants/%sa/flags" % P, headers=vkey, json={"values": {"OFFICE_FILES_ENABLED": "true"}}).status_code == 403
    assert client.get("/tenants/%sa/flags" % P).status_code == 401
    assert _sql("SELECT count(*) FROM app_settings WHERE tenant_id = %s", (P + "a",), fetch=True) == [(0,)]


def test_flag_off_the_switch_routes_are_not_there(client, monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert client.get("/tenants/%sa/flags" % P, headers=OP).json() == {"detail": "Not enabled."}
    assert client.put("/tenants/%sa/flags" % P, headers=OP, json={"values": {"OFFICE_FILES_ENABLED": "true"}}).status_code == 404
