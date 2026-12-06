"""A scheduled job run for every tenant, as the restricted application role with row-level security on (scratch database).
Skipped when the test role cannot create databases and roles."""
import os
import pathlib
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2 import extensions  # noqa: E402

from core import db, tenant  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core_test")
APP_PW = "app_" + uuid.uuid4().hex
DBNAME = "jobs_" + uuid.uuid4().hex[:10]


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
        _admin((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"), DBNAME)
        _admin((ROOT / "db" / "tenant_rls.sql").read_text(encoding="utf-8"), DBNAME)
        _admin("ALTER ROLE ragleap_app LOGIN PASSWORD '%s'" % APP_PW)
        _admin("INSERT INTO tenants (id, status) VALUES ('acme', 'active'), ('beta', 'active'), ('old', 'suspended')", DBNAME)
        _admin("INSERT INTO documents (filename, tenant_id) VALUES ('a1', 'acme'), ('a2', 'acme'), ('b1', 'beta'), ('o1', 'old'), ('d1', 'default')", DBNAME)
        d = extensions.parse_dsn(BASE_URL)
        yield "postgresql://ragleap_app:%s@%s:%s/%s" % (APP_PW, d.get("host", "localhost"), d.get("port", "5432"), DBNAME)
    finally:
        _admin("DROP DATABASE IF EXISTS %s WITH (FORCE)" % DBNAME)
        for r in ("ragleap_app", "ragleap_backup", "ragleap_auth"):
            _admin("DROP ROLE IF EXISTS %s" % r)


def test_a_scheduled_job_sees_only_each_tenants_rows_and_skips_suspended_tenants(world, monkeypatch):
    from core.employees import _db as employees_db
    monkeypatch.setenv("DATABASE_URL", world)
    monkeypatch.setattr(employees_db, "DATABASE_URL", world, raising=False)
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("MULTI_TENANT_STRICT", "true")

    def job():
        conn = db.connect(world)
        try:
            cur = conn.cursor()
            cur.execute("SELECT tenant_id, array_agg(filename ORDER BY filename) FROM documents GROUP BY tenant_id")
            return tenant.current_tenant(), cur.fetchall()
        finally:
            conn.close()
    assert tenant.active_tenants() == ["acme", "beta", "default"]
    out = tenant.each_tenant(job)
    assert out == [("acme", [("acme", ["a1", "a2"])]), ("beta", [("beta", ["b1"])]), ("default", [("default", ["d1"])])]
    assert tenant.current_tenant() == "default"
    # a job that is NOT run per tenant sees only the default tenant: this is why scheduled jobs go through each_tenant
    assert job() == ("default", [("default", ["d1"])])
