"""Multi-tenant fail closed: a tenant other than `default` is served only when row-level security is in force (core/tenant_guard.py).
The plain test database runs as a superuser, so there it is NOT in force; tests/test_tenant_guard_rls.py covers the restricted role."""
import uuid

import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import channel_tenant, document_store, queue, tenant, tenant_guard, users

MARK = "pytest-tgrd-"
SHARED = "shared-key-" + uuid.uuid4().hex


@pytest.fixture
def on(monkeypatch):
    """Multi-tenant mode with the refusal switched on (the suite switches it off for every test)."""
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "on")
    tenant_guard.reset()
    return monkeypatch


def _sql(sql, args=()):
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def cleanup():
    yield
    _sql("DELETE FROM user_channels WHERE user_id IN (SELECT id FROM users WHERE name LIKE %s)", (MARK + "%",))
    _sql("DELETE FROM user_keys WHERE user_id IN (SELECT id FROM users WHERE name LIKE %s)", (MARK + "%",))
    _sql("DELETE FROM users WHERE name LIKE %s", (MARK + "%",))
    users._clear_cache()


# ---- the check ----

def test_a_superuser_database_is_not_safe(on):
    s = tenant_guard.status(force=True)
    assert s["ok"] is False
    assert "role_is_superuser" in s["problems"] and "tables_without_policy" in s["problems"]
    assert "documents" in s["tables_without_policy"] and "users" in s["tables_without_policy"]


def test_it_is_required_only_in_multi_tenant_mode_and_can_be_switched_off(monkeypatch):
    assert tenant_guard.required() is False                                    # flag off
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.delenv("MULTI_TENANT_REQUIRE_RLS")
    assert tenant_guard.required() is True                                     # on by default in multi-tenant mode
    for off in ("off", "OFF", "0", "false", "no"):
        monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", off)
        assert tenant_guard.required() is False


def test_the_default_tenant_is_never_refused_and_another_is(on):
    tenant_guard.check("default")
    with pytest.raises(tenant_guard.Unsafe):
        tenant_guard.check("acme")


def test_nothing_is_refused_when_the_refusal_is_off(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "off")
    tenant_guard.check("acme")
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "on")
    tenant_guard.check("acme")                                                   # flag off: single-tenant, nothing to check


def test_the_answer_is_kept_and_a_database_error_is_not_safe(on):
    from core import db
    calls = []
    real = db.connect
    on.setattr(db, "connect", lambda *a, **k: calls.append(1) or real(*a, **k))
    for _ in range(3):
        tenant_guard.status()
    assert len(calls) == 1
    tenant_guard.reset()
    on.setattr(db, "connect", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("db is down")))
    s = tenant_guard.status()
    assert s["ok"] is False and s["problems"] == ["check_failed"]
    with pytest.raises(tenant_guard.Unsafe):
        tenant_guard.check("acme")


# ---- the four entry points ----

def _key(who, name):
    with tenant.use_tenant(who):
        u = users.create_user(MARK + name, "owner")
        return u, users.create_key(u["id"])["key"]


def test_a_request_as_another_tenant_gets_503_and_the_default_tenant_is_served(on, cleanup):
    on.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    on.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)
    _, key = _key("acme", "ada")
    client = TestClient(api_module.app)
    r = client.get("/audit", headers={"x-api-key": key})
    assert r.status_code == 503 and r.json() == {"detail": "This server is not set up for more than one tenant yet."}
    assert client.get("/audit", headers={"x-api-key": SHARED}).status_code == 200
    on.setenv("MULTI_TENANT_REQUIRE_RLS", "off")
    assert client.get("/audit", headers={"x-api-key": key}).status_code == 200


def test_a_scheduled_job_skips_a_tenant_while_it_is_not_safe(on):
    on.setattr(tenant, "active_tenants", lambda: ["default", "acme"])
    seen = []
    assert tenant.each_tenant(lambda: seen.append(tenant.current_tenant()) or "done") == ["done", None]
    assert seen == ["default"]


def test_a_queued_job_for_another_tenant_fails_while_it_is_not_safe(on):
    on.setattr(tenant, "active_tenants", lambda: ["default", "acme"])
    with pytest.raises(tenant_guard.Unsafe):
        queue.run_sync("acme", "s1")


def test_a_chat_message_of_another_tenant_is_ignored_while_it_is_not_safe(on, cleanup):
    with tenant.use_tenant("acme"):
        u = users.create_user(MARK + "chat", "owner")
        users.link_channel(u["id"], "telegram", 9_555_001)
    ran = []
    with pytest.raises(channel_tenant.LookupFailed):
        with channel_tenant.for_sender("telegram", 9_555_001):
            ran.append(1)
    assert ran == []
    with channel_tenant.for_sender("telegram", 1):                              # nobody linked: the default tenant, served
        assert tenant.current_tenant() == "default"


# ---- the owner's view ----

def test_the_status_route_is_for_the_owner_and_says_what_is_wrong(on, cleanup):
    on.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    on.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)
    with tenant.use_tenant("default"):
        u = users.create_user(MARK + "viewer", "viewer")
        vkey = users.create_key(u["id"])["key"]
    client = TestClient(api_module.app)
    assert client.get("/tenant/rls", headers={"x-api-key": vkey}).status_code == 403
    body = client.get("/tenant/rls", headers={"x-api-key": SHARED}).json()
    assert body["enabled"] is True and body["required"] is True and body["ok"] is False and "role_is_superuser" in body["problems"]
    on.delenv("MULTI_TENANT_ENABLED")
    assert client.get("/tenant/rls", headers={"x-api-key": SHARED}).json() == {"enabled": False}


# ---- has_live_owner: the shared key is the default tenant's ----

def test_an_owner_of_another_tenant_does_not_switch_the_shared_key_off(monkeypatch, cleanup):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    _key("acme", "owner-a")
    users._clear_cache()
    assert users.has_live_owner() is False
    _key("default", "owner-d")
    users._clear_cache()
    assert users.has_live_owner() is True


def test_flag_off_any_owner_counts_as_before(monkeypatch, cleanup):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    _key("acme", "owner-a")
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    users._clear_cache()
    assert users.has_live_owner() is True
