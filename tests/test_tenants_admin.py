"""Multi-tenant: the operator creates, suspends and resumes tenants and makes a tenant's first owner (core/tenants.py and the /tenants routes).
Real database (db/schema.sql applied); every row the tests make is removed afterwards."""
import uuid

import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import channel_tenant, document_store, tenant, tenants, users

REAL_TENANT_STATUS = True       # tests/conftest.py then leaves tenant.is_active alone
P = "tlc-"                      # test tenant ids start with this
MARK = "pytest-tadm-"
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
    tenant.forget_status()
    users._clear_cache()
    yield
    _sql("DELETE FROM user_channels WHERE user_id IN (SELECT id FROM users WHERE name LIKE %s)", (MARK + "%",))
    _sql("DELETE FROM user_keys WHERE user_id IN (SELECT id FROM users WHERE name LIKE %s)", (MARK + "%",))
    _sql("DELETE FROM users WHERE name LIKE %s", (MARK + "%",))
    _sql("DELETE FROM tenants WHERE id LIKE %s", (P + "%",))
    tenant.forget_status()
    users._clear_cache()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    monkeypatch.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)
    return TestClient(api_module.app)


OP = {"x-api-key": SHARED}


# ---- the module ----

def test_create_list_and_a_second_create_is_refused():
    out = tenants.create(P + "a", "  Acme Ltd ")
    assert out["id"] == P + "a" and out["name"] == "Acme Ltd" and out["status"] == "active"
    row = [t for t in tenants.list_tenants() if t["id"] == P + "a"]
    assert row and row[0]["name"] == "Acme Ltd" and row[0]["status"] == "active" and row[0]["created_at"]
    with pytest.raises(tenants.TenantError) as e:
        tenants.create(P + "a", "Again")
    assert e.value.status == 409 and e.value.message == "That tenant already exists."
    assert [t["id"] for t in tenants.list_tenants()][0] == "default"


@pytest.mark.parametrize("bad", ["", "A", "x y", "-x", "x-", "a" * 64, "all", "default", "a`b", None, 5])
def test_a_bad_id_is_refused(bad):
    with pytest.raises(tenants.TenantError) as e:
        tenants.create(bad, "Name")
    assert e.value.status == 400


@pytest.mark.parametrize("bad", ["", "   ", "x" * 201, "bad\nname", None])
def test_a_bad_name_is_refused(bad):
    with pytest.raises(tenants.TenantError) as e:
        tenants.create(P + "n", bad)
    assert e.value.status == 400


def test_suspend_and_resume_and_unknown_and_default():
    tenants.create(P + "s", "S")
    assert tenants.set_status(P + "s", "suspended") == {"id": P + "s", "status": "suspended"}
    assert [t["status"] for t in tenants.list_tenants() if t["id"] == P + "s"] == ["suspended"]
    tenants.set_status(P + "s", "active")
    assert [t["status"] for t in tenants.list_tenants() if t["id"] == P + "s"] == ["active"]
    with pytest.raises(tenants.TenantError) as e:
        tenants.set_status(P + "nope", "suspended")
    assert e.value.status == 404
    with pytest.raises(tenants.TenantError) as e:
        tenants.set_status("default", "suspended")
    assert e.value.status == 400
    with pytest.raises(tenants.TenantError):
        tenants.set_status(P + "s", "deleted")


def test_the_database_functions_refuse_what_the_module_would_also_refuse():
    assert _sql("SELECT ragleap_tenant_set_status('default', 'suspended')", fetch=True) == [(False,)]
    assert _sql("SELECT ragleap_tenant_set_status(%s, 'active')", (P + "ghost",), fetch=True) == [(False,)]
    tenants.create(P + "f", "F")
    assert _sql("SELECT ragleap_tenant_set_status(%s, 'gone')", (P + "f",), fetch=True) == [(False,)]
    assert _sql("SELECT status FROM tenants WHERE id = %s", (P + "f",), fetch=True) == [("active",)]
    assert _sql("SELECT status FROM tenants WHERE id = 'default'", fetch=True) == [("active",)]
    assert _sql("SELECT has_function_privilege('public', 'ragleap_tenant_create(text, text)', 'EXECUTE'), "
                "has_function_privilege('public', 'ragleap_tenant_set_status(text, text)', 'EXECUTE')", fetch=True) == [(False, False)]


def test_the_first_owner_gets_a_key_that_logs_in_as_that_tenant():
    tenants.create(P + "o", "O")
    out = tenants.create_owner(P + "o", MARK + "boss")
    assert out["tenant"] == P + "o" and out["owner"]["name"] == MARK + "boss" and out["key"] and "once" in out["note"]
    actor = users.resolve(out["key"])
    assert actor["role"] == "owner" and actor["tenant"] == P + "o"
    assert _sql("SELECT tenant_id FROM users WHERE name = %s", (MARK + "boss",), fetch=True) == [(P + "o",)]
    with pytest.raises(tenants.TenantError) as e:
        tenants.create_owner(P + "o", MARK + "second")
    assert e.value.status == 409
    with pytest.raises(tenants.TenantError) as e:
        tenants.create_owner(P + "missing", MARK + "x")
    assert e.value.status == 404


