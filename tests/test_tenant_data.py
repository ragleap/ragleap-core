"""Multi-tenant: export and erase one tenant (core/tenant_data.py and the /tenants/{id}/export and /erase routes).
Real database (db/schema.sql applied). Two test tenants get rows in several tables; every row is removed afterwards."""
import json
import uuid

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from core import api as api_module
from core import audit, budget, document_store, office_files, settings, tenant, tenant_data, tenants, users

REAL_TENANT_STATUS = True       # tests/conftest.py then leaves tenant.is_active alone
A, B = "tdt-a", "tdt-b"
MARK = "pytest-tdat-"
SHARED = "shared-key-" + uuid.uuid4().hex
OP = {"x-api-key": SHARED}


def _sql(sql, args=(), fetch=False):
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, args or None)
        rows = cur.fetchall() if fetch else None
        conn.commit()
        return rows
    finally:
        conn.close()


def _wipe():
    tables = [r[0] for r in _sql("SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id' "
                                 "WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace", fetch=True)]
    _sql("ALTER TABLE agent_run_starts DISABLE TRIGGER agent_run_starts_no_update_delete")
    try:
        for t in tables:
            _sql('DELETE FROM "%s" WHERE tenant_id LIKE \'tdt-%%\'' % t)
    finally:
        _sql("ALTER TABLE agent_run_starts ENABLE TRIGGER agent_run_starts_no_update_delete")
    _sql("DELETE FROM user_keys WHERE user_id IN (SELECT id FROM users WHERE name LIKE %s)", (MARK + "%",))
    _sql("DELETE FROM users WHERE name LIKE %s", (MARK + "%",))
    _sql("DELETE FROM tenants WHERE id LIKE 'tdt-%'")


@pytest.fixture(autouse=True)
def clean(monkeypatch, tmp_path):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("OFFICE_FILES_ENABLED", "true")
    monkeypatch.setenv("OFFICE_FILES_DIR", str(tmp_path / "office"))
    monkeypatch.setenv("USAGE_LEDGER", "")
    _wipe()
    settings.invalidate()
    tenant.forget_status()
    users._clear_cache()
    yield
    _wipe()
    settings.invalidate()
    tenant.forget_status()
    users._clear_cache()


def _seed(t, setting):
    """A tenant with rows in a handful of tables; returns the owner's key."""
    tenants.create(t, "Test " + t)
    out = tenants.create_owner(t, MARK + t)
    with tenant.use_tenant(t):
        settings.set_many({setting: "sk-secret-" + t if setting == "OPENAI_API_KEY" else "model-" + t})
        budget.set_role("support")
        budget.record_usage("test", "pytest-tdat-model", "p", "t", {"prompt_tokens": 5, "completion_tokens": 1})
        audit.record({"name": MARK + t, "role": "owner", "kind": "user"}, "POST", "/x", 200)
        _sql("INSERT INTO documents (filename) VALUES (%s)", ("doc-" + t + ".txt",))
        _sql("INSERT INTO agent_run_starts (spawn_id, run_id, parent_id, depth, forced, key_id, sig) "
             "VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), 1, false, 'k', 'sig')")
        office_files.create_office_file(json.dumps({"kind": "docx", "title": "T", "blocks": [{"type": "paragraph", "text": "hi"}]}))
    return out["key"]


def _rows(t):
    names = [r[0] for r in _sql("SELECT c.relname FROM pg_class c JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname = 'tenant_id' "
                                "WHERE c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace ORDER BY 1", fetch=True)]
    return {n: _sql('SELECT count(*) FROM "%s" WHERE tenant_id = %%s' % n, (t,), fetch=True)[0][0] for n in names}


def _suspend(t):
    tenants.set_status(t, "suspended")


# ---- the table list ----

def test_the_table_list_is_the_inventory():
    """A table added to the schema without a line in scripts/tenant_inventory.py already fails another test; this ties the two lists."""
    from scripts.tenant_inventory import TABLES
    conn = document_store._connect()
    try:
        cur = conn.cursor()
        tables, retained = tenant_data._tables(cur)
    finally:
        conn.close()
    assert sorted(tables + retained) == sorted(n for n, v in TABLES.items() if v["scope"] != "global")
    assert retained == ["agent_run_starts"]
    pos = {t: i for i, t in enumerate(tables)}
    assert pos["chunks"] < pos["documents"] and pos["user_keys"] < pos["users"] and pos["synced_context_data"] < pos["data_sources"]


