"""Login sets the tenant (multi-tenant step 5): the key finds the person and the tenant; nothing in a request can set it.

Runs in a scratch database with db/tenant_rls.sql applied, as the restricted application role, through the real middleware and routes.
Skipped when the test role cannot create databases and roles.
"""
import os
import pathlib
import time
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2 import extensions  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from core import api as api_module  # noqa: E402
from core import db, sso, tenant, users  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core_test")
APP_PW = "app_" + uuid.uuid4().hex
DBNAME = "login_" + uuid.uuid4().hex[:10]
SHARED = "shared-key-" + uuid.uuid4().hex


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
        d = extensions.parse_dsn(BASE_URL)
        yield {"app_url": "postgresql://ragleap_app:%s@%s:%s/%s" % (APP_PW, d.get("host", "localhost"), d.get("port", "5432"), DBNAME),
               "admin": _base(dbname=DBNAME)}
    finally:
        _admin("DROP DATABASE IF EXISTS %s WITH (FORCE)" % DBNAME)
        for r in ("ragleap_app", "ragleap_backup", "ragleap_auth"):
            _admin("DROP ROLE IF EXISTS %s" % r)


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


@pytest.fixture()
def app(world, monkeypatch):
    from core import ingest, retrieval
    from core.employees import _db as employees_db
    from core.integrations import service
    monkeypatch.setenv("DATABASE_URL", world["app_url"])
    for mod in (employees_db, ingest, retrieval, service):
        monkeypatch.setattr(mod, "DATABASE_URL", world["app_url"], raising=False)
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("MULTI_TENANT_STRICT", "true")
    monkeypatch.setenv("MEMORY_ADMIN_ENABLED", "true")
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    monkeypatch.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)
    users._clear_cache()

    @api_module.app.get("/_test/tenant")
    def _t_get():
        return {"tenant": tenant.current_tenant()}

    @api_module.app.post("/_test/tenant")
    def _t_post(body: dict):
        return {"tenant": tenant.current_tenant(), "body": body}
    yield TestClient(api_module.app)
    api_module.app.router.routes[:] = [r for r in api_module.app.router.routes if not getattr(r, "path", "").startswith("/_test/")]
    users._clear_cache()
    c = psycopg2.connect(world["admin"])
    try:
        cur = c.cursor()
        cur.execute("DELETE FROM audit_events; DELETE FROM user_keys; DELETE FROM users; DELETE FROM employee_memory; DELETE FROM documents")
        c.commit()
    finally:
        c.close()


def _person(who, name, role="owner"):
    """A person and a personal key in tenant `who`, made the way the app makes them (as that tenant)."""
    with tenant.use_tenant(who):
        u = users.create_user(name, role)
        k = users.create_key(u["id"])
    return u, k["key"]


def _get(client, key, path="/_test/tenant", **kw):
    return client.get(path, headers=dict(kw.pop("headers", {}), **{"x-api-key": key}), **kw)


# ---- the lookup function and its role ----

def test_the_login_function_is_owned_by_the_auth_role_and_the_app_role_can_only_execute_it(world):
    row = _super(world, "SELECT r.rolname, p.prosecdef, r.rolbypassrls, r.rolsuper FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner "
                        "WHERE p.proname = 'ragleap_auth_key'")
    assert row == [("ragleap_auth", True, True, False)]
    assert _super(world, "SELECT has_function_privilege('ragleap_app', 'ragleap_auth_key(text)', 'EXECUTE'), "
                         "has_function_privilege('ragleap_backup', 'ragleap_auth_key(text)', 'EXECUTE')") == [(True, False)]
    # the auth role can only read three tables
    grants = _super(world, "SELECT table_name, privilege_type FROM information_schema.role_table_grants WHERE grantee = 'ragleap_auth' "
                           "AND table_schema = 'public' ORDER BY 1, 2")
    assert grants == [("user_channels", "SELECT"), ("user_keys", "SELECT"), ("users", "SELECT")]
    assert _super(world, "SELECT count(*) FROM pg_roles WHERE rolname = 'ragleap_auth' AND rolcanlogin") == [(0,)]
    cols = _super(world, "SELECT pg_get_function_result('ragleap_auth_key(text)'::regprocedure)")[0][0]
    assert "key_hash" not in cols and "user_tenant" in cols


def test_the_function_answers_for_any_tenant_but_only_for_a_real_active_key(world, app):
    u, key = _person("acme", "Ada")
    h = users.hash_key(key)
    conn = psycopg2.connect(world["app_url"])
    try:
        cur = conn.cursor()
        cur.execute("SELECT user_name, user_role, user_tenant FROM ragleap_auth_key(%s)", (h,))
        assert cur.fetchall() == [("Ada", "owner", "acme")]                    # no tenant is set on this connection, and that is fine here
        cur.execute("SELECT count(*) FROM ragleap_auth_key(%s)", ("0" * 64,))
        assert cur.fetchone()[0] == 0
        with pytest.raises(psycopg2.Error) as e:
            cur.execute("SELECT count(*) FROM users")                          # the table itself is still refused without a tenant
        assert "No tenant is set" in str(e.value)
    finally:
        conn.close()


