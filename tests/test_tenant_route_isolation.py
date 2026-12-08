"""Isolation sweep, generated from the route table (multi-tenant evidence, not a claim).

What it does, on a scratch database set up the way a multi-tenant deployment must be (db/schema.sql, db/tenant_rls.sql, the application
connecting as the restricted role `ragleap_app`, MULTI_TENANT_STRICT on, the row-level security guard on):
  1. tenant A gets one row in EVERY tenant table, every text column holding a canary (`CANARY-iso-a|table|column`); tenant B gets its own;
  2. a normal owner of tenant B calls EVERY route in the route table (GET, POST, PUT, PATCH, DELETE), with each path parameter filled with
     A's real ids where a table has one, and `{}` as a body; no network is possible (Python sockets refuse to connect);
  3. no response may contain one of A's canaries or ids, and A's rows must be exactly as before (count and md5 of every table);
  4. controls, so the sweep cannot pass by doing nothing: B's own sweep must see B's canaries in many responses; and the same sweep
     with the application connected as a SUPERUSER (row-level security out of play) must find leaks.
Skipped when the test role cannot create databases and roles. It does not prove the code correct: it proves these routes, with this data,
leak nothing through this configuration."""
import json
import os
import pathlib
import re
import signal
import socket
import sys
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2 import extensions  # noqa: E402
from fastapi.routing import APIRoute  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from core import api as api_module  # noqa: E402
from core import tenant, tenant_data, users  # noqa: E402

REAL_TENANT_STATUS = True
ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core_test")
APP_PW = "app_" + uuid.uuid4().hex
DBNAME = "iso_" + uuid.uuid4().hex[:10]
SHARED = "shared-key-" + uuid.uuid4().hex
A, B = "iso-a", "iso-b"

# Routes that are not called, with the reason. Everything else in the route table is called.
EXEMPT = {
    ("POST", "/webhook/telegram"): "provider webhook: signed by the provider, carries no key; its tenant comes from the linked chat (tests/test_channel_tenant.py)",
    ("POST", "/webhook/whatsapp"): "provider webhook, signed by the provider (tests/test_channel_tenant_more.py)",
    ("GET", "/webhook/whatsapp"): "provider verification handshake, no data",
    ("POST", "/webhook/discord"): "provider webhook, signed by the provider (tests/test_channel_tenant_more.py)",
}
# What to put in a path parameter: (table, column) of the seeded row; anything else gets a random id.
HINTS = {
    "user_id": ("users", "id"), "memory_id": ("employee_memory", "id"), "tenant_id": None, "role": ("employee_roles", "role"),
    "data_source_id": ("data_sources", "id"), "workflow_id": ("n8n_workflows", "id"), "trigger_id": ("proactive_triggers", "id"),
    "run_id": ("agent_runs", "id"), "channel": ("channel_role_config", "channel"), "task_id": ("tasks", "id"),
    "action_id": ("autonomy_pending", "action_id"), "template_id": None, "name": ("data_sources", "name"), "key_id": ("user_keys", "id"),
    "link_id": ("user_channels", "id"), "identity_id": ("user_identities", "id"), "document_id": ("documents", "id"),
}
# Per-table values the generic seeder cannot guess (a CHECK it would break); None means "leave the column out".
OVERRIDES = {"proactive_triggers": {"cron": None, "schedule_minutes": 60}}
SHARED_NAMES = {"role", "channel"}
# Tables the generic seeder may fail on (a CHECK it cannot guess); a table not listed here that fails makes the test fail loudly.
MAY_BE_UNSEEDED = set()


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
    finally:
        conn.close()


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


# ---- the generic seeder: one row in every tenant table ----

def _literal(typ, canary, n):
    t = typ.lower()
    if t.startswith(("character varying", "varchar")):
        m = re.search(r"\((\d+)\)", t)
        return canary[: int(m.group(1))] if m else canary
    if t == "text" or t.startswith("character"):
        return canary
    if t in ("uuid",):
        return str(uuid.uuid4())
    if t in ("integer", "bigint", "smallint"):
        return 100 + n
    if t == "boolean":
        return False
    if t.startswith("timestamp") or t == "date":
        return "2026-01-02T03:04:05+00"
    if t in ("jsonb", "json"):
        return json.dumps({"canary": canary})
    if t in ("double precision", "real") or t.startswith("numeric"):
        return 1.5
    if t == "bytea":
        return psycopg2.Binary(canary.encode())
    if t.startswith(("vector(", "halfvec(")):
        return "[" + ",".join(["0"] * int(re.search(r"\((\d+)\)", t).group(1))) + "]"
    if t.endswith("[]"):
        return [canary]
    if t == "interval":
        return "1 hour"
    return None