# ---- export ----

def test_export_holds_this_tenants_rows_only_and_leaves_secrets_out():
    _seed(A, "OPENAI_API_KEY")
    _seed(B, "OLLAMA_MODEL")
    out = tenant_data.export_tenant(A)
    c = out["counts"]
    assert c["users"] == 1 and c["user_keys"] == 1 and c["documents"] == 1 and c["llm_usage"] == 1 and c["agent_run_starts"] == 1
    assert c["app_settings"] == 1 and c["audit_events"] >= 1 and out["total_rows"] == sum(c.values()) and out["status"] == "active"
    text = json.dumps(out["tables"])
    assert MARK + B not in text and "doc-" + B not in text and "model-" + B not in text
    assert all("key_hash" not in r for r in out["tables"]["user_keys"])
    setting = out["tables"]["app_settings"][0]
    assert setting["key"] == "OPENAI_API_KEY" and setting["value"] == tenant_data.SECRET_PLACEHOLDER and "sk-secret" not in text
    again = tenant_data.export_tenant(A)
    assert again["sha256"] == out["sha256"]
    with tenant.use_tenant(A):
        _sql("INSERT INTO documents (filename) VALUES ('another.txt')")
    assert tenant_data.export_tenant(A)["sha256"] != out["sha256"]


def test_export_refusals(monkeypatch):
    with pytest.raises(tenants.TenantError) as e:
        tenant_data.export_tenant("tdt-nobody")
    assert e.value.status == 404
    with pytest.raises(tenants.TenantError) as e:
        tenant_data.export_tenant("default")
    assert e.value.status == 400
    _seed(A, "OLLAMA_MODEL")
    monkeypatch.setattr(tenant_data, "MAX_EXPORT_BYTES", 10)
    with pytest.raises(tenants.TenantError) as e:
        tenant_data.export_tenant(A)
    assert e.value.status == 413 and "pg_dump" in e.value.message


# ---- erase ----

def test_erase_refusals():
    _seed(A, "OLLAMA_MODEL")
    for args, status in ((("tdt-nobody", "erase tdt-nobody"), 404), (("default", "erase default"), 400), ((A, "erase " + A), 409)):
        with pytest.raises(tenants.TenantError) as e:
            tenant_data.erase_tenant(*args)
        assert e.value.status == status, args
    _suspend(A)
    for bad in ("", "yes", "erase " + B, "ERASE " + A, None):
        with pytest.raises(tenants.TenantError) as e:
            tenant_data.erase_tenant(A, bad)
        assert e.value.status == 400
    assert _rows(A)["users"] == 1                                       # nothing was touched


def test_erase_removes_everything_of_the_tenant_and_nothing_else(monkeypatch):
    from core import graph
    key_a = _seed(A, "OPENAI_API_KEY")
    _seed(B, "OLLAMA_MODEL")
    before_b = _rows(B)
    with tenant.use_tenant(A):
        a_folder = office_files.out_dir()
    with tenant.use_tenant(B):
        b_folder = office_files.out_dir()
    import os
    assert os.listdir(a_folder) and os.listdir(b_folder)
    calls = []
    monkeypatch.setattr(graph.graph_service, "delete_tenant_graph", lambda: calls.append(tenant.current_tenant()) or {"success": True})
    _suspend(A)
    proof = tenant_data.erase_tenant(A, "erase " + A)
    assert proof["complete"] is True and proof["steps"] == {"database": "done", "office_files": "done", "graph": "done", "tenant_row": "done"}
    assert proof["rows_before"] == proof["rows_deleted"] and proof["total_rows_deleted"] == sum(proof["rows_deleted"].values()) > 5
    assert proof["rows_deleted"]["users"] == 1 and proof["rows_deleted"]["documents"] == 1 and "agent_run_starts" not in proof["rows_deleted"]
    assert proof["retained"] == {"agent_run_starts": 1} and "append-only" in proof["retained_reason"] and proof["for_the_operator"]
    left = _rows(A)
    assert {t: n for t, n in left.items() if n} == {"agent_run_starts": 1}          # only the append-only rows remain
    assert _rows(B) == before_b                                                    # the other tenant is untouched
    assert not os.path.exists(a_folder) and os.listdir(b_folder)
    assert calls == [A]
    assert A not in [t["id"] for t in tenants.list_tenants()] and B in [t["id"] for t in tenants.list_tenants()]
    assert users.resolve(key_a) is None
    with pytest.raises(tenants.TenantError) as e:
        tenant_data.erase_tenant(A, "erase " + A)                                   # it is gone
    assert e.value.status == 404