# ---- the key finds the person and the tenant ----

def test_a_key_logs_in_as_its_own_tenant_and_only_that_tenants_rows_are_touched(app):
    ua, ka = _person("acme", "Ada")
    ub, kb = _person("beta", "Bob")
    a, b = users.resolve(ka), users.resolve(kb)
    assert (a["tenant"], a["name"], a["user_id"]) == ("acme", "Ada", ua["id"])
    assert (b["tenant"], b["name"], b["user_id"]) == ("beta", "Bob", ub["id"])
    assert users.resolve(ka)["tenant"] == "acme"                              # the cache keeps the tenant
    assert users.resolve("rlk_" + "x" * 40) is None and users.resolve(None) is None and users.resolve("") is None


def test_revoked_and_disabled_people_cannot_log_in_and_a_bad_tenant_is_refused(world, app):
    ua, ka = _person("acme", "Ada")
    ub, kb = _person("acme", "Cleo")
    assert users.resolve(ka) and users.resolve(kb)
    with tenant.use_tenant("acme"):
        users.update_user(ub["id"], status="disabled")
    users._clear_cache()
    assert users.resolve(kb) is None and users.resolve(ka)["tenant"] == "acme"
    _super(world, "UPDATE users SET tenant_id = 'Bad Tenant' WHERE id = %s", (ua["id"],))
    users._clear_cache()
    assert users.resolve(ka) is None                                           # a tenant that cannot be used: refuse, do not fall back


def test_last_used_is_written_in_the_tenant_of_the_key(world, app):
    ua, ka = _person("acme", "Ada")
    ub, kb = _person("beta", "Bob")
    users.resolve(ka)
    rows = dict(_super(world, "SELECT u.name, k.last_used_at IS NOT NULL FROM user_keys k JOIN users u ON u.id = k.user_id"))
    assert rows == {"Ada": True, "Bob": False}


# ---- through the real middleware ----

def test_the_request_runs_for_the_tenant_of_the_key_and_the_shared_key_is_the_default_tenant(app):
    _, ka = _person("acme", "Ada")
    _, kb = _person("beta", "Bob")
    assert _get(app, ka).json() == {"tenant": "acme"}
    assert _get(app, kb).json() == {"tenant": "beta"}
    assert _get(app, SHARED).json() == {"tenant": "default"}
    assert app.get("/_test/tenant").status_code == 401
    assert _get(app, "rlk_" + "y" * 40).status_code == 401


@pytest.mark.parametrize("name", ["x-tenant", "x-tenant-id", "tenant", "tenant-id", "x-forwarded-tenant", "x-ragleap-tenant", "x-org", "host"])
def test_a_tenant_in_a_header_is_ignored(app, name):
    _, ka = _person("acme", "Ada")
    assert _get(app, ka, headers={name: "beta"}).json() == {"tenant": "acme"}
    assert _get(app, SHARED, headers={name: "acme"}).json() == {"tenant": "default"}


def test_a_tenant_in_the_query_the_body_or_a_cookie_is_ignored(app):
    _, ka = _person("acme", "Ada")
    r = _get(app, ka, params={"tenant": "beta", "tenant_id": "beta", "org": "beta"})
    assert r.json() == {"tenant": "acme"}
    r = app.post("/_test/tenant", headers={"x-api-key": ka}, json={"tenant": "beta", "tenant_id": "beta"})
    assert r.json()["tenant"] == "acme"
    app.cookies.set("tenant", "beta")
    try:
        assert _get(app, ka).json() == {"tenant": "acme"}
    finally:
        app.cookies.clear()


def test_the_key_of_one_tenant_cannot_read_change_or_delete_another_tenants_data(world, app):
    ua, ka = _person("acme", "Ada")
    ub, kb = _person("beta", "Bob")
    items = [{"text": "private note of tenant acme", "tags": ["t_login"], "importance": 0.5, "review_after_days": 90}]
    from core import memory_admin
    bundle = {"format": "ragleap-memory-export-1", "count": 1, "items": items, "sha256": memory_admin._digest(items)}
    assert app.post("/memory/import", headers={"x-api-key": ka}, json={"bundle": bundle}).json() == {"imported": 1, "skipped": 0}
    a_id = _get(app, ka, "/memory", params={"source": "import"}).json()["items"][0]["id"]
    assert _get(app, kb, "/memory", params={"source": "import"}).json()["total"] == 0
    assert _get(app, kb, f"/memory/{a_id}").status_code == 404
    assert app.patch(f"/memory/{a_id}", headers={"x-api-key": kb}, json={"changes": {"disabled": False}}).status_code == 404
    assert app.delete(f"/memory/{a_id}", headers={"x-api-key": kb}).status_code == 404
    assert _get(app, kb, "/memory/export").json()["count"] == 0
    assert _get(app, ka, f"/memory/{a_id}").status_code == 200                # still there, still hers
    _super(world, "INSERT INTO documents (filename, tenant_id) VALUES ('acme.pdf', 'acme'), ('beta.pdf', 'beta')")
    assert [d["filename"] for d in _get(app, ka, "/documents").json()["documents"]] == ["acme.pdf"]
    assert [d["filename"] for d in _get(app, kb, "/documents").json()["documents"]] == ["beta.pdf"]
    assert [d["filename"] for d in _get(app, SHARED, "/documents").json()["documents"]] == []     # the shared key is the default tenant


