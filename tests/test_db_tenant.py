"""core/db.py: every application database connection works for one tenant (multi-tenant stage 2). Needs the test database."""
import pathlib
import threading

import pytest

from core import db, tenant

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _factories():
    from core import document_store, ingest, retrieval, settings
    from core.employees import _db as employees_db
    from core.integrations import service
    return {
        "employees": employees_db.get_connection,
        "ingest": ingest._get_connection,
        "settings": settings.get_connection,
        "integrations": service._get_connection,
        "document_store": document_store._connect,
        "retrieval": retrieval.VectorRetrievalService()._get_connection,
    }


NAMES = ["employees", "ingest", "settings", "integrations", "document_store", "retrieval"]


def _setting(conn):
    cur = conn.cursor()
    cur.execute("SELECT current_setting('app.tenant', true), ragleap_tenant()")
    row = cur.fetchone()
    cur.close()
    return row


@pytest.mark.parametrize("name", NAMES)
def test_with_the_flag_off_nothing_is_set(monkeypatch, name):
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    conn = _factories()[name]()
    try:
        raw, effective = _setting(conn)
        assert raw in (None, "") and effective == "default"
    finally:
        conn.close()
    with tenant.use_tenant("acme"):                       # even inside a tenant block, the flag decides
        conn = _factories()[name]()
        try:
            assert _setting(conn)[1] == "default"
        finally:
            conn.close()


@pytest.mark.parametrize("name", NAMES)
def test_with_the_flag_on_every_factory_works_for_the_current_tenant(monkeypatch, name):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    make = _factories()[name]
    for expected, ctx in (("default", None), ("acme", "acme"), ("beta", "beta")):
        if ctx:
            with tenant.use_tenant(ctx):
                conn = make()
        else:
            conn = make()
        try:
            assert _setting(conn) == (expected, expected)
        finally:
            conn.close()