def test_a_failed_step_keeps_the_tenant_and_the_request_can_be_sent_again(monkeypatch):
    from core import graph
    _seed(A, "OLLAMA_MODEL")
    _suspend(A)
    monkeypatch.setattr(graph.graph_service, "delete_tenant_graph", lambda: {"success": False})
    proof = tenant_data.erase_tenant(A, "erase " + A)
    assert proof["complete"] is False and proof["steps"]["graph"] == "failed" and "tenant_row" not in proof["steps"]
    assert "Fix the cause" in proof["for_the_operator"][0]
    assert A in [t["id"] for t in tenants.list_tenants()] and _rows(A)["users"] == 0           # rows gone, the tenant row stays
    monkeypatch.setattr(graph.graph_service, "delete_tenant_graph", lambda: {"success": True})
    again = tenant_data.erase_tenant(A, "erase " + A)
    assert again["complete"] is True and A not in [t["id"] for t in tenants.list_tenants()]


def test_the_office_files_step_never_removes_a_folder_that_is_not_the_tenants(monkeypatch, tmp_path):
    _seed(A, "OLLAMA_MODEL")
    _suspend(A)
    keep = tmp_path / "shared-folder"
    keep.mkdir()
    (keep / "x.txt").write_text("keep me")
    monkeypatch.setattr(office_files, "out_dir", lambda: str(keep))
    proof = tenant_data.erase_tenant(A, "erase " + A)
    assert proof["steps"]["office_files"] == "failed" and proof["complete"] is False
    assert (keep / "x.txt").read_text() == "keep me"


def test_if_rows_are_left_behind_nothing_is_deleted():
    _seed(A, "OLLAMA_MODEL")
    _suspend(A)
    _sql("CREATE OR REPLACE FUNCTION pytest_tdat_keep() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RETURN NULL; END $$")
    _sql("CREATE TRIGGER pytest_tdat_keep BEFORE DELETE ON documents FOR EACH ROW EXECUTE FUNCTION pytest_tdat_keep()")
    try:
        before = _rows(A)
        with pytest.raises(tenants.TenantError) as e:
            tenant_data.erase_tenant(A, "erase " + A)
        assert e.value.status == 500 and e.value.message == "Rows were left behind, so nothing was deleted."
        assert _rows(A) == before                                                   # the whole delete was rolled back
        assert A in [t["id"] for t in tenants.list_tenants()]
    finally:
        _sql("DROP TRIGGER pytest_tdat_keep ON documents")
        _sql("DROP FUNCTION pytest_tdat_keep()")


def test_without_a_graph_that_step_is_skipped(monkeypatch):
    from core import graph
    _seed(A, "OLLAMA_MODEL")
    _suspend(A)
    monkeypatch.setattr(graph.graph_service, "driver", None)
    proof = tenant_data.erase_tenant(A, "erase " + A)
    assert proof["steps"]["graph"] == "skipped (no graph)" and proof["complete"] is True


def test_the_graph_method_refuses_the_default_tenant_and_uses_the_tenants_labels(monkeypatch):
    from core import graph
    svc = graph.GraphService.__new__(graph.GraphService)
    log = []

    class S:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def run(self, q, **p):
            log.append(q)

            class R:
                def single(self): return {"removed": 3}
            return R()
    svc.driver = type("D", (), {"session": lambda self: S()})()
    assert svc.delete_tenant_graph()["success"] is False and log == []              # default tenant: nothing
    with tenant.use_tenant("acme"):
        out = svc.delete_tenant_graph()
    assert out == {"success": True, "skipped": False, "nodes_removed": 6}
    assert all("`Entity__acme`" in q or "`Document__acme`" in q for q in log) and len(log) == 2 and all("DETACH DELETE" in q for q in log)
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    log.clear()
    with tenant.use_tenant("acme"):
        assert svc.delete_tenant_graph()["success"] is False and log == []


