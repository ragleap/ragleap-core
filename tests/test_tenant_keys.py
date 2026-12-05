"""Unique keys that belong to one tenant (multi-tenant stage 3, step 4a). Needs the test database.

Step 4a adds the per-tenant keys NEXT TO the old global ones and moves the code onto them. The old keys are dropped in a later step;
`test_with_the_old_keys_gone_two_tenants_can_use_the_same_names` runs that later state in a scratch database, through the real modules, as the
restricted application role with row-level security on, so the code is proven to work in it before the old keys are dropped.
"""
import os
import pathlib
import re
import sys
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2 import extensions  # noqa: E402

from core import tenant  # noqa: E402
from core.employees._db import get_connection  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import tenant_inventory as inv  # noqa: E402

BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core_test")
APP_PW = "app_" + uuid.uuid4().hex
DBNAME = "keys_" + uuid.uuid4().hex[:10]

# The state of a later step: the old global keys are gone.
DROP_OLD_KEYS = """
ALTER TABLE data_sources DROP CONSTRAINT data_sources_name_key;
ALTER TABLE employee_roles DROP CONSTRAINT employee_roles_role_key;
DROP INDEX employee_memory_hash_source_uidx;
ALTER TABLE autonomy_pending DROP CONSTRAINT autonomy_pending_pkey;
ALTER TABLE role_reply_log DROP CONSTRAINT role_reply_log_pkey;
ALTER TABLE channel_role_config DROP CONSTRAINT channel_role_config_pkey;
ALTER TABLE app_settings DROP CONSTRAINT app_settings_pkey;
ALTER TABLE folder_ingest_approvals DROP CONSTRAINT folder_ingest_approvals_pkey;
DROP INDEX users_name_lower_idx;
"""


def _q(sql, params=None):
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        out = cur.fetchall() if cur.description else None
        conn.rollback()
        return out
    finally:
        conn.close()


# ---- the keys in the schema and the database ----

def test_the_tables_with_a_key_to_widen_are_exactly_the_widened_ones():
    assert {n for n, i in inv.TABLES.items() if i["widen"]} == set(inv.WIDENED)
    assert len(inv.WIDENED) == 9


def test_every_widened_key_exists_is_unique_and_starts_with_the_tenant():
    for table, name in inv.WIDENED.items():
        rows = _q("SELECT indexdef FROM pg_indexes WHERE schemaname = 'public' AND tablename = %s AND indexname = %s", (table, name))
        assert rows, "%s: index %s is missing" % (table, name)
        definition = rows[0][0]
        assert definition.startswith("CREATE UNIQUE INDEX") and "(tenant_id, " in definition, definition


def test_the_keys_that_stay_global_are_listed_with_a_reason_and_really_exist():
    schema = (ROOT / "db" / "schema.sql").read_text()
    for table, (key, reason) in inv.STAYS_GLOBAL.items():
        assert table in inv.TABLES and key in schema and len(reason) > 20, table
    assert set(inv.STAYS_GLOBAL) & set(inv.WIDENED) == set()


# ---- the code uses the keys that exist ----

CHANGED = {
    "core/settings.py": "ON CONFLICT (tenant_id, key) DO UPDATE",
    "core/employees/roles.py": "ON CONFLICT (tenant_id, role) DO NOTHING",
    "core/employees/channel_roles.py": "ON CONFLICT (tenant_id, channel) DO UPDATE",
    "core/employees/feedback.py": "ON CONFLICT (tenant_id, channel, chat_id)",
    "core/folder_ingest.py": "ON CONFLICT (tenant_id, grant_name) DO UPDATE",
    "core/employees/memory.py": "ON CONFLICT (tenant_id, content_hash, source) DO NOTHING",
    "core/memory_admin.py": "ON CONFLICT (tenant_id, content_hash, source) DO NOTHING",
    "core/autonomy.py": "ON CONFLICT (tenant_id, action_id) DO NOTHING",
}


@pytest.mark.parametrize("path", sorted(CHANGED))
def test_each_changed_statement_names_the_per_tenant_key(path):
    text = (ROOT / path).read_text()
    assert CHANGED[path] in text
    old = {"core/settings.py": "ON CONFLICT (key)", "core/employees/roles.py": "ON CONFLICT (role)", "core/employees/channel_roles.py": "ON CONFLICT (channel)",
           "core/employees/feedback.py": "ON CONFLICT (channel, chat_id)", "core/folder_ingest.py": "ON CONFLICT (grant_name)",
           "core/employees/memory.py": "ON CONFLICT (content_hash, source)", "core/memory_admin.py": "ON CONFLICT (content_hash, source)",
           "core/autonomy.py": "ON CONFLICT (action_id)"}[path]
    assert old not in text