def _wait_audit(world, sql, params, want, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        n = _super(world, sql, params)[0][0]
        if n == want:
            return n
        time.sleep(0.1)
    return n


def test_a_refusal_and_an_allowed_write_are_audited_in_the_tenant_of_the_person(world, app):
    _, viewer = _person("acme", "Vic", role="viewer")
    _, owner_b = _person("beta", "Bob")
    assert app.post("/memory/import", headers={"x-api-key": viewer}, json={"bundle": {}}).status_code == 403
    assert app.post("/memory/import", headers={"x-api-key": owner_b}, json={"bundle": {"format": "x"}}).status_code == 400
    assert _wait_audit(world, "SELECT count(*) FROM audit_events WHERE tenant_id = 'acme' AND status = 403 AND actor_name = 'Vic'", None, 1) == 1
    assert _wait_audit(world, "SELECT count(*) FROM audit_events WHERE tenant_id = 'beta' AND status = 400 AND actor_name = 'Bob'", None, 1) == 1
    assert _super(world, "SELECT count(*) FROM audit_events WHERE tenant_id = 'default'") == [(0,)]          # nothing fell back to the default tenant


def test_the_middleware_refuses_an_actor_whose_tenant_cannot_be_used(app, monkeypatch):
    """Defence in depth: whatever supplies the actor, a tenant that is not valid is refused and never falls back to the default."""
    for bad in ("Bad Tenant", "", "all", None, 5):
        monkeypatch.setattr(users, "resolve", lambda key, b=bad: {"kind": "user", "user_id": "x", "name": "N", "role": "owner", "tenant": b})
        assert _get(app, "rlk_anything").status_code == 401, bad
    monkeypatch.setattr(users, "resolve", lambda key: {"kind": "user", "user_id": "x", "name": "N", "role": "owner", "tenant": "gamma"})
    assert _get(app, "rlk_anything").json() == {"tenant": "gamma"}


# Equivalent mutation, not a test: removing the valid_id check in users._lookup_with_tenant changes nothing observable, because
# tenant.use_tenant() raises for an invalid id, resolve() catches it and answers None. The check is kept so that the refusal is explicit.

# ---- single sign-on and the flag off ----

def test_single_sign_on_is_off_in_multi_tenant_mode_and_a_tenant_is_never_read_from_a_login(monkeypatch):
    monkeypatch.setattr(sso, "_config", lambda: object())
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    assert sso.enabled() is True
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    assert sso.enabled() is False
    opened = []
    monkeypatch.setattr(sso, "_connect", lambda: opened.append(1) or (_ for _ in ()).throw(RuntimeError("no database")))
    assert sso.resolve_session("rls_" + "z" * 40) is None
    assert opened == []                                                          # refused before any database is opened
    assert users.resolve("rls_" + "z" * 40) is None
    text = (ROOT / "core" / "sso.py").read_text()
    oidc = (ROOT / "core" / "oidc.py").read_text()
    assert "tenant" not in oidc.lower()                                          # nothing in the token handling knows about tenants
    allowed = ("from core import tenant", "tenant.enabled()", "multi-tenant", "MULTI_TENANT", "be guessed from a login", "per tenant")
    mentions = [l for l in text.splitlines() if "tenant" in l.lower()]
    assert mentions and all(any(a in l for a in allowed) for l in mentions), mentions      # only the switch-off guards; no claim is read for a tenant


def test_with_the_flag_off_login_is_exactly_as_before(monkeypatch):
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    monkeypatch.setattr(users, "_lookup_with_tenant", lambda h: (_ for _ in ()).throw(AssertionError("must not be used")))
    seen = {}

    class Cur:
        def execute(self, sql, params=None): seen["sql"] = sql
        def fetchone(self): return None
        def close(self): pass

    class Conn:
        def cursor(self): return Cur()
        def close(self): pass
    monkeypatch.setattr(users, "_connect", lambda: Conn())
    assert users._lookup("h") is None
    assert "FROM user_keys k JOIN users u" in seen["sql"] and "ragleap_auth_key" not in seen["sql"]
