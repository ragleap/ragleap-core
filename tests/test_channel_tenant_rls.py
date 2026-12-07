"""The chat-sender function with row-level security applied (scratch database, the restricted application role).
ragleap_app has no tenant when a message arrives, so it may not read user_channels directly; it may only execute ragleap_channel_sender(),
which is owned by ragleap_auth. Skipped when the test role cannot create databases and roles."""
import os
import pathlib
import uuid

import pytest

psycopg2 = pytest.importorskip("psycopg2")
from psycopg2 import extensions  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE_URL = os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core_test")
APP_PW = "app_" + uuid.uuid4().hex
DBNAME = "chtn_" + uuid.uuid4().hex[:10]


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
        _admin(schema, DBNAME)                                                      # twice, as always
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


def _link(world, tenant_id, chat, status="active"):
    uid = _super(world, "INSERT INTO users (name, role, status, tenant_id) VALUES (%s, 'owner', %s, %s) RETURNING id",
                 ("u-" + uuid.uuid4().hex[:8], status, tenant_id))[0][0]
    _super(world, "INSERT INTO user_channels (user_id, channel, sender, tenant_id) VALUES (%s, 'telegram', %s, %s)", (uid, str(chat), tenant_id))


def test_the_function_is_owned_by_the_auth_role_and_only_the_app_role_may_execute_it(world):
    row = _super(world, "SELECT r.rolname, p.prosecdef, r.rolbypassrls, r.rolsuper FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner "
                        "WHERE p.proname = 'ragleap_channel_sender'")
    assert row == [("ragleap_auth", True, True, False)]
    assert _super(world, "SELECT has_function_privilege('ragleap_app', 'ragleap_channel_sender(text, text)', 'EXECUTE'), "
                         "has_function_privilege('ragleap_backup', 'ragleap_channel_sender(text, text)', 'EXECUTE')") == [(True, False)]
    cols = _super(world, "SELECT pg_get_function_result('ragleap_channel_sender(text, text)'::regprocedure)")[0][0]
    assert "key_hash" not in cols and "user_tenant" in cols


def test_the_app_role_finds_the_tenant_without_having_one_but_cannot_read_the_table(world):
    _link(world, "acme", 7001)
    _link(world, "beta", 7002)
    _link(world, "gone", 7003, status="disabled")
    conn = psycopg2.connect(world["app_url"])
    try:
        cur = conn.cursor()                                                    # no tenant is set on this connection
        for chat, expected in (("7001", [("acme",)]), ("7002", [("beta",)]), ("7003", []), ("9", [])):
            cur.execute("SELECT user_tenant FROM ragleap_channel_sender('telegram', %s)", (chat,))
            assert cur.fetchall() == expected
        with pytest.raises(psycopg2.Error) as e:
            cur.execute("SELECT count(*) FROM user_channels")
        assert "No tenant is set" in str(e.value)
    finally:
        conn.close()


def test_turning_row_level_security_off_gives_the_function_back(world):
    _super(world, (ROOT / "db" / "tenant_rls_off.sql").read_text(encoding="utf-8"))
    assert _super(world, "SELECT r.rolname <> 'ragleap_auth' FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner "
                         "WHERE p.proname = 'ragleap_channel_sender'") == [(True,)]
    assert _super(world, "SELECT has_function_privilege('ragleap_app', 'ragleap_channel_sender(text, text)', 'EXECUTE')") == [(False,)]
    _super(world, (ROOT / "db" / "tenant_rls.sql").read_text(encoding="utf-8"))          # and on again, as the file says it is safe to
    assert _super(world, "SELECT r.rolname FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner WHERE p.proname = 'ragleap_channel_sender'") == [("ragleap_auth",)]