def seed(world, tenant_id):
    conn = psycopg2.connect(world["admin"])
    failures, rows = {}, {}
    try:
        cur = conn.cursor()
        tables, retained = tenant_data._tables(cur)
        order = list(reversed(tables)) + retained
        cur.execute("SELECT cl.relname, a.attname, pr.relname, pa.attname FROM pg_constraint k "
                    "JOIN pg_class cl ON cl.oid = k.conrelid JOIN pg_class pr ON pr.oid = k.confrelid "
                    "JOIN pg_attribute a ON a.attrelid = k.conrelid AND a.attnum = k.conkey[1] "
                    "JOIN pg_attribute pa ON pa.attrelid = k.confrelid AND pa.attnum = k.confkey[1] "
                    "WHERE k.contype = 'f' AND cardinality(k.conkey) = 1")
        fks = {(t, c): (p, pc) for t, c, p, pc in cur.fetchall()}
        cur.execute("SELECT cl.relname, pg_get_constraintdef(k.oid) FROM pg_constraint k JOIN pg_class cl ON cl.oid = k.conrelid "
                    "WHERE k.contype = 'c' AND cl.relnamespace = 'public'::regnamespace")
        checks = {}
        for t, d in cur.fetchall():
            checks.setdefault(t, []).append(d)
        cur.execute("SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, a.atthasdef, a.attidentity, a.attgenerated, "
                    "COALESCE(pg_get_expr(d.adbin, d.adrelid), '') FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid "
                    "LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum "
                    "WHERE a.attnum > 0 AND NOT a.attisdropped AND c.relkind = 'r' AND c.relnamespace = 'public'::regnamespace ORDER BY c.relname, a.attnum")
        cols = {}
        for t, name, typ, notnull, hasdef, ident, gen, default in cur.fetchall():
            cols.setdefault(t, []).append((name, typ, notnull, hasdef, ident, gen, default))
        n = 0
        for table in order:
            n += 1
            names, vals = [], []
            for name, typ, notnull, hasdef, ident, gen, default in cols[table]:
                if ident or gen:
                    continue
                if name == "tenant_id":
                    names.append(name), vals.append(tenant_id)
                    continue
                if name in OVERRIDES.get(table, {}):
                    if OVERRIDES[table][name] is not None:
                        names.append(name), vals.append(OVERRIDES[table][name])
                    continue
                if (table, name) in fks:
                    parent, pcol = fks[(table, name)]
                    if parent == table:
                        continue                                   # a self reference (tasks.parent_task_id): left empty
                    if parent in rows:
                        names.append(name), vals.append(rows[parent][pcol])
                        continue
                # Columns that name the same thing in several tables (a role, a channel) share one canary, so that a path parameter
                # filled from one table finds the rows of the others.
                canary = "CANARY-%s|*|%s" % (tenant_id, name) if name in SHARED_NAMES else "CANARY-%s|%s|%s" % (tenant_id, table, name)
                lits = [m for d in checks.get(table, []) if re.search(r"\b%s\b" % re.escape(name), d) for m in re.findall(r"'([^']*)'", d)]
                is_text = typ.lower().startswith(("text", "character"))
                if lits and is_text:
                    names.append(name), vals.append(lits[0])
                    continue
                if hasdef and not is_text and typ.lower() not in ("jsonb", "json"):
                    continue
                if hasdef and "nextval" in default:
                    continue
                v = _literal(typ, canary, n)
                if v is None:
                    if notnull and not hasdef:
                        failures[table] = "no value for %s %s" % (name, typ)
                    continue
                names.append(name), vals.append(v)
            cur.execute("SAVEPOINT s")
            try:
                cur.execute('INSERT INTO "%s" (%s) VALUES (%s) RETURNING row_to_json("%s")' % (
                    table, ",".join('"%s"' % c for c in names), ",".join(["%s"] * len(vals)), table), vals)
                rows[table] = cur.fetchone()[0]
                cur.execute("RELEASE SAVEPOINT s")
            except psycopg2.Error as e:
                cur.execute("ROLLBACK TO SAVEPOINT s")
                failures[table] = e.pgerror.splitlines()[0] if e.pgerror else type(e).__name__
        conn.commit()
    finally:
        conn.close()
    return rows, failures