def test_the_same_person_name_may_be_the_owner_of_two_tenants_only_after_step_4b():
    """Until step 4b drops the old global name key, the second insert clashes (409). Step 4b changes this test to expect two owners."""
    tenants.create(P + "p", "P")
    tenants.create(P + "q", "Q")
    tenants.create_owner(P + "p", MARK + "same")
    with pytest.raises(tenants.TenantError) as e:
        tenants.create_owner(P + "q", MARK + "same")
    assert e.value.status == 409


# ---- is_active ----

def test_is_active_follows_the_table_and_is_kept_a_while(monkeypatch):
    tenants.create(P + "i", "I")
    assert tenant.is_active("default") and tenant.is_active(P + "i") and not tenant.is_active(P + "unknown")
    tenants.set_status(P + "i", "suspended")                  # forgets what was kept
    assert not tenant.is_active(P + "i")
    _sql("UPDATE tenants SET status = 'active' WHERE id = %s", (P + "i",))
    assert not tenant.is_active(P + "i")                        # still the kept answer
    tenant.forget_status()
    assert tenant.is_active(P + "i")


def test_flag_off_every_tenant_counts_as_active(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert tenant.is_active(P + "whatever") is True


# ---- the routes ----

def test_the_operator_runs_the_whole_life_through_the_routes(client):
    assert client.post("/tenants", headers=OP, json={"id": P + "r", "name": "Route Co"}).status_code == 200
    assert client.post("/tenants", headers=OP, json={"id": P + "r", "name": "Route Co"}).status_code == 409
    assert client.post("/tenants", headers=OP, json={"id": "Bad Id", "name": "x"}).status_code == 400
    assert P + "r" in [t["id"] for t in client.get("/tenants", headers=OP).json()["tenants"]]
    made = client.post("/tenants/%sr/owner" % P, headers=OP, json={"name": MARK + "ruth"})
    assert made.status_code == 200
    key = {"x-api-key": made.json()["key"]}
    assert client.get("/audit", headers=key).status_code == 200                          # the new tenant's owner works
    assert client.post("/tenants/%sr/suspend" % P, headers=OP).status_code == 200
    r = client.get("/audit", headers=key)
    assert r.status_code == 403 and r.json() == {"detail": "This tenant is not active."}
    assert client.get("/audit", headers=OP).status_code == 200                           # the operator is not affected
    assert client.post("/tenants/%sr/resume" % P, headers=OP).status_code == 200
    assert client.get("/audit", headers=key).status_code == 200
    assert client.post("/tenants/%snope/suspend" % P, headers=OP).status_code == 404
    assert client.post("/tenants/default/suspend", headers=OP).status_code == 400


def test_only_the_operator_may_manage_tenants(client):
    tenants.create(P + "t", "T")
    key = {"x-api-key": tenants.create_owner(P + "t", MARK + "tina")["key"]}
    for method, path, body in (("get", "/tenants", None), ("post", "/tenants", {"id": P + "z", "name": "Z"}),
                               ("post", "/tenants/%st/suspend" % P, None), ("post", "/tenants/%st/resume" % P, None),
                               ("post", "/tenants/%st/owner" % P, {"name": MARK + "x"})):
        r = getattr(client, method)(path, headers=key, **({"json": body} if body else {}))
        assert r.status_code == 403 and r.json() == {"detail": "Only the operator can manage tenants."}, path
    with tenant.use_tenant("default"):
        viewer = users.create_user(MARK + "vera", "viewer")
        vkey = {"x-api-key": users.create_key(viewer["id"])["key"]}
    for method, path, body in (("get", "/tenants", None), ("post", "/tenants", {"id": P + "z", "name": "Z"}),     # a viewer of the default tenant:
                               ("post", "/tenants/%st/suspend" % P, None), ("post", "/tenants/%st/resume" % P, None),   # the role rule
                               ("post", "/tenants/%st/owner" % P, {"name": MARK + "x"})):
        r = getattr(client, method)(path, headers=vkey, **({"json": body} if body else {}))
        assert r.status_code == 403 and "cannot do this" in r.json()["detail"], path
    assert [t["id"] for t in tenants.list_tenants() if t["id"] == P + "z"] == []
    assert client.get("/tenants").status_code == 401                                       # no key


def test_flag_off_the_routes_are_not_there(client, monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert client.get("/tenants", headers=OP).json() == {"detail": "Not enabled."}
    assert client.post("/tenants", headers=OP, json={"id": P + "x", "name": "X"}).status_code == 404


def test_a_chat_message_of_a_suspended_tenant_is_ignored():
    tenants.create(P + "c", "C")
    with tenant.use_tenant(P + "c"):
        u = users.create_user(MARK + "chat", "owner")
        users.link_channel(u["id"], "telegram", 9_666_001)
    with channel_tenant.for_sender("telegram", 9_666_001):
        assert tenant.current_tenant() == P + "c"
    tenants.set_status(P + "c", "suspended")
    with pytest.raises(channel_tenant.LookupFailed):
        with channel_tenant.for_sender("telegram", 9_666_001):
            pass
