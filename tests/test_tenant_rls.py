"""Row-level security (db/tenant_rls.sql), tested as the real restricted application role on real PostgreSQL with two tenants.

The tests make their own database, apply db/schema.sql and db/tenant_rls.sql there, and drop it afterwards, so the shared test database is
not changed. They need a role that can create databases and roles (the usual superuser of a test server) and skip otherwise.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2 import extensions  # noqa: E402

from core import db, tenant  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tenant_inventory as inv  # noqa: E402

TENANT_TABLES = sorted(n for n, i in inv.TABLES.items() if i["scope"] != "global")
APP_PW = "app_" + uuid.uuid4().hex
BACKUP_PW = "bk_" + uuid.uuid4().hex
DBNAME = "rls_" + uuid.uuid4().hex[:10]


BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core_test")     # read once: the fixtures change the variable


def _dsn(**over):
    d = extensions.parse_dsn(BASE_URL)
    d.update(over)
    return " ".join("%s=%s" % (k, v) for k, v in d.items())


def _admin(sql=None, dbname="postgres", autocommit=True):
    conn = psycopg2.connect(_dsn(dbname=dbname))
    conn.autocommit = autocommit
    if sql is None:
        return conn
    try:
        cur = conn.cursor()
        cur.execute(sql)
        return cur.fetchall() if cur.description else None
    finally:
        conn.close()


def _run_file(name, dbname):
    conn = _admin(dbname=dbname)
    try:
        conn.cursor().execute((ROOT / "db" / name).read_text(encoding="utf-8"))
    finally:
        conn.close()


@pytest.fixture(scope="module")
def world():
    try:
        me = _admin("SELECT rolsuper OR (rolcreatedb AND rolcreaterole) FROM pg_roles WHERE rolname = current_user")
    except Exception:
        pytest.skip("no database")
    if not me[0][0]:
        pytest.skip("needs a role that can create databases and roles")
    _admin("CREATE DATABASE %s" % DBNAME)
    try:
        _run_file("schema.sql", DBNAME)
        _run_file("schema.sql", DBNAME)  # the additive application schema must be safe to reapply
        _run_file("tenant_rls.sql", DBNAME)
        _admin("ALTER ROLE ragleap_app LOGIN PASSWORD '%s'" % APP_PW)
        _admin("ALTER ROLE ragleap_backup LOGIN PASSWORD '%s'" % BACKUP_PW)
        info = {"app": _dsn(dbname=DBNAME, user="ragleap_app", password=APP_PW),
                "backup": _dsn(dbname=DBNAME, user="ragleap_backup", password=BACKUP_PW),
                "admin": _dsn(dbname=DBNAME)}
        yield info
    finally:
        _admin("DROP DATABASE IF EXISTS %s WITH (FORCE)" % DBNAME)
        _admin("DROP ROLE IF EXISTS ragleap_app")
        _admin("DROP ROLE IF EXISTS ragleap_backup")
        _admin("DROP ROLE IF EXISTS ragleap_auth")


@pytest.fixture(autouse=True)
def clean(request):
    yield
    if "world" in request.fixturenames:
        w = request.getfixturevalue("world")
        _super(w, "DELETE FROM documents; DELETE FROM employee_memory; DELETE FROM llm_usage")


@pytest.fixture()
def app(world, monkeypatch):
    """The real modules, pointed at the restricted role, multi-tenant on and strict."""
    from core import document_store, ingest, retrieval
    from core.employees import _db as employees_db
    from core.integrations import service
    url = "postgresql://ragleap_app:%s@%s:%s/%s" % (APP_PW, *_hostport(), DBNAME)
    monkeypatch.setenv("DATABASE_URL", url)
    for mod in (employees_db, ingest, retrieval, service):
        monkeypatch.setattr(mod, "DATABASE_URL", url, raising=False)
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("MULTI_TENANT_STRICT", "true")
    return {"document_store": document_store}


def _hostport():
    d = extensions.parse_dsn(_dsn())
    return d.get("host", "localhost"), d.get("port", "5432")


def _super(world, sql, params=None):
    conn = psycopg2.connect(world["admin"])
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        out = cur.fetchall() if cur.description else None
        conn.commit()
        return out
    finally:
        conn.close()


def _as(who, fn):
    with tenant.use_tenant(who):
        return fn()


# ---- the role and the policies ----

def test_the_application_role_is_not_privileged_and_owns_nothing(world):
    conn = psycopg2.connect(world["app"])
    try:
        cur = conn.cursor()
        cur.execute("SELECT rolsuper, rolbypassrls, rolcreatedb, rolcreaterole FROM pg_roles WHERE rolname = current_user")
        assert cur.fetchone() == (False, False, False, False)
        cur.execute("SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner = current_user")
        assert cur.fetchone()[0] == 0
    finally:
        conn.close()


def test_every_tenant_table_is_protected_and_forced_and_the_list_matches_the_inventory(world):
    rows = _super(world, "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                         "WHERE n.nspname = 'public' AND c.relkind = 'r' AND c.relname = ANY(%s)", (TENANT_TABLES,))
    assert sorted(r[0] for r in rows) == TENANT_TABLES and all(r[1] and r[2] for r in rows)
    pol = _super(world, "SELECT tablename FROM pg_policies WHERE policyname = 'ragleap_tenant_isolation'")
    assert sorted(r[0] for r in pol) == TENANT_TABLES
    assert _super(world, "SELECT relrowsecurity FROM pg_class WHERE relname = 'tenants'") == [(False,)]
    sql = (ROOT / "db" / "tenant_rls.sql").read_text()
    assert sorted(set(__import__("re").findall(r"ALTER TABLE (\w+) FORCE ROW LEVEL SECURITY;", sql))) == TENANT_TABLES
    off = (ROOT / "db" / "tenant_rls_off.sql").read_text()
    assert sorted(set(__import__("re").findall(r"ALTER TABLE (\w+) DISABLE ROW LEVEL SECURITY;", off))) == TENANT_TABLES


def test_the_application_role_cannot_switch_off_the_policies_or_change_the_schema(world):
    conn = psycopg2.connect(world["app"])
    try:
        cur = conn.cursor()
        for sql in ("ALTER TABLE documents DISABLE ROW LEVEL SECURITY", "DROP POLICY ragleap_tenant_isolation ON documents",
                    "ALTER TABLE documents NO FORCE ROW LEVEL SECURITY", "CREATE TABLE sneaky (x int)", "DROP TABLE documents",
                    "INSERT INTO tenants (id) VALUES ('evil')", "DELETE FROM tenants", "TRUNCATE tenants", "ALTER ROLE ragleap_app BYPASSRLS"):
            with pytest.raises(psycopg2.Error):
                cur.execute(sql)
            conn.rollback()
    finally:
        conn.close()


def test_a_superuser_sees_every_tenant_which_is_why_the_application_must_not_be_one(world, app):
    _as("acme", lambda: _insert_doc("acme_only.pdf"))
    assert _super(world, "SELECT count(*) FROM documents WHERE filename = 'acme_only.pdf'") == [(1,)]       # no policy applies to a superuser
    assert _as("beta", lambda: _count_docs("acme_only.pdf")) == 0                                              # the restricted role does not see it


def _insert_doc(name):
    conn = db.connect(os.environ["DATABASE_URL"])
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO documents (filename) VALUES (%s) RETURNING id, tenant_id", (name,))
        row = cur.fetchone()
        conn.commit()
        return row
    finally:
        conn.close()


def _count_docs(name=None):
    conn = db.connect(os.environ["DATABASE_URL"])
    try:
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM documents WHERE filename = %s" if name else "SELECT count(*) FROM documents", (name,) if name else None)
        return cur.fetchone()[0]
    finally:
        conn.close()


# ---- strict ----

def test_a_connection_with_no_tenant_is_refused_even_if_it_skips_the_connection_function(world):
    conn = psycopg2.connect(world["app"])                         # not through core.db: nothing sets the tenant
    try:
        cur = conn.cursor()
        for sql in ("SELECT count(*) FROM documents", "INSERT INTO documents (filename) VALUES ('x')", "SELECT count(*) FROM employee_memory"):
            with pytest.raises(psycopg2.Error) as e:
                cur.execute(sql)
            assert "No tenant is set" in str(e.value)
            conn.rollback()
    finally:
        conn.close()


# ---- isolation through the real modules ----

def test_documents_are_only_seen_and_deleted_by_their_own_tenant(app):
    ds = app["document_store"]
    a_id, a_tenant = _as("acme", lambda: _insert_doc("ctest_a.pdf"))
    b_id, b_tenant = _as("beta", lambda: _insert_doc("ctest_b.pdf"))
    assert (a_tenant, b_tenant) == ("acme", "beta")
    assert [d["filename"] for d in _as("acme", lambda: ds.list_documents(100))] == ["ctest_a.pdf"]
    assert [d["filename"] for d in _as("beta", lambda: ds.list_documents(100))] == ["ctest_b.pdf"]
    assert _as("beta", lambda: ds.delete_document(str(a_id))) is False                     # cannot delete another tenant's document
    assert [d["filename"] for d in _as("acme", lambda: ds.list_documents(100))] == ["ctest_a.pdf"]
    assert _as("acme", lambda: ds.delete_document(str(a_id))) is True
    assert _as("default", lambda: ds.list_documents(100)) == []


def _bundle(text):
    from core import memory_admin as ma
    items = [{"text": text, "tags": ["t_rls"], "importance": 0.5, "review_after_days": 90}]
    return {"format": "ragleap-memory-export-1", "count": 1, "items": items, "sha256": ma._digest(items)}


def test_memory_entries_cannot_be_read_changed_forgotten_pruned_or_exported_across_tenants(app):
    from core import memory_admin as ma
    assert _as("acme", lambda: ma.import_entries(_bundle("secret text of tenant acme only")))["imported"] == 1
    assert _as("beta", lambda: ma.import_entries(_bundle("different text that belongs to tenant beta")))["imported"] == 1
    a = _as("acme", lambda: ma.list_entries(source="import"))
    b = _as("beta", lambda: ma.list_entries(source="import"))
    assert a["total"] == 1 and b["total"] == 1 and a["items"][0]["id"] != b["items"][0]["id"]
    a_id, b_id = a["items"][0]["id"], b["items"][0]["id"]
    assert _as("beta", lambda: ma.get_entry(a_id))["status"] == 404
    assert _as("beta", lambda: ma.update_entry(a_id, {"disabled": False}))["status"] == 404
    assert _as("beta", lambda: ma.list_versions(a_id))["versions"] == []
    assert _as("beta", lambda: ma.mark_reviewed(a_id))["status"] == 404
    assert _as("beta", lambda: ma.forget(a_id))["status"] == 404
    assert _as("beta", lambda: ma.prune([a_id]))["deleted"] == []
    assert _as("default", lambda: ma.list_entries(source="import"))["total"] == 0
    texts_b = [i["text"] for i in _as("beta", lambda: ma.export_entries())["items"]]
    assert "secret text of tenant acme only" not in texts_b and "different text that belongs to tenant beta" in texts_b
    assert _as("acme", lambda: ma.get_entry(a_id))["ok"] is True
    assert _as("acme", lambda: ma.forget(a_id))["ok"] is True
    assert _as("beta", lambda: ma.get_entry(b_id))["ok"] is True                     # forgetting one tenant's entry leaves the other's


@pytest.mark.xfail(strict=True, reason="KNOWN GAP: unique keys are still global (scripts/tenant_inventory.py, widen). A second tenant that imports a text "
                                       "another tenant already has is silently skipped, which also tells it that the text exists. The next step widens the "
                                       "keys; this test then passes, strict xfail fails, and the marker must be removed.")
def test_the_same_text_in_two_tenants_does_not_clash(app):
    from core import memory_admin as ma
    assert _as("acme", lambda: ma.import_entries(_bundle("the very same text in two tenants")))["imported"] == 1
    assert _as("beta", lambda: ma.import_entries(_bundle("the very same text in two tenants")))["imported"] == 1


def test_raw_sql_from_the_application_role_is_also_contained(app):
    _as("acme", lambda: _insert_doc("ctest_raw_a.pdf"))
    _as("beta", lambda: _insert_doc("ctest_raw_b.pdf"))
    conn = _as("beta", lambda: db.connect(os.environ["DATABASE_URL"]))
    try:
        cur = conn.cursor()
        cur.execute("UPDATE documents SET filename = 'hacked'")
        assert cur.rowcount == 1                                                # only beta's own row
        cur.execute("DELETE FROM documents")
        assert cur.rowcount == 1
        conn.rollback()
        with pytest.raises(psycopg2.Error) as e:
            cur.execute("INSERT INTO documents (filename, tenant_id) VALUES ('forged', 'acme')")       # writing into another tenant
        assert "row-level security" in str(e.value)
        conn.rollback()
        cur.execute("UPDATE documents SET tenant_id = 'acme' WHERE filename = 'ctest_raw_b.pdf'")      # moving a row to another tenant
        conn.rollback()
    except psycopg2.Error:
        conn.rollback()
    finally:
        conn.close()
    assert _as("acme", lambda: _count_docs("ctest_raw_a.pdf")) == 1
    assert _as("beta", lambda: _count_docs("ctest_raw_b.pdf")) == 1


def test_moving_a_row_to_another_tenant_is_refused(app):
    _as("beta", lambda: _insert_doc("ctest_move.pdf"))
    conn = _as("beta", lambda: db.connect(os.environ["DATABASE_URL"]))
    try:
        cur = conn.cursor()
        with pytest.raises(psycopg2.Error) as e:
            cur.execute("UPDATE documents SET tenant_id = 'acme' WHERE filename = 'ctest_move.pdf'")
        assert "row-level security" in str(e.value)
    finally:
        conn.rollback()
        conn.close()


def test_what_the_app_role_can_still_do_for_its_own_tenant(app):
    """Not a vacuous test: the role is not locked out. It reads and writes its own rows and the usage table."""
    conn = _as("gamma", lambda: db.connect(os.environ["DATABASE_URL"]))
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO llm_usage (role) VALUES ('t_rls') RETURNING tenant_id")
        assert cur.fetchone()[0] == "gamma"
        cur.execute("SELECT count(*) FROM llm_usage WHERE role = 't_rls'")
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT id FROM tenants WHERE id = 'default'")
        assert cur.fetchone() == ("default",)                                   # the list of tenants is readable
        conn.rollback()
    finally:
        conn.close()


# ---- backups ----

@pytest.mark.skipif(shutil.which("pg_dump") is None, reason="pg_dump is not installed")
def test_pg_dump_fails_for_the_app_role_and_works_for_the_backup_role_and_contains_every_tenant(world, app):
    _as("acme", lambda: _insert_doc("ctest_dump_acme.pdf"))
    _as("beta", lambda: _insert_doc("ctest_dump_beta.pdf"))
    d = extensions.parse_dsn(world["backup"])
    env = dict(os.environ, PGPASSWORD=BACKUP_PW)
    cmd = ["pg_dump", "-h", d.get("host", "localhost"), "-p", d.get("port", "5432"), "-U", "ragleap_backup", "-d", DBNAME, "--data-only", "-t", "documents"]
    out = subprocess.run(cmd, capture_output=True, text=True, env=env)
    assert out.returncode == 0 and "ctest_dump_acme.pdf" in out.stdout and "ctest_dump_beta.pdf" in out.stdout
    bad = subprocess.run(cmd[:6] + ["ragleap_app"] + cmd[7:], capture_output=True, text=True, env=dict(os.environ, PGPASSWORD=APP_PW))
    assert bad.returncode != 0 and "row-level security" in bad.stderr.lower()


# Two mutations of db/tenant_rls.sql are equivalent and are not tests: a policy without WITH CHECK uses its USING condition for writes too,
# and the ALTER ROLE lines that follow each CREATE ROLE set the attributes again (so a wrong CREATE ROLE is repaired). The ALTER ROLE lines
# themselves are tested through the role attribute checks above.

# ---- the off switch, last because it changes the database ----

def test_the_off_script_removes_the_policies_and_the_strict_setting_and_both_scripts_can_run_twice(world, app):
    _run_file("tenant_rls.sql", DBNAME)                           # twice
    _run_file("tenant_rls_off.sql", DBNAME)
    _run_file("tenant_rls_off.sql", DBNAME)                       # twice
    _super(world, "INSERT INTO documents (filename, tenant_id) VALUES ('ctest_off_1', 'acme'), ('ctest_off_2', 'beta')")
    assert _super(world, "SELECT count(*) FROM pg_policies WHERE policyname = 'ragleap_tenant_isolation'") == [(0,)]
    assert _super(world, "SELECT count(*) FROM pg_class WHERE relrowsecurity AND relname = ANY(%s)", (TENANT_TABLES,)) == [(0,)]
    assert _super(world, "SELECT count(*) FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole WHERE r.rolname = 'ragleap_app' "
                         "AND s.setconfig::text LIKE '%app.tenant_strict%'") == [(0,)]              # the strict setting of the role is gone too
    assert _super(world, "SELECT r.rolname, has_function_privilege('ragleap_app', 'ragleap_auth_key(text)', 'EXECUTE') "
                         "FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner WHERE p.proname = 'ragleap_auth_key'") != [("ragleap_auth", True)]
    assert _super(world, "SELECT r.rolname <> 'ragleap_auth' FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner "
                         "WHERE p.proname = 'ragleap_auth_key'") == [(True,)]                      # the login function is back with the owner
    assert _super(world, "SELECT has_function_privilege('ragleap_app', 'ragleap_auth_key(text)', 'EXECUTE')") == [(False,)]
    conn = psycopg2.connect(world["app"])
    try:
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM documents")                # no tenant set and no policy any more: works
        assert cur.fetchone()[0] == 2                                  # every tenant's rows, because nothing filters now
    finally:
        conn.close()
    _run_file("tenant_rls.sql", DBNAME)                           # and back on
    assert _super(world, "SELECT count(*) FROM pg_policies WHERE policyname = 'ragleap_tenant_isolation'") == [(len(TENANT_TABLES),)]
    assert _super(world, "SELECT r.rolname FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner WHERE p.proname = 'ragleap_auth_key'") == [("ragleap_auth",)]
    assert _super(world, "SELECT count(*) FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole WHERE r.rolname = 'ragleap_app' "
                         "AND s.setconfig::text LIKE '%app.tenant_strict=on%'") == [(1,)]
