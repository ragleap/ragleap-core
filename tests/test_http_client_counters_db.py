"""
The shared HTTP client's counters live in the table http_destination_counters (Boardy's review of #1711 / #1715): durable (they
survive a restart or a crash, unlike a counter in memory), keyed by tenant, bounded per tenant. These tests use the real table.
"""
import pytest

from core import http_client as hc

TABLE = "http_destination_counters"


def _q(sql, params=()):
    conn = hc._store_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall() if cur.description else []
        conn.commit()
        return rows
    finally:
        conn.close()


@pytest.fixture(autouse=True)
def clean():
    _q("DELETE FROM %s" % TABLE)
    yield
    _q("DELETE FROM %s" % TABLE)


def test_a_count_is_stored_per_caller_host_reason_and_trust_and_grows():
    for _ in range(3):
        hc._count("erp", "10.0.0.5", "private_warn", "owner")
    hc._count("erp", "10.0.0.5", "private_warn", "untrusted")
    hc._count("erp", "10.0.0.6", "private_warn", "owner")
    rows = hc.counters()
    assert [(r["caller"], r["host"], r["reason"], r["trust"], r["count"]) for r in rows][0] == ("erp", "10.0.0.5", "private_warn", "owner", 3)
    assert len(rows) == 3 and sum(r["count"] for r in rows) == 5
    assert rows[0]["first"] <= rows[0]["last"] and rows[0]["first"].endswith("Z")


def test_the_counters_survive_a_new_process_state():
    hc._count("erp", "10.0.0.5", "private_warn", "owner")
    # nothing about the counters lives in this module's memory: a fresh read sees the row
    assert not [n for n in vars(hc) if n in ("_counts", "_count_lock")]
    assert hc.counters()[0]["count"] == 1


def test_a_row_carries_the_tenant_of_the_connection_and_counters_show_only_that_tenant():
    hc._count("erp", "10.0.0.5", "private_warn", "owner")
    assert _q("SELECT tenant_id FROM %s" % TABLE) == [("default",)]
    _q("INSERT INTO %s (caller, host, reason, trust, tenant_id) VALUES ('other', 'acme.example', 'private_warn', 'owner', 'acme')" % TABLE)
    assert [r["caller"] for r in hc.counters()] == ["erp"]  # the other tenant's host name is not shown
    hc._count("erp", "10.0.0.5", "private_warn", "owner")
    assert _q("SELECT count FROM %s WHERE tenant_id = 'default'" % TABLE) == [(2,)]
    assert _q("SELECT count FROM %s WHERE tenant_id = 'acme'" % TABLE) == [(1,)]


def test_the_same_key_in_two_tenants_is_two_rows():
    hc._count("erp", "10.0.0.5", "private_warn", "owner")
    _q("INSERT INTO %s (caller, host, reason, trust, tenant_id) VALUES ('erp', '10.0.0.5', 'private_warn', 'owner', 'acme')" % TABLE)
    assert _q("SELECT count(*) FROM %s" % TABLE) == [(2,)]


def test_the_table_is_bounded_per_tenant(monkeypatch):
    monkeypatch.setattr(hc, "COUNT_MAX_KEYS", 3)
    for i in range(10):
        hc._count("page", "evil%d.example" % i, "private_refused", "untrusted")
    rows = hc.counters()
    assert len(rows) == 4 and sum(r["count"] for r in rows) == 10
    assert [r["host"] for r in rows if r["host"] == "(other)"] == ["(other)"]
    hc._count("page", "evil0.example", "private_refused", "untrusted")  # an existing key still counts under its own name
    assert [r["count"] for r in hc.counters() if r["host"] == "evil0.example"] == [2]


def test_a_missing_table_gives_an_empty_answer_and_one_warning_and_no_exception(monkeypatch, caplog):
    with monkeypatch.context() as m:  # undone before the cleanup fixture runs
        m.setattr(hc, "_store_connect", lambda: (_ for _ in ()).throw(RuntimeError("could not connect: secret detail")))
        hc._store_warned[0] = False
        with caplog.at_level("WARNING", logger=hc.logger.name):
            hc._count("erp", "10.0.0.5", "private_warn", "owner")
            assert hc.counters() == []
    msgs = [r.getMessage() for r in caplog.records if "counter" in r.getMessage()]
    assert len(msgs) == 1 and "secret" not in msgs[0]


def test_the_route_reads_the_table(monkeypatch):
    from fastapi.testclient import TestClient
    from core import api
    monkeypatch.setattr(api, "RAGLEAP_API_KEY", "boot-key")
    hc._count("erp", "10.0.0.5", "private_warn", "owner")
    r = TestClient(api.app).get("/http-client/counters", headers={"x-api-key": "boot-key"})
    assert r.status_code == 200 and r.json()["counters"][0]["trust"] == "owner" and r.json()["counters"][0]["host"] == "10.0.0.5"
