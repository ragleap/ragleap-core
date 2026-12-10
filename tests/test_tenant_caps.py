"""Multi-tenant: each tenant can have its own usage caps. Only the operator sets them; a tenant's own admin cannot raise its cap.
Real database; test rows are removed afterwards."""
import uuid

import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import budget, document_store, settings, tenant, tenants, users

REAL_TENANT_STATUS = True
P = "tcap-"
MARK = "pytest-tcap-"
MODEL = "pytest-tcap-model"
SHARED = "shared-key-" + uuid.uuid4().hex
OP = {"x-api-key": SHARED}
CAPS = "('BUDGET_DAILY_TOKENS', 'BUDGET_MONTHLY_TOKENS', 'BUDGET_ROLE_DAILY_TOKENS', 'BUDGET_ROLE_DAILY_OVERRIDES')"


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
    _sql("DELETE FROM app_settings WHERE key IN " + CAPS + " OR tenant_id LIKE %s", (P + "%",))
    _sql("DELETE FROM llm_usage WHERE model = %s", (MODEL,))
    _sql("DELETE FROM user_keys WHERE user_id IN (SELECT id FROM users WHERE name LIKE %s)", (MARK + "%",))
    _sql("DELETE FROM users WHERE name LIKE %s", (MARK + "%",))
    _sql("DELETE FROM tenants WHERE id LIKE %s", (P + "%",))
    settings.invalidate()
    tenant.forget_status()
    users._clear_cache()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    for n in settings.BUDGET_SETTINGS:
        monkeypatch.delenv(n, raising=False)
    monkeypatch.delenv("USAGE_LEDGER", raising=False)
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


def _use(who, tokens, role="support"):
    with tenant.use_tenant(who):
        budget.set_role(role)
        budget.record_usage("test", MODEL, "p", "t", {"prompt_tokens": tokens, "completion_tokens": 0})


def test_a_tenant_has_its_own_cap_and_others_use_the_environment(monkeypatch):
    monkeypatch.setenv("BUDGET_DAILY_TOKENS", "500")
    tenants.set_caps(P + "a", {"BUDGET_DAILY_TOKENS": "100", "BUDGET_ROLE_DAILY_OVERRIDES": "support=40,sales=0"})
    with tenant.use_tenant(P + "a"):
        assert budget.limits()["day"] == 100
        assert budget.limits("support")["day"] == 40 and budget.limits("sales")["day"] == 0
    with tenant.use_tenant(P + "b"):
        assert budget.limits()["day"] == 500 and budget.limits("support")["day"] == 0
    assert budget.limits()["day"] == 500


def test_the_cap_of_one_tenant_stops_only_that_tenant():
    tenants.set_caps(P + "a", {"BUDGET_DAILY_TOKENS": "100"})
    _use(P + "a", 100)
    _use(P + "b", 100)
    with tenant.use_tenant(P + "a"):
        assert budget.check_budget("support")["limit"] == 100
    with tenant.use_tenant(P + "b"):
        assert budget.check_budget("support") is None


