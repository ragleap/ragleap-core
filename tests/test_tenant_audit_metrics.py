"""Multi-tenant: the audit trail and the metrics belong to a tenant.
- every audit log line says which tenant it is for; GET /audit and audit.list_events show only the caller's tenant;
- metrics carry a tenant label; the default tenant (the shared key, the operator) sees all series, any other tenant only its own.
Real database (db/schema.sql applied); every row the tests make is removed afterwards."""
import json
import logging
import uuid

import pytest
from fastapi.testclient import TestClient

from core import api as api_module
from core import audit, document_store, metrics, tenant, users

MARK = "pytest-tam-"
SHARED = "shared-key-" + uuid.uuid4().hex


def _sql(sql, args=()):
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args)
        conn.commit()
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def clean():
    metrics.reset()
    users._clear_cache()
    yield
    metrics.reset()
    users._clear_cache()
    _sql("DELETE FROM audit_events WHERE actor_name LIKE %s", (MARK + "%",))
    _sql("DELETE FROM user_keys WHERE user_id IN (SELECT id FROM users WHERE name LIKE %s)", (MARK + "%",))
    _sql("DELETE FROM users WHERE name LIKE %s", (MARK + "%",))


@pytest.fixture
def multi(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("METRICS_ENABLED", "true")
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    monkeypatch.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)
    return TestClient(api_module.app)


def _person(who, name, role="owner"):
    with tenant.use_tenant(who):
        u = users.create_user(MARK + name, role)
        return u, users.create_key(u["id"])["key"]


def _event(who, name):
    with tenant.use_tenant(who):
        audit.record({"name": MARK + name, "role": "owner", "kind": "user"}, "POST", "/x", 200)


# ---- the audit log lines ----

def _lines(caplog):
    return [json.loads(r.getMessage()[len("AUDIT "):]) for r in caplog.records if r.getMessage().startswith("AUDIT ")]


def test_log_lines_carry_the_tenant_only_in_multi_tenant_mode(caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="ragleap.audit")
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    audit.emit("t.one")
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    audit.emit("t.two")
    with tenant.use_tenant("acme"):
        audit.emit("t.three")
        audit.emit("t.four", tenant="x" * 5)                       # a caller's own field is not overwritten
    one, two, three, four = _lines(caplog)
    assert "tenant" not in one
    assert two["tenant"] == "default" and three["tenant"] == "acme" and four["tenant"] == "xxxxx"


# ---- the audit list ----

def test_the_audit_list_shows_only_the_callers_tenant(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    _event("acme", "a1")
    _event("beta", "b1")
    _event("default", "d1")
    for who, mine in (("acme", "a1"), ("beta", "b1"), ("default", "d1")):
        with tenant.use_tenant(who):
            names = [e["actor"] for e in audit.list_events(limit=500) if e["actor"].startswith(MARK)]
        assert names == [MARK + mine]


def test_flag_off_the_audit_list_is_as_before(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    _event("acme", "a1")
    _event("beta", "b1")
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    names = sorted(e["actor"] for e in audit.list_events(limit=500) if e["actor"].startswith(MARK))
    assert names == [MARK + "a1", MARK + "b1"]


# ---- the metrics text ----

def test_metrics_series_carry_the_tenant_and_a_tenant_sees_only_its_own():
    metrics.record("GET", "/r", 200, 0.01, tenant="acme")
    metrics.record("GET", "/r", 200, 0.01, tenant="acme")
    metrics.record("POST", "/s", 500, 0.02, tenant="beta")
    metrics.inflight(3)
    everything = metrics.render("1", None)
    assert 'ragleap_http_requests_total{tenant="acme",method="GET",route="/r",status="200"} 2' in everything
    assert 'tenant="beta"' in everything and "ragleap_http_requests_in_flight 3" in everything
    own = metrics.render("1", "acme")
    assert 'tenant="acme"' in own and "beta" not in own and "/s" not in own
    assert "in_flight" not in own and "dropped" not in own and 'ragleap_build_info{version="1"} 1' in own
    assert 'ragleap_http_request_duration_seconds_count{tenant="acme",method="GET",route="/r"} 2' in own
    assert metrics.render("1", "nobody").count("tenant=") == 0


def test_the_tenant_series_are_capped():
    for i in range(metrics.MAX_TENANT_SERIES + 20):
        metrics.record("GET", "/r%d" % i, 200, 0.01, tenant="acme")
    text = metrics.render()
    assert text.count("ragleap_http_requests_total{") == metrics.MAX_TENANT_SERIES
    assert "ragleap_metrics_dropped_total 20" in text


def test_flag_off_the_series_have_no_tenant_label():
    metrics.record("GET", "/r", 200, 0.01)
    text = metrics.render()
    assert 'ragleap_http_requests_total{method="GET",route="/r",status="200"} 1' in text and "tenant=" not in text


# ---- through the real middleware and routes ----

def test_the_routes_scope_audit_and_metrics_by_login(multi):
    _, ka = _person("acme", "ada")
    _, kb = _person("beta", "bob")
    _event("acme", "a1")
    _event("beta", "b1")
    assert multi.get("/audit", headers={"x-api-key": "wrong"}).status_code == 401          # refused before anyone is known
    assert multi.get("/audit", headers={"x-api-key": ka}).status_code == 200
    assert multi.get("/audit", headers={"x-api-key": kb}).status_code == 200
    mine = [e["actor"] for e in multi.get("/audit?limit=500", headers={"x-api-key": ka}).json()["events"]]
    assert MARK + "a1" in mine and MARK + "b1" not in mine
    text_a = multi.get("/metrics", headers={"x-api-key": ka}).text
    assert 'tenant="acme"' in text_a and 'tenant="beta"' not in text_a and "(none)" not in text_a and "in_flight" not in text_a
    assert multi.get("/audit", headers={"x-api-key": SHARED}).status_code == 200
    text_op = multi.get("/metrics", headers={"x-api-key": SHARED}).text            # the shared key is the default tenant
    assert 'tenant="acme"' in text_op and 'tenant="beta"' in text_op and 'tenant="(none)"' in text_op
    assert 'tenant="default"' in text_op and "in_flight" in text_op


def test_flag_off_the_routes_count_without_a_tenant(multi, monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert multi.get("/audit", headers={"x-api-key": SHARED}).status_code == 200
    assert multi.get("/audit", headers={"x-api-key": "wrong"}).status_code == 401
    text = multi.get("/metrics", headers={"x-api-key": SHARED}).text
    assert "tenant=" not in text and 'ragleap_http_requests_total{method="GET",route="/audit",status="200"} 1' in text
