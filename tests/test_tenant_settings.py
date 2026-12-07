"""Multi-tenant: dashboard settings, API keys included, belong to a tenant. Each tenant has its own values and its own cache;
a tenant never reads or clears another tenant's setting. Real database (db/schema.sql applied); test rows are removed afterwards."""
import uuid

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from core import api as api_module
from core import document_store, settings, tenant, users

MARK = "pytest-tset-"
SHARED = "shared-key-" + uuid.uuid4().hex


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


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.delenv("OLLAMA_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    _sql("DELETE FROM app_settings WHERE tenant_id IN ('acme', 'beta') OR key IN ('OLLAMA_MODEL', 'OPENAI_API_KEY')")
    settings.invalidate()
    users._clear_cache()
    yield
    _sql("DELETE FROM app_settings WHERE tenant_id IN ('acme', 'beta') OR key IN ('OLLAMA_MODEL', 'OPENAI_API_KEY')")
    _sql("DELETE FROM user_keys WHERE user_id IN (SELECT id FROM users WHERE name LIKE %s)", (MARK + "%",))
    _sql("DELETE FROM users WHERE name LIKE %s", (MARK + "%",))
    settings.invalidate()
    users._clear_cache()


def test_a_value_and_a_secret_belong_to_the_tenant_that_set_them():
    with tenant.use_tenant("acme"):
        settings.set_many({"OLLAMA_MODEL": "m-acme", "OPENAI_API_KEY": "sk-acme-secret"})
        assert settings.get("OLLAMA_MODEL") == "m-acme" and settings.get("OPENAI_API_KEY") == "sk-acme-secret"
    with tenant.use_tenant("beta"):                       # straight after, inside the cache window
        assert settings.get("OLLAMA_MODEL") == "" and settings.get("OPENAI_API_KEY") == ""
        assert settings.source("OLLAMA_MODEL") == "default"
        d = {x["name"]: x for x in settings.describe()}
        assert d["OPENAI_API_KEY"]["is_set"] is False and d["OLLAMA_MODEL"]["is_set"] is False
    assert settings.get("OLLAMA_MODEL") == "" and settings.get("OPENAI_API_KEY") == ""      # the default tenant too
    with tenant.use_tenant("acme"):
        assert settings.get("OLLAMA_MODEL") == "m-acme"


@pytest.mark.xfail(strict=True, reason="until step 4b drops app_settings_pkey (key), two tenants cannot hold the same setting name; "
                                       "step 4b must remove this marker (the test then passes)")
def test_each_tenant_has_its_own_value_for_the_same_name():
    with tenant.use_tenant("acme"):
        settings.set_many({"OLLAMA_MODEL": "m-acme"})
    with tenant.use_tenant("beta"):
        settings.set_many({"OLLAMA_MODEL": "m-beta"})
        assert settings.get("OLLAMA_MODEL") == "m-beta"
    with tenant.use_tenant("acme"):
        assert settings.get("OLLAMA_MODEL") == "m-acme"


def test_the_cache_holds_only_the_tenants_own_rows():
    with tenant.use_tenant("acme"):
        settings.set_many({"OLLAMA_MODEL": "m-acme"})
        assert list(settings._rows()) == ["OLLAMA_MODEL"]
    with tenant.use_tenant("beta"):
        assert settings._rows() == {}
    with tenant.use_tenant("acme"):
        assert list(settings._rows()) == ["OLLAMA_MODEL"]
    assert set(settings._cache) == {"acme", "beta"}


def test_removing_a_value_removes_only_this_tenants_row():
    with tenant.use_tenant("acme"):
        settings.set_many({"OLLAMA_MODEL": "m-acme"})
    with tenant.use_tenant("beta"):
        settings.set_many({"OLLAMA_MODEL": None})                 # beta clears a name it never set; acme's row must stay
        assert settings.get("OLLAMA_MODEL") == ""
    assert _sql("SELECT tenant_id, value FROM app_settings WHERE key = 'OLLAMA_MODEL' AND tenant_id IN ('acme', 'beta')", fetch=True) \
        == [("acme", "m-acme")]
    with tenant.use_tenant("acme"):
        assert settings.get("OLLAMA_MODEL") == "m-acme"


def test_invalidate_clears_every_tenants_cache():
    for who in ("acme", "beta"):
        with tenant.use_tenant(who):
            settings._rows()
    assert {"acme", "beta"} <= set(settings._cache)
    settings.invalidate()
    assert settings._cache == {}


def test_flag_off_the_settings_work_as_before(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    settings.set_many({"OLLAMA_MODEL": "m1"})
    assert settings.get("OLLAMA_MODEL") == "m1" and settings.source("OLLAMA_MODEL") == "dashboard"
    assert set(settings._cache) == {None}
    settings.set_many({"OLLAMA_MODEL": None})
    assert settings.get("OLLAMA_MODEL") == ""
    _sql("DELETE FROM app_settings WHERE key = 'OLLAMA_MODEL'")


def test_the_routes_keep_each_tenants_settings_apart(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    monkeypatch.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)
    keys = {}
    for who in ("acme", "beta"):
        with tenant.use_tenant(who):
            u = users.create_user(MARK + who, "owner")
            keys[who] = users.create_key(u["id"])["key"]
    client = TestClient(api_module.app)
    r = client.put("/settings", headers={"x-api-key": keys["acme"]}, json={"values": {"OPENAI_API_KEY": "sk-acme-secret", "OLLAMA_MODEL": "m-acme"}})
    assert r.status_code == 200
    seen = client.get("/settings", headers={"x-api-key": keys["beta"]})
    d = {x["name"]: x for x in seen.json()["settings"]}
    assert d["OPENAI_API_KEY"]["is_set"] is False and d["OLLAMA_MODEL"]["value"] == "" and "sk-acme" not in seen.text
    mine = {x["name"]: x for x in client.get("/settings", headers={"x-api-key": keys["acme"]}).json()["settings"]}
    assert mine["OPENAI_API_KEY"]["is_set"] is True and mine["OLLAMA_MODEL"]["value"] == "m-acme"
    op = {x["name"]: x for x in client.get("/settings", headers={"x-api-key": SHARED}).json()["settings"]}     # the shared key = default tenant
    assert op["OPENAI_API_KEY"]["is_set"] is False


def test_a_tenants_second_read_inside_the_window_uses_its_own_cache(monkeypatch):
    calls = []
    real = settings.get_connection
    monkeypatch.setattr(settings, "get_connection", lambda: calls.append(tenant.current_tenant()) or real())
    for who in ("acme", "beta", "acme", "beta", "acme"):
        with tenant.use_tenant(who):
            settings.get("OLLAMA_MODEL")
    assert calls == ["acme", "beta"]