def reseed(world):
    """Put both tenants back to their seeded state (a sweep with row-level security out of play really deletes and changes rows)."""
    conn = psycopg2.connect(world["admin"])
    try:
        cur = conn.cursor()
        tables, retained = tenant_data._tables(cur)
        for t in retained:
            cur.execute('ALTER TABLE "%s" DISABLE TRIGGER USER' % t)
        for who in (A, B):
            for t in tables + retained:
                cur.execute('DELETE FROM "%s" WHERE tenant_id = %%s' % t, (who,))
        for t in retained:
            cur.execute('ALTER TABLE "%s" ENABLE TRIGGER USER' % t)
        conn.commit()
    finally:
        conn.close()
    world["rows_a"], world["fail_a"] = seed(world, A)
    world["rows_b"], world["fail_b"] = seed(world, B)
    world.pop("sweepers", None)


def snapshot(world, tenant_id):
    conn = psycopg2.connect(world["admin"])
    out = {}
    try:
        cur = conn.cursor()
        tables, retained = tenant_data._tables(cur)
        for t in sorted(tables + retained):
            cur.execute('SELECT count(*), md5(COALESCE(string_agg(x::text, \'|\' ORDER BY x::text), \'\')) FROM "%s" x WHERE tenant_id = %%s' % t, (tenant_id,))
            out[t] = cur.fetchone()
    finally:
        conn.close()
    return out


# ---- the world ----

@pytest.fixture(scope="module")
def world():
    try:
        ok = _super({"admin": _base(dbname="postgres")}, "SELECT rolsuper OR (rolcreatedb AND rolcreaterole) FROM pg_roles WHERE rolname = current_user")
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
        w = {"app_url": "postgresql://ragleap_app:%s@%s:%s/%s" % (APP_PW, d.get("host", "localhost"), d.get("port", "5432"), DBNAME),
             "admin": _base(dbname=DBNAME),
             "super_url": "postgresql://%s:%s@%s:%s/%s" % (d.get("user"), d.get("password", ""), d.get("host", "localhost"), d.get("port", "5432"), DBNAME)}
        _super(w, "SELECT ragleap_tenant_create(%s, 'Iso A'), ragleap_tenant_create(%s, 'Iso B')", (A, B))
        w["rows_a"], w["fail_a"] = seed(w, A)
        w["rows_b"], w["fail_b"] = seed(w, B)
        yield w
    finally:
        _admin("DROP DATABASE IF EXISTS %s WITH (FORCE)" % DBNAME)
        for r in ("ragleap_app", "ragleap_backup", "ragleap_auth"):
            _admin("DROP ROLE IF EXISTS %s" % r)


def _connect_app_as(monkeypatch, url):
    monkeypatch.setenv("DATABASE_URL", url)
    for name, mod in list(sys.modules.items()):
        if name.startswith(("core", "channels")) and mod is not None:
            for attr in ("DATABASE_URL", "_DATABASE_URL"):
                if isinstance(getattr(mod, attr, None), str):
                    monkeypatch.setattr(mod, attr, url)


@pytest.fixture()
def configured(world, monkeypatch):
    """The application as a multi-tenant deployment runs it; returns a function that connects it as a given database role."""
    from tests.conftest import _FEATURE_FLAGS
    reseed(world)
    for flag in _FEATURE_FLAGS:
        if flag.endswith("_ENABLED"):
            monkeypatch.setenv(flag, "true")
    monkeypatch.setenv("MULTI_TENANT_STRICT", "true")
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "on")
    monkeypatch.setenv("OFFICE_FILES_DIR", "/tmp/iso-office-files")
    monkeypatch.setenv("ADDON_ENCRYPTION_KEY", "x" * 43 + "=")
    monkeypatch.setattr(api_module, "RAGLEAP_API_KEY", SHARED)
    monkeypatch.setattr(api_module, "SHARED_KEY_DISABLED", False, raising=False)

    def refused(*a, **k):
        raise OSError("no network in the isolation sweep")
    monkeypatch.setattr(socket.socket, "connect", refused)
    monkeypatch.setattr(socket.socket, "connect_ex", lambda *a, **k: 111)
    from core import settings, tenant_guard
    state = {}

    def connect(url):
        _connect_app_as(monkeypatch, url)
        monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
        users._clear_cache()
        settings.invalidate()
        tenant.forget_status()
        tenant_guard.reset()
        return TestClient(api_module.app, raise_server_exceptions=False)
    yield connect
    users._clear_cache()
    settings.invalidate()
    tenant_guard.reset()


