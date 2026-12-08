"""Exporting and erasing a tenant as the restricted application role with row-level security applied (scratch database). Skipped when the
test role cannot create databases and roles."""
import os
import pathlib
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2 import extensions  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core_test")
APP_PW = "app_" + uuid.uuid4().hex
DBNAME = "tdat_" + uuid.uuid4().hex[:10]


def _base(**over):
    d = extensions.parse_dsn(BASE_URL)
    d.update(over)
    return " ".join("%s=%s" % (k, v) for k, v in d.items())


def _admin(sql, dbname="postgres"):
    conn = psycopg2.connect(_base(dbname=dbname))
    conn.autocommit = True
    try:
        cur = conn.cursor()
        cur.execute(sql)
        return cur.fetchall() if cur.description else None
    finally:
        conn.close()


@pytest.fixture(scope="module")
def world():
    try:
        ok = _admin("SELECT rolsuper OR (rolcreatedb AND rolcreaterole) FROM pg_roles WHERE rolname = current_user")
    except Exception:
        pytest.skip("no database")
    if not ok[0][0]:
        pytest.skip("needs a role that can create databases and roles")
    _admin("CREATE DATABASE %s" % DBNAME)
    try:
        schema = (ROOT / "db" / "schema.sql").read_text(encoding="utf-8")
        _admin(schema, DBNAME)
        _admin((ROOT / "db" / "tenant_rls.sql").read_text(encoding="utf-8"), DBNAME)
        _admin("ALTER ROLE ragleap_app LOGIN PASSWORD '%s'" % APP_PW)
        d = extensions.parse_dsn(BASE_URL)
        yield {"app_url": "postgresql://ragleap_app:%s@%s:%s/%s" % (APP_PW, d.get("host", "localhost"), d.get("port", "5432"), DBNAME),
               "owner_url": "postgresql://%s:%s@%s:%s/%s" % (d.get("user"), d.get("password", ""), d.get("host", "localhost"),
                                                             d.get("port", "5432"), DBNAME)}
    finally:
        _admin("DROP DATABASE IF EXISTS %s WITH (FORCE)" % DBNAME)
        for r in ("ragleap_app", "ragleap_backup", "ragleap_auth"):
            _admin("DROP ROLE IF EXISTS %s" % r)




def _super(world, sql, params=None):
    conn = psycopg2.connect(world["owner_url"])
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        out = cur.fetchall() if cur.description else None
        conn.commit()
        return out
    finally:
        conn.close()




def _seed(world, tenant_id, n):
    uid = _super(world, "INSERT INTO users (name, role, status, tenant_id) VALUES (%s, 'owner', 'active', %s) RETURNING id",
                 ("u-%s-%d" % (tenant_id, n), tenant_id))[0][0]
    _super(world, "INSERT INTO user_keys (user_id, key_hash, key_prefix, tenant_id) VALUES (%s, %s, 'rl_x', %s)", (uid, "h" + uuid.uuid4().hex, tenant_id))
    _super(world, "INSERT INTO documents (filename, tenant_id) VALUES (%s, %s)", ("d-%s.txt" % tenant_id, tenant_id))
    _super(world, "INSERT INTO agent_run_starts (spawn_id, run_id, parent_id, depth, forced, key_id, sig, tenant_id) "
                  "VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), 1, false, 'k', 's', %s)", (tenant_id,))


def _counts(world, tenant_id):
    return {t: _super(world, 'SELECT count(*) FROM "%s" WHERE tenant_id = %%s' % t, (tenant_id,))[0][0]
            for t in ("users", "user_keys", "documents", "agent_run_starts")}


@pytest.fixture
def as_app(world, monkeypatch, tmp_path):
    from core import tenant
    from core.employees import _db
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("OFFICE_FILES_DIR", str(tmp_path))
    monkeypatch.setattr(_db, "DATABASE_URL", world["app_url"])
    monkeypatch.setattr("core.graph.graph_service.driver", None)
    tenant.forget_status()
    yield
    tenant.forget_status()


def test_the_restricted_role_exports_and_erases_one_tenant_only(world, as_app):
    from core import tenant_data
    assert _super(world, "SELECT ragleap_tenant_create('rdat-a', 'A'), ragleap_tenant_create('rdat-b', 'B')") == [(True, True)]
    _seed(world, "rdat-a", 1)
    _seed(world, "rdat-b", 2)
    exp = tenant_data.export_tenant("rdat-a")
    assert exp["counts"]["users"] == 1 and exp["counts"]["documents"] == 1 and exp["counts"]["user_keys"] == 1
    assert all("key_hash" not in r for r in exp["tables"]["user_keys"]) and "rdat-b" not in str(exp["tables"])
    from core import tenants
    with pytest.raises(tenants.TenantError) as e:
        tenant_data.erase_tenant("rdat-a", "erase rdat-a")                          # not suspended yet
    assert e.value.status == 409
    tenants.set_status("rdat-a", "suspended")
    proof = tenant_data.erase_tenant("rdat-a", "erase rdat-a")
    assert proof["complete"] is True and proof["retained"] == {"agent_run_starts": 1} and proof["rows_deleted"]["users"] == 1
    assert _counts(world, "rdat-a") == {"users": 0, "user_keys": 0, "documents": 0, "agent_run_starts": 1}
    assert _counts(world, "rdat-b") == {"users": 1, "user_keys": 1, "documents": 1, "agent_run_starts": 1}
    assert _super(world, "SELECT id FROM tenants WHERE id LIKE 'rdat-%' ORDER BY 1") == [("rdat-b",)]


def test_the_app_role_cannot_delete_a_tenant_row_by_itself_and_the_function_is_only_for_it(world):
    assert _super(world, "SELECT has_function_privilege('ragleap_app', 'ragleap_tenant_delete(text)', 'EXECUTE'), "
                         "has_function_privilege('ragleap_backup', 'ragleap_tenant_delete(text)', 'EXECUTE')") == [(True, False)]
    conn = psycopg2.connect(world["app_url"])
    try:
        cur = conn.cursor()
        with pytest.raises(psycopg2.Error):
            cur.execute("DELETE FROM tenants WHERE id = 'rdat-b'")
    finally:
        conn.close()
    assert _super(world, "SELECT count(*) FROM tenants WHERE id = 'rdat-b'") == [(1,)]
