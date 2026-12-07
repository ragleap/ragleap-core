"""The guard against the real thing (scratch database): the restricted role passes it, and it notices each way row-level security can be
undone. Skipped when the test role cannot create databases and roles."""
import os
import pathlib
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2 import extensions  # noqa: E402

from core import tenant_guard  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core_test")
APP_PW = "app_" + uuid.uuid4().hex
DBNAME = "tgrd_" + uuid.uuid4().hex[:10]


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


@pytest.fixture
def as_app(world, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "on")
    monkeypatch.setenv("DATABASE_URL", world["app_url"])
    tenant_guard.reset()
    yield
    tenant_guard.reset()


def test_the_restricted_role_with_the_policies_passes(as_app):
    assert tenant_guard.status(force=True) == {"ok": True, "problems": [], "tables_without_policy": []}
    tenant_guard.check("acme")                                                  # served


def test_the_owner_role_does_not_pass_even_with_the_policies(world, monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("DATABASE_URL", world["owner_url"])
    tenant_guard.reset()
    s = tenant_guard.status(force=True)
    assert s["ok"] is False and "role_is_superuser" in s["problems"] and s["tables_without_policy"] == []


def test_a_table_without_force_or_without_its_policy_is_named(world, as_app):
    _admin("ALTER TABLE documents NO FORCE ROW LEVEL SECURITY", DBNAME)
    try:
        s = tenant_guard.status(force=True)
        assert s["ok"] is False and s["tables_without_policy"] == ["documents"] and s["problems"] == ["tables_without_policy"]
    finally:
        _admin("ALTER TABLE documents FORCE ROW LEVEL SECURITY", DBNAME)
    _admin("DROP POLICY ragleap_tenant_isolation ON chunks", DBNAME)
    try:
        assert tenant_guard.status(force=True)["tables_without_policy"] == ["chunks"]
    finally:
        _admin("CREATE POLICY ragleap_tenant_isolation ON chunks FOR ALL USING (tenant_id = ragleap_tenant()) "
               "WITH CHECK (tenant_id = ragleap_tenant())", DBNAME)
    assert tenant_guard.status(force=True)["ok"] is True


def test_a_bypass_role_is_noticed(world, as_app):
    _admin("ALTER ROLE ragleap_app BYPASSRLS")
    try:
        s = tenant_guard.status(force=True)
        assert s["ok"] is False and s["problems"] == ["role_bypasses_rls"]
    finally:
        _admin("ALTER ROLE ragleap_app NOBYPASSRLS")
    assert tenant_guard.status(force=True)["ok"] is True