def test_every_on_conflict_target_in_the_code_has_a_unique_index_with_exactly_those_columns():
    """The failure this prevents: 'no unique or exclusion constraint matching the ON CONFLICT specification' at run time."""
    rows = _q("SELECT i.indrelid::regclass::text, array(SELECT a.attname FROM unnest(i.indkey) k JOIN pg_attribute a ON a.attrelid = i.indrelid "
              "AND a.attnum = k ORDER BY array_position(i.indkey::int[], k::int)) FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid "
              "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE i.indisunique AND n.nspname = 'public' AND i.indexprs IS NULL AND i.indpred IS NULL")
    have = {frozenset(cols) for _t, cols in rows}
    found = 0
    for folder in ("core", "channels"):
        for p in (ROOT / folder).rglob("*.py"):
            for m in re.finditer(r"ON CONFLICT\s*\(([^)]*)\)", p.read_text(encoding="utf-8", errors="ignore")):
                cols = frozenset(c.strip() for c in m.group(1).split(","))
                found += 1
                assert cols in have, "%s: ON CONFLICT (%s) has no unique index" % (p.relative_to(ROOT), m.group(1))
    assert found >= 9


# ---- the later state: the old keys are gone ----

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
def later():
    try:
        ok = _admin("SELECT rolsuper OR (rolcreatedb AND rolcreaterole) FROM pg_roles WHERE rolname = current_user")
    except Exception:
        pytest.skip("no database")
    if not ok[0][0]:
        pytest.skip("needs a role that can create databases and roles")
    _admin("CREATE DATABASE %s" % DBNAME)
    try:
        _admin((ROOT / "db" / "schema.sql").read_text(encoding="utf-8"), DBNAME)
        _admin(DROP_OLD_KEYS, DBNAME)
        _admin((ROOT / "db" / "tenant_rls.sql").read_text(encoding="utf-8"), DBNAME)
        _admin("ALTER ROLE ragleap_app LOGIN PASSWORD '%s'" % APP_PW)
        d = extensions.parse_dsn(BASE_URL)
        yield "postgresql://ragleap_app:%s@%s:%s/%s" % (APP_PW, d.get("host", "localhost"), d.get("port", "5432"), DBNAME)
    finally:
        _admin("DROP DATABASE IF EXISTS %s WITH (FORCE)" % DBNAME)
        _admin("DROP ROLE IF EXISTS ragleap_app")
        _admin("DROP ROLE IF EXISTS ragleap_backup")
        _admin("DROP ROLE IF EXISTS ragleap_auth")


@pytest.fixture()
def app(later, monkeypatch):
    from core import ingest, retrieval
    from core.employees import _db as employees_db
    from core.integrations import service
    monkeypatch.setenv("DATABASE_URL", later)
    for mod in (employees_db, ingest, retrieval, service):
        monkeypatch.setattr(mod, "DATABASE_URL", later, raising=False)
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("MULTI_TENANT_STRICT", "true")
    return later


def _as(who, fn):
    with tenant.use_tenant(who):
        return fn()


def _sql(who, sql, params=None, commit=False):
    from core import db
    def run():
        conn = db.connect(os.environ["DATABASE_URL"])
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            out = cur.fetchall() if cur.description else None
            if commit:
                conn.commit()
            else:
                conn.rollback()
            return out
        finally:
            conn.close()
    return _as(who, run)