def _owner_key(world, who):
    """A new key for a normal owner of tenant `who` (the person is made once)."""
    uids = world.setdefault("sweepers", {})
    if who not in uids:
        uids[who] = _super(world, "INSERT INTO users (name, role, status, tenant_id) VALUES (%s, 'owner', 'active', %s) RETURNING id",
                           ("sweeper-" + who, who))[0][0]
    with tenant.use_tenant(who):
        return users.create_key(uids[who])["key"]


# ---- the sweep ----

def _fill(path, values):
    def one(m):
        return str(values.get(m.group(1), uuid.uuid4()))
    return re.sub(r"{(\w+)(?::\w+)?}", one, path)


def _values_for(rows, who):
    values = {}
    for p, hint in HINTS.items():
        if hint is None:
            values[p] = who if p == "tenant_id" else "x"
        elif hint[0] in rows and hint[1] in rows[hint[0]]:
            values[p] = rows[hint[0]][hint[1]]
    return values


def _routes():
    out = []
    for r in api_module.app.routes:
        if isinstance(r, APIRoute):
            for m in sorted(r.methods - {"HEAD", "OPTIONS"}):
                out.append((m, r.path))
    return out


class _Timeout(Exception):
    pass


def _call(client, method, url, key):
    def alarm(*_):
        raise _Timeout()
    old = signal.signal(signal.SIGALRM, alarm)
    signal.alarm(25)
    try:
        kw = {"headers": {"x-api-key": key}}
        if method in ("POST", "PUT", "PATCH"):
            kw["json"] = {}
        return client.request(method, url, **kw)
    except _Timeout:
        return None
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, old)


def sweep(client, key, values, markers):
    """Call every route; return (rows of (method, path, status, hits), the markers found)."""
    results = []
    for method, path in _routes():
        if (method, path) in EXEMPT:
            continue
        r = _call(client, method, _fill(path, values), key)
        if r is None:
            results.append((method, path, "timeout", []))
            continue
        text = r.text
        hits = sorted({m for m in markers if m in text})
        results.append((method, path, r.status_code, hits))
    return results


def _markers(rows, who, values=()):
    """What must never be seen: every canary string and every id of the tenant's seeded rows. A value the caller itself put in the URL
    (the path parameters) is left out: an error message or an audit line that repeats it is the caller's own input coming back."""
    own = {str(v) for v in values}
    marks = set()
    for table, row in rows.items():
        for col, v in row.items():
            if isinstance(v, str) and ("CANARY-%s|" % who in v or (col in ("id", "action_id") and len(v) >= 8)):
                marks.add(v)
    return {m for m in marks if not any(m == o or (len(o) >= 12 and (o in m or m in o)) for o in own)}


# ---- the tests ----

def test_the_seed_put_a_row_in_every_tenant_table(world):
    assert world["fail_a"] == {} or set(world["fail_a"]) <= MAY_BE_UNSEEDED, world["fail_a"]
    assert world["fail_b"] == {} or set(world["fail_b"]) <= MAY_BE_UNSEEDED, world["fail_b"]
    from scripts.tenant_inventory import TABLES
    wanted = {n for n, v in TABLES.items() if v["scope"] != "global"}
    assert set(world["rows_a"]) | MAY_BE_UNSEEDED >= wanted - {"sso_logins"} | set(), sorted(wanted - set(world["rows_a"]))


def test_every_route_is_swept_or_exempt_and_every_exemption_is_real():
    called = set(_routes()) - set(EXEMPT)
    assert len(called) > 100
    assert set(EXEMPT) <= set(_routes()), "an exemption names a route that no longer exists"
    unknown = {p for _, path in _routes() for p in re.findall(r"{(\w+)(?::\w+)?}", path)} - set(HINTS)
    assert not unknown, "a path parameter without a hint (say which seeded row it should take): %s" % sorted(unknown)