def test_the_database_function_deletes_only_a_suspended_non_default_tenant():
    tenants.create(A, "A")
    assert _sql("SELECT ragleap_tenant_delete(%s)", (A,), fetch=True) == [(False,)]          # active
    assert _sql("SELECT ragleap_tenant_delete('default')", fetch=True) == [(False,)]
    _sql("UPDATE tenants SET status = 'suspended' WHERE id = 'default'")                  # by hand: the module never does this
    try:
        assert _sql("SELECT ragleap_tenant_delete('default')", fetch=True) == [(False,)]
    finally:
        _sql("UPDATE tenants SET status = 'active' WHERE id = 'default'")
    _suspend(A)
    assert _sql("SELECT ragleap_tenant_delete(%s)", (A,), fetch=True) == [(True,)]
    assert _sql("SELECT ragleap_tenant_delete(%s)", (A,), fetch=True) == [(False,)]
    assert _sql("SELECT has_function_privilege('public', 'ragleap_tenant_delete(text)', 'EXECUTE')", fetch=True) == [(False,)]


# ---- the routes ----

@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    monkeypatch.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)
    return TestClient(api_module.app)


def test_the_operator_exports_and_erases_through_the_routes(client, monkeypatch):
    from core import graph
    monkeypatch.setattr(graph.graph_service, "driver", None)
    key = {"x-api-key": _seed(A, "OLLAMA_MODEL")}
    r = client.get("/tenants/%s/export" % A, headers=OP)
    assert r.status_code == 200 and r.json()["counts"]["users"] == 1 and len(r.json()["sha256"]) == 64
    assert client.post("/tenants/%s/erase" % A, headers=OP, json={"confirm": "erase " + A}).status_code == 409
    client.post("/tenants/%s/suspend" % A, headers=OP)
    assert client.post("/tenants/%s/erase" % A, headers=OP, json={"confirm": "nope"}).status_code == 400
    assert client.post("/tenants/%s/erase" % A, headers=OP).status_code == 422
    done = client.post("/tenants/%s/erase" % A, headers=OP, json={"confirm": "erase " + A})
    assert done.status_code == 200 and done.json()["complete"] is True and done.json()["retained"] == {"agent_run_starts": 1}
    assert client.get("/tenants/%s/export" % A, headers=OP).status_code == 404
    assert client.get("/audit", headers=key).status_code == 401                    # its key is gone


def test_only_the_operator_may_export_or_erase(client):
    key = {"x-api-key": _seed(A, "OLLAMA_MODEL")}
    other = {"x-api-key": _seed(B, "OPENAI_API_KEY")}
    for method, path, body in (("get", "/tenants/%s/export" % A, None), ("post", "/tenants/%s/erase" % A, {"confirm": "erase " + A})):
        for headers in (key, other):
            r = getattr(client, method)(path, headers=headers, **({"json": body} if body else {}))
            assert r.status_code == 403 and r.json() == {"detail": "Only the operator can manage tenants."}, (path, headers)
    with tenant.use_tenant("default"):
        viewer = users.create_user(MARK + "vera", "viewer")
        vkey = {"x-api-key": users.create_key(viewer["id"])["key"]}
    assert client.get("/tenants/%s/export" % A, headers=vkey).status_code == 403
    assert client.post("/tenants/%s/erase" % A, headers=vkey, json={"confirm": "erase " + A}).status_code == 403
    assert client.get("/tenants/%s/export" % A).status_code == 401
    assert _rows(A)["users"] == 1


def test_flag_off_the_routes_are_not_there(client, monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED")
    assert client.get("/tenants/x/export", headers=OP).json() == {"detail": "Not enabled."}
    assert client.post("/tenants/x/erase", headers=OP, json={"confirm": "erase x"}).status_code == 404
