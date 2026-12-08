"""Creating and suspending tenants with row-level security applied (scratch database, the restricted application role): ragleap_app may not
write the tenants table itself, but may run the two functions that do. Skipped when the test role cannot create databases and roles."""
import os
import pathlib
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2 import extensions  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core_test")
APP_PW = "app_" + uuid.uuid4().hex
DBNAME = "tadm_" + uuid.uuid4().hex[:10]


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


def _as_app(world, sql, params=None):
    conn = psycopg2.connect(world["app_url"])
    try:
        cur = conn.cursor()
        try:
            cur.execute(sql, params)
            out = cur.fetchall() if cur.description else None
            conn.commit()
            return out
        except psycopg2.Error as e:
            conn.rollback()
            return type(e).__name__
    finally:
        conn.close()


def test_the_app_role_cannot_write_tenants_but_can_run_the_two_functions(world):
    assert _as_app(world, "INSERT INTO tenants (id, name) VALUES ('sneaky', 'x')") == "InsufficientPrivilege"
    assert _as_app(world, "UPDATE tenants SET status = 'suspended' WHERE id = 'default'") == "InsufficientPrivilege"
    assert _as_app(world, "DELETE FROM tenants WHERE id = 'default'") == "InsufficientPrivilege"
    assert _as_app(world, "SELECT ragleap_tenant_create('rlsco', 'Rls Co')") == [(True,)]
    assert _as_app(world, "SELECT ragleap_tenant_create('rlsco', 'Again')") == [(False,)]
    assert _as_app(world, "SELECT id, status FROM tenants ORDER BY id") == [("default", "active"), ("rlsco", "active")]
    assert _as_app(world, "SELECT ragleap_tenant_set_status('rlsco', 'suspended')") == [(True,)]
    assert _as_app(world, "SELECT ragleap_tenant_set_status('default', 'suspended')") == [(False,)]
    assert _as_app(world, "SELECT ragleap_tenant_set_status('rlsco', 'bogus')") == [(False,)]
    assert _as_app(world, "SELECT status FROM tenants WHERE id = 'rlsco'") == [("suspended",)]
    assert _as_app(world, "SELECT ragleap_tenant_create('Bad Id', 'x')") == "CheckViolation"


def test_only_the_app_role_may_execute_the_functions(world):
    row = _super(world, "SELECT has_function_privilege('ragleap_app', 'ragleap_tenant_create(text, text)', 'EXECUTE'), "
                        "has_function_privilege('ragleap_app', 'ragleap_tenant_set_status(text, text)', 'EXECUTE'), "
                        "has_function_privilege('ragleap_backup', 'ragleap_tenant_create(text, text)', 'EXECUTE'), "
                        "has_function_privilege('ragleap_backup', 'ragleap_tenant_set_status(text, text)', 'EXECUTE')")
    assert row == [(True, True, False, False)]


def test_turning_row_level_security_off_takes_the_grants_back(world):
    _super(world, (ROOT / "db" / "tenant_rls_off.sql").read_text(encoding="utf-8"))
    assert _super(world, "SELECT has_function_privilege('ragleap_app', 'ragleap_tenant_create(text, text)', 'EXECUTE'), "
                         "has_function_privilege('ragleap_app', 'ragleap_tenant_set_status(text, text)', 'EXECUTE')") == [(False, False)]
    _super(world, (ROOT / "db" / "tenant_rls.sql").read_text(encoding="utf-8"))
    assert _super(world, "SELECT has_function_privilege('ragleap_app', 'ragleap_tenant_create(text, text)', 'EXECUTE')") == [(True,)]