def test_flag_off_the_caps_come_from_the_environment_only(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    monkeypatch.setenv("BUDGET_DAILY_TOKENS", "77")
    _sql("INSERT INTO app_settings (key, value, is_secret) VALUES ('BUDGET_DAILY_TOKENS', '5', false)")
    settings.invalidate()
    assert budget.limits()["day"] == 77
    assert "BUDGET_DAILY_TOKENS" not in settings._spec()
    with pytest.raises(ValueError):
        settings.set_many({"BUDGET_DAILY_TOKENS": "5"})


def test_a_tenants_own_admin_cannot_change_its_caps(client):
    key = _owner_key(P + "a", "olga")
    r = client.put("/settings", headers=key, json={"values": {"BUDGET_DAILY_TOKENS": "999999"}})
    assert r.status_code == 403 and r.json() == {"detail": "Only the operator can change usage caps and feature switches."}
    r = client.put("/settings", headers=key, json={"values": {"BUDGET_DAILY_TOKENS": ""}})            # removing it is also a change
    assert r.status_code == 403
    with tenant.use_tenant(P + "a"):
        with pytest.raises(ValueError):
            settings.set_many({"BUDGET_ROLE_DAILY_TOKENS": "1"})
        assert settings.set_many({"OLLAMA_MODEL": "m"}) == ["OLLAMA_MODEL"]                        # other settings still work
    assert _sql("SELECT count(*) FROM app_settings WHERE key LIKE 'BUDGET%%'", fetch=True) == [(0,)]


def test_the_operator_may_change_its_own_caps_in_the_settings_page(client):
    r = client.put("/settings", headers=OP, json={"values": {"BUDGET_ROLE_DAILY_TOKENS": "250"}})
    assert r.status_code == 200 and r.json()["updated"] == ["BUDGET_ROLE_DAILY_TOKENS"]
    assert budget.limits("support")["day"] == 250


def test_the_operator_sets_reads_and_clears_a_tenants_caps_by_route(client, monkeypatch):
    monkeypatch.setenv("BUDGET_MONTHLY_TOKENS", "900")
    r = client.put("/tenants/%sa/caps" % P, headers=OP, json={"values": {"BUDGET_DAILY_TOKENS": "100", "BUDGET_MONTHLY_TOKENS": 3000}})
    assert r.status_code == 200 and r.json() == {"tenant": P + "a", "updated": ["BUDGET_DAILY_TOKENS", "BUDGET_MONTHLY_TOKENS"]}
    caps = client.get("/tenants/%sa/caps" % P, headers=OP).json()["caps"]
    assert caps["BUDGET_DAILY_TOKENS"] == {"value": "100", "source": "dashboard"}
    assert caps["BUDGET_MONTHLY_TOKENS"]["value"] == "3000"
    assert client.get("/tenants/%sb/caps" % P, headers=OP).json()["caps"]["BUDGET_MONTHLY_TOKENS"] == {"value": "900", "source": "env"}
    r = client.put("/tenants/%sa/caps" % P, headers=OP, json={"values": {"BUDGET_MONTHLY_TOKENS": ""}})
    assert r.status_code == 200
    assert client.get("/tenants/%sa/caps" % P, headers=OP).json()["caps"]["BUDGET_MONTHLY_TOKENS"] == {"value": "900", "source": "env"}
    assert client.get("/tenants/%sa/caps" % P, headers=OP).json()["caps"]["BUDGET_DAILY_TOKENS"]["value"] == "100"


@pytest.mark.parametrize("values", [
    {}, {"LLM_PROVIDER": "ollama"}, {"BUDGET_DAILY_TOKENS": "abc"}, {"BUDGET_DAILY_TOKENS": "-1"}, {"BUDGET_DAILY_TOKENS": "1.5"},
    {"BUDGET_DAILY_TOKENS": str(10 ** 12 + 1)}, {"BUDGET_ROLE_DAILY_OVERRIDES": "support"}, {"BUDGET_ROLE_DAILY_OVERRIDES": "=5"},
    {"BUDGET_ROLE_DAILY_OVERRIDES": "support=x"}, {"BUDGET_DAILY_TOKENS": "1", "OLLAMA_MODEL": "m"}])
def test_bad_caps_are_refused_and_nothing_is_saved(client, values):
    r = client.put("/tenants/%sa/caps" % P, headers=OP, json={"values": values})
    assert r.status_code == 400
    assert _sql("SELECT count(*) FROM app_settings WHERE tenant_id = %s", (P + "a",), fetch=True) == [(0,)]


def test_unknown_and_default_tenants(client):
    assert client.put("/tenants/%snope/caps" % P, headers=OP, json={"values": {"BUDGET_DAILY_TOKENS": "1"}}).status_code == 404
    assert client.get("/tenants/Bad%20Id/caps", headers=OP).status_code in (400, 404, 422)
    assert client.get("/tenants/default/caps", headers=OP).status_code == 200


def test_only_the_operator_reaches_the_caps_routes(client):
    key = _owner_key(P + "a", "tina")
    for method, body in (("get", None), ("put", {"values": {"BUDGET_DAILY_TOKENS": "1"}})):
        r = getattr(client, method)("/tenants/%sa/caps" % P, headers=key, **({"json": body} if body else {}))
        assert r.status_code == 403 and r.json() == {"detail": "Only the operator can manage tenants."}
    with tenant.use_tenant("default"):
        viewer = users.create_user(MARK + "vera", "viewer")
        vkey = {"x-api-key": users.create_key(viewer["id"])["key"]}
    assert client.put("/tenants/%sa/caps" % P, headers=vkey, json={"values": {"BUDGET_DAILY_TOKENS": "1"}}).status_code == 403
    assert client.get("/tenants/%sa/caps" % P).status_code == 401
    assert _sql("SELECT count(*) FROM app_settings WHERE tenant_id = %s", (P + "a",), fetch=True) == [(0,)]


def test_flag_off_the_caps_routes_are_not_there(client, monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert client.get("/tenants/%sa/caps" % P, headers=OP).json() == {"detail": "Not enabled."}
    assert client.put("/tenants/%sa/caps" % P, headers=OP, json={"values": {"BUDGET_DAILY_TOKENS": "1"}}).status_code == 404


def test_the_largest_allowed_cap_is_accepted_and_zero_means_no_cap(client):
    r = client.put("/tenants/%sa/caps" % P, headers=OP, json={"values": {"BUDGET_DAILY_TOKENS": 10 ** 12, "BUDGET_MONTHLY_TOKENS": 0,
                                                                         "BUDGET_ROLE_DAILY_OVERRIDES": "support=%d,sales=0" % 10 ** 12}})
    assert r.status_code == 200
    with tenant.use_tenant(P + "a"):
        assert budget.limits()["day"] == 10 ** 12 and budget.limits()["month"] == 0 and budget.limits("support")["day"] == 10 ** 12