def test_new_rows_are_stamped_with_the_tenant_of_the_connection(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    make = _factories()["employees"]
    for who in ("acme", "beta"):
        with tenant.use_tenant(who):
            conn = make()
        try:
            cur = conn.cursor()
            cur.execute("INSERT INTO llm_usage (role) VALUES ('t_db_tenant') RETURNING tenant_id")
            assert cur.fetchone()[0] == who
            conn.commit()
        finally:
            conn.close()
    conn = make()
    try:
        cur = conn.cursor()
        cur.execute("SELECT tenant_id FROM llm_usage WHERE role = 't_db_tenant' ORDER BY tenant_id")
        assert [r[0] for r in cur.fetchall()] == ["acme", "beta"]
        cur.execute("DELETE FROM llm_usage WHERE role = 't_db_tenant'")
        conn.commit()
    finally:
        conn.close()


def test_a_rollback_cannot_undo_the_tenant(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("acme"):
        conn = _factories()["employees"]()
    try:
        conn.rollback()
        assert _setting(conn)[1] == "acme"
        cur = conn.cursor()
        with pytest.raises(Exception):
            cur.execute("SELECT 1/0")
        conn.rollback()
        assert _setting(conn)[1] == "acme"
    finally:
        conn.close()


def test_one_connection_cannot_change_another_connections_tenant(monkeypatch):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("acme"):
        a = _factories()["employees"]()
    with tenant.use_tenant("beta"):
        b = _factories()["employees"]()
    try:
        assert _setting(a)[1] == "acme" and _setting(b)[1] == "beta" and _setting(a)[1] == "acme"
    finally:
        a.close()
        b.close()


def test_a_new_thread_works_for_the_default_tenant(monkeypatch):
    """The known gap: threads do not inherit the tenant, so each place that starts one must carry it (a later step)."""
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    seen = []

    def work():
        conn = _factories()["employees"]()
        try:
            seen.append(_setting(conn)[1])
        finally:
            conn.close()
    with tenant.use_tenant("acme"):
        th = threading.Thread(target=work)
        th.start()
        th.join()
    assert seen == ["default"]


class _FakeCursor:
    def __init__(self, conn): self.conn = conn
    def execute(self, sql, params=None):
        self.conn.executed.append((sql, params))
        if self.conn.fail:
            raise RuntimeError("password=hunter2")
    def close(self): pass


class _FakeConn:
    def __init__(self, fail=False): self.executed, self.fail, self.closed, self.commits = [], fail, False, 0
    def cursor(self): return _FakeCursor(self)
    def commit(self): self.commits += 1
    def close(self): self.closed = True


def test_it_adds_no_query_when_the_flag_is_off_and_passes_the_arguments_on(monkeypatch):
    import psycopg2
    seen = {}
    fake = _FakeConn()
    monkeypatch.setattr(psycopg2, "connect", lambda dsn, **kw: seen.update(dsn=dsn, kw=kw) or fake)
    monkeypatch.delenv("MULTI_TENANT_ENABLED", raising=False)
    assert db.connect("postgresql://x", connect_timeout=7) is fake
    assert seen == {"dsn": "postgresql://x", "kw": {"connect_timeout": 7}} and fake.executed == [] and fake.commits == 0


def test_if_the_tenant_cannot_be_set_the_connection_is_closed_and_the_error_is_raised(monkeypatch):
    import psycopg2
    fake = _FakeConn(fail=True)
    monkeypatch.setattr(psycopg2, "connect", lambda dsn, **kw: fake)
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with pytest.raises(RuntimeError):
        db.connect("postgresql://x")
    assert fake.closed is True and fake.commits == 0


def test_the_setting_uses_a_bound_parameter_and_is_session_wide(monkeypatch):
    import psycopg2
    fake = _FakeConn()
    monkeypatch.setattr(psycopg2, "connect", lambda dsn, **kw: fake)
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    with tenant.use_tenant("acme"):
        db.connect("postgresql://x")
    assert fake.executed == [("SELECT set_config('app.tenant', %s, false), set_config('app.tenant_strict', %s, false)", ("acme", "off"))]
    assert fake.commits == 1
    monkeypatch.setenv("MULTI_TENANT_STRICT", "true")
    fake2 = _FakeConn()
    monkeypatch.setattr(psycopg2, "connect", lambda dsn, **kw: fake2)
    db.connect("postgresql://x")
    assert fake2.executed[0][1] == ("default", "on")


def test_no_other_module_opens_an_application_connection():
    allowed = {"core/db.py", "core/integrations/sql_connectors.py"}          # the second one connects to a customer's own database
    found = set()
    for folder in ("core", "channels"):
        for p in (ROOT / folder).rglob("*.py"):
            if "psycopg2.connect(" in p.read_text(encoding="utf-8", errors="ignore"):
                found.add(str(p.relative_to(ROOT)))
    assert found == allowed, "Open application connections with core.db.connect(...): %s" % sorted(found - allowed)


@pytest.mark.parametrize("name", NAMES)
def test_strict_mode_is_set_on_every_factory_and_the_default_tenant_is_set_too(monkeypatch, name):
    monkeypatch.setenv("MULTI_TENANT_ENABLED", "true")
    monkeypatch.setenv("MULTI_TENANT_STRICT", "true")
    conn = _factories()[name]()
    try:
        cur = conn.cursor()
        cur.execute("SELECT current_setting('app.tenant', true), current_setting('app.tenant_strict', true)")
        assert cur.fetchone() == ("default", "on")           # the default tenant is set explicitly, not left to a fallback
    finally:
        conn.close()


def test_strict_mode_refuses_a_connection_that_has_no_tenant_and_otherwise_falls_back(monkeypatch):
    import psycopg2
    from core.employees._db import DATABASE_URL
    bare = psycopg2.connect(DATABASE_URL)                      # a connection that did not go through core.db
    try:
        cur = bare.cursor()
        cur.execute("INSERT INTO llm_usage (role) VALUES ('t_db_strict') RETURNING tenant_id")
        assert cur.fetchone()[0] == "default"                  # not strict: the old fallback
        bare.rollback()
        cur.execute("SELECT set_config('app.tenant_strict', 'on', false)")
        bare.commit()                                          # commit, as core.db does: a rollback would undo a session setting
        with pytest.raises(psycopg2.Error) as e:
            cur.execute("INSERT INTO llm_usage (role) VALUES ('t_db_strict')")
        assert "No tenant is set" in str(e.value)
        bare.rollback()
        cur.execute("SELECT set_config('app.tenant', 'acme', false)")
        bare.commit()
        cur.execute("INSERT INTO llm_usage (role) VALUES ('t_db_strict') RETURNING tenant_id")
        assert cur.fetchone()[0] == "acme"                     # strict with a tenant is fine
        bare.rollback()
        cur.execute("SELECT set_config('app.tenant', '', false)")
        bare.commit()
        with pytest.raises(psycopg2.Error):
            cur.execute("INSERT INTO llm_usage (role) VALUES ('t_db_strict')")   # an empty tenant counts as missing
    finally:
        bare.rollback()
        bare.close()