def test_with_the_old_keys_gone_two_tenants_can_use_the_same_names(app):
    from core import folder_ingest, memory_admin, settings
    from core.employees import channel_roles, feedback, roles

    # settings (ON CONFLICT (tenant_id, key))
    _as("acme", lambda: settings.set_many({"GEMINI_CHAT_MODEL": "model-acme"}))
    _as("beta", lambda: settings.set_many({"GEMINI_CHAT_MODEL": "model-beta"}))
    _as("acme", lambda: settings.set_many({"GEMINI_CHAT_MODEL": "model-acme-2"}))          # the update path
    assert _sql("acme", "SELECT value FROM app_settings WHERE key = 'GEMINI_CHAT_MODEL'") == [("model-acme-2",)]
    assert _sql("beta", "SELECT value FROM app_settings WHERE key = 'GEMINI_CHAT_MODEL'") == [("model-beta",)]

    # default roles (ON CONFLICT (tenant_id, role)): every tenant gets its own set
    first = _as("acme", roles.seed_default_roles)
    assert first > 0 and _as("beta", roles.seed_default_roles) == first and _as("acme", roles.seed_default_roles) == 0
    assert _sql("beta", "SELECT count(*) FROM employee_roles") == [(first,)]

    # channel to role (ON CONFLICT (tenant_id, channel))
    _as("acme", lambda: channel_roles.set_channel_role("telegram", "researcher"))
    _as("beta", lambda: channel_roles.set_channel_role("telegram", "critic"))
    _as("acme", lambda: channel_roles.set_channel_role("telegram", "judge"))
    assert _as("acme", lambda: channel_roles.get_channel_role("telegram")) == "judge"
    assert _as("beta", lambda: channel_roles.get_channel_role("telegram")) == "critic"

    # last reply per chat (ON CONFLICT (tenant_id, channel, chat_id))
    _as("acme", lambda: feedback.record_last_reply("telegram", "4242", ["m-acme"]))
    _as("beta", lambda: feedback.record_last_reply("telegram", "4242", ["m-beta"]))
    assert _as("acme", lambda: feedback.get_last_reply("telegram", "4242")) == ["m-acme"]
    assert _as("beta", lambda: feedback.get_last_reply("telegram", "4242")) == ["m-beta"]

    # folder approvals (ON CONFLICT (tenant_id, grant_name))
    _as("acme", lambda: folder_ingest._approve("docs", 3))
    _as("beta", lambda: folder_ingest._approve("docs", 9))
    _as("beta", lambda: folder_ingest._approve("docs", 10))
    assert _sql("acme", "SELECT approved_files FROM folder_ingest_approvals WHERE grant_name = 'docs'") == [(3,)]
    assert _sql("beta", "SELECT approved_files FROM folder_ingest_approvals WHERE grant_name = 'docs'") == [(10,)]

    # memory text (ON CONFLICT (tenant_id, content_hash, source)): the case that was a known gap
    items = [{"text": "the very same text in two tenants", "tags": ["t_keys"], "importance": 0.5, "review_after_days": 90}]
    bundle = {"format": "ragleap-memory-export-1", "count": 1, "items": items, "sha256": memory_admin._digest(items)}
    assert _as("acme", lambda: memory_admin.import_entries(bundle))["imported"] == 1
    assert _as("beta", lambda: memory_admin.import_entries(bundle))["imported"] == 1
    assert _as("acme", lambda: memory_admin.import_entries(bundle)) == {"ok": True, "imported": 0, "skipped": 1}     # same tenant: still skipped
    assert _sql("acme", "SELECT count(*) FROM employee_memory WHERE source = 'import'") == [(1,)]
    assert _sql("beta", "SELECT count(*) FROM employee_memory WHERE source = 'import'") == [(1,)]


def test_with_the_old_keys_gone_names_that_are_not_on_conflict_targets_also_work_per_tenant(app):
    # approval codes: short random codes can meet across tenants
    ins = "INSERT INTO autonomy_pending (action_id, action_type, channel, target, content, action_hash, action_sig, policy_hash) VALUES ('ABCD1234', 'a', 'c', 't', 'x', 'h', 's', 'p')"
    _sql("acme", ins, commit=True)
    _sql("beta", ins, commit=True)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _sql("acme", ins, commit=True)                                                  # the same tenant still cannot repeat a code
    # data source names and person names
    for who in ("acme", "beta"):
        _sql(who, "INSERT INTO data_sources (name, source_type) VALUES ('Shop', 'csv')", commit=True)
        _sql(who, "INSERT INTO users (name, role) VALUES ('Alex', 'viewer')", commit=True)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _sql("acme", "INSERT INTO data_sources (name, source_type) VALUES ('Shop', 'csv')", commit=True)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _sql("beta", "INSERT INTO users (name, role) VALUES ('ALEX', 'viewer')", commit=True)             # lower(name) per tenant


def test_the_global_keys_still_clash_across_tenants_because_they_find_the_tenant(app):
    """A channel sender or a login hash that two tenants share would make routing ambiguous, so one identity belongs to one tenant."""
    row = "INSERT INTO user_keys (user_id, key_hash, key_prefix) SELECT id, 'samehash', 'rl_' FROM users WHERE name = 'Alex' LIMIT 1"
    _sql("acme", row, commit=True)
    with pytest.raises(psycopg2.errors.UniqueViolation):
        _sql("beta", row, commit=True)