def test_tenant_b_reaches_nothing_of_tenant_a_through_any_route(world, configured):
    client = configured(world["app_url"])
    key_b = _owner_key(world, B)
    before = snapshot(world, A)
    values = _values_for(world["rows_a"], A)                     # B asks for A's objects by A's real ids
    markers = _markers(world["rows_a"], A, values.values())
    results = sweep(client, key_b, values, markers)
    leaks = [(m, p, s, h) for m, p, s, h in results if h]
    assert not leaks, "tenant B saw tenant A's data:\\n" + "\\n".join("%s %s -> %s: %s" % (m, p, s, h[:3]) for m, p, s, h in leaks)
    assert snapshot(world, A) == before, "a route changed tenant A's rows"
    timeouts = [(m, p) for m, p, s, h in results if s == "timeout"]
    assert not timeouts, timeouts
    statuses = {}
    for _, _, s, _ in results:
        statuses[s] = statuses.get(s, 0) + 1
    assert len(results) > 100 and statuses.get(200, 0) > 20, statuses              # the routes really ran (not all 401 or 404)
    print("ISOLATION 5xx: %s" % [(m, p) for m, p, st, h in results if isinstance(st, int) and st >= 500])
    print("ISOLATION SWEEP: %d route calls, statuses %s, markers %d" % (len(results), dict(sorted(statuses.items(), key=str)), len(markers)))


def test_the_sweep_sees_data_when_it_is_allowed_to(world, configured):
    """Control 1: tenant B asking with its OWN ids must find its own canaries, in many responses. Otherwise the sweep above proves nothing."""
    client = configured(world["app_url"])
    key_b = _owner_key(world, B)
    results = sweep(client, key_b, _values_for(world["rows_b"], B), _markers(world["rows_b"], B))
    seen = [(m, p) for m, p, s, h in results if h]
    print("ISOLATION CONTROL 1: tenant B saw its own data in %d responses" % len(seen))
    assert len(seen) >= 15, seen


def test_the_sweep_finds_leaks_when_row_level_security_is_out_of_play(world, configured):
    """Control 2: the same attack with the application connected as a superuser, where row-level security does not apply. If this found
    nothing, the sweep could not detect a leak. (It also shows how much rests on row-level security: the guard in core/tenant_guard.py
    refuses other tenants in that case.)"""
    client = configured(world["super_url"])
    monkey_off = os.environ.get("MULTI_TENANT_REQUIRE_RLS")
    os.environ["MULTI_TENANT_REQUIRE_RLS"] = "off"
    try:
        key_b = _owner_key(world, B)
        results = sweep(client, key_b, _values_for(world["rows_a"], A), _markers(world["rows_a"], A))
    finally:
        if monkey_off is None:
            os.environ.pop("MULTI_TENANT_REQUIRE_RLS", None)
        else:
            os.environ["MULTI_TENANT_REQUIRE_RLS"] = monkey_off
    leaks = [(m, p) for m, p, s, h in results if h]
    print("ISOLATION CONTROL 2: without row-level security tenant B saw tenant A's data in %d responses" % len(leaks))
    assert len(leaks) >= 5, leaks


@pytest.mark.parametrize("table", ["users", "employee_memory", "data_sources"])       # chunks: only reachable through retrieval, which needs the network
def test_the_sweep_notices_one_table_that_loses_its_row_level_security(world, configured, monkeypatch, table):
    """Control 3: switch row-level security off on ONE table (and the guard off, which would otherwise refuse tenant B at once): the sweep
    must find that table's data through some route. Then it is switched on again. (Tables chosen because a route lists them.)"""
    client = configured(world["app_url"])
    monkeypatch.setenv("MULTI_TENANT_REQUIRE_RLS", "off")
    key_b = _owner_key(world, B)
    values = _values_for(world["rows_a"], A)
    _super(world, "ALTER TABLE %s NO FORCE ROW LEVEL SECURITY; ALTER TABLE %s DISABLE ROW LEVEL SECURITY" % (table, table))
    try:
        results = sweep(client, key_b, values, _markers(world["rows_a"], A, values.values()))
    finally:
        _super(world, "ALTER TABLE %s ENABLE ROW LEVEL SECURITY; ALTER TABLE %s FORCE ROW LEVEL SECURITY" % (table, table))
    found = {x for m, p, s, h in results for x in h}
    assert any(("|%s|" % table) in x for x in found) or any(
        table == "users" and x == world["rows_a"]["users"]["id"] for x in found) or any(
        table == "employee_memory" and x == world["rows_a"]["employee_memory"]["id"] for x in found), (table, sorted(found)[:5])


def test_the_guard_refuses_tenant_b_when_the_application_is_a_superuser(world, configured):
    client = configured(world["super_url"])
    key_b = _owner_key(world, B)
    r = client.get("/audit", headers={"x-api-key": key_b})
    assert r.status_code == 503
