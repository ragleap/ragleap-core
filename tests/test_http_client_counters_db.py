"""
The shared HTTP client's counters live in the table http_destination_counters (Boardy's review of #1711 / #1715): durable (they
survive a restart or a crash, unlike a counter in memory), keyed by tenant, bounded per tenant. These tests use the real table.
"""
import os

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


# ---- PR 1d: reservations per (caller, reason, trust) ----

def _rows(**where):
    return _q("SELECT caller, host, reason, trust, count FROM %s ORDER BY caller, reason, trust, host" % TABLE)


def test_a_flood_under_one_key_does_not_touch_another_key(monkeypatch):
    monkeypatch.setattr(hc, "COUNT_PER_KEY_ROWS", 5)
    hc._count("rest_api:fetch_user", "a.example", "private_refused", "untrusted")   # a different key, counted first
    for i in range(40):
        hc._count("page", "evil%d.example" % i, "private_refused", "untrusted")
    rows = _rows()
    flood = [r for r in rows if r[0] == "page"]
    assert len(flood) == 6 and sum(r[4] for r in flood) == 40 and [r[1] for r in flood].count("(other)") == 1
    assert [r for r in rows if r[0] == "rest_api:fetch_user"] == [("rest_api:fetch_user", "a.example", "private_refused", "untrusted", 1)]
    # the same caller under another reason or another trust level has its own reservation
    hc._count("page", "new.example", "private_warn", "owner")
    hc._count("page", "new.example", "private_refused", "user_influenced")
    assert {(r[2], r[3], r[1]) for r in _rows() if r[0] == "page"} >= {("private_warn", "owner", "new.example"),
                                                                       ("private_refused", "user_influenced", "new.example")}


def test_metadata_rows_survive_a_flood_under_another_reason(monkeypatch):
    monkeypatch.setattr(hc, "COUNT_PER_KEY_ROWS", 5)
    monkeypatch.setattr(hc, "COUNT_MAX_KEYS", 8)       # a tiny backstop: the flood fills it
    for i in range(30):
        hc._count("page", "evil%d.example" % i, "private_refused", "untrusted")
    for i in range(3):
        hc._count("page", "169.254.169.%d" % (i + 1), "blocked_metadata", "untrusted")
    hosts = [r[1] for r in _rows() if r[2] == "blocked_metadata"]
    assert hosts == ["169.254.169.1", "169.254.169.2", "169.254.169.3"]      # kept under their own names, not "(other)"


def test_metadata_has_its_own_fixed_reservation_per_caller(monkeypatch):
    monkeypatch.setattr(hc, "COUNT_METADATA_ROWS", 4)
    for i in range(10):
        hc._count("page", "169.254.169.%d" % (i + 1), "blocked_metadata", "untrusted")
    hc._count("other_caller", "169.254.169.250", "blocked_metadata", "owner")
    rows = [r for r in _rows() if r[2] == "blocked_metadata"]
    assert len([r for r in rows if r[0] == "page"]) == 5 and sum(r[4] for r in rows if r[0] == "page") == 10
    assert [r[1] for r in rows if r[0] == "other_caller"] == ["169.254.169.250"]


def test_the_backstop_applies_when_no_reservation_does(monkeypatch):
    monkeypatch.setattr(hc, "COUNT_MAX_KEYS", 4)
    for i in range(6):
        hc._count("c%d" % i, "h.example", "private_warn", "owner")        # six different keys, one host each
    rows = _rows()
    # past the backstop a new key is counted under "(other)" for that key (its own row), so no host name can grow the table further
    assert sum(r[4] for r in rows) == 6 and [r[1] for r in rows].count("(other)") == 2 and [r[1] for r in rows[:4]] == ["h.example"] * 4


def test_an_existing_row_keeps_its_name_after_the_reservation_is_full(monkeypatch):
    monkeypatch.setattr(hc, "COUNT_PER_KEY_ROWS", 2)
    for h in ("a.example", "b.example", "c.example", "a.example"):
        hc._count("page", h, "private_refused", "untrusted")
    assert {(r[1], r[4]) for r in _rows()} == {("a.example", 2), ("b.example", 1), ("(other)", 1)}


def test_the_defaults_are_the_documented_ones():
    assert (hc.COUNT_PER_KEY_ROWS, hc.COUNT_METADATA_ROWS, hc.COUNT_MAX_KEYS) == (100, 50, 2000)


# ---- a capped, timed-out or paged sync fails loudly and stores nothing ----

def test_a_failed_sync_stores_nothing_and_says_why(monkeypatch):
    import http.server
    import threading
    from core.integrations import service

    class H(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def log_message(self, *a):
            pass

        def do_GET(self):
            body = {"/paged": b'{"data": [{"user_id": "u1"}], "has_more": true}',
                    "/big": b"[" + b'{"user_id": "u1"},' * 500 + b'{"user_id": "u2"}]'}[self.path]
            self.send_response(200)
            self.end_headers()    # close-delimited: no Content-Length
            self.wfile.write(body)

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(hc, "_store_increment", lambda *a: None)
    ids = []
    try:
        for path, reason in (("/paged", "pagination is not supported"), ("/big", hc.REASONS["too_large"])):
            monkeypatch.setattr("core.integrations.rest_api._max_bytes", lambda: 1000)
            ds = service.create_data_source("pr1d-%s" % path.strip("/"), "rest_api", api_endpoint="http://127.0.0.1:%d%s" % (srv.server_address[1], path))
            ids.append(ds["id"])
            out = service.sync_data_source(ds["id"])
            assert out["success"] is False and reason in out["error"]
            rows = _q("SELECT last_sync_status, last_sync_error FROM data_sources WHERE id = %s", (ds["id"],))
            assert rows[0][0] == "failed" and reason in rows[0][1]
            assert _q("SELECT count(*) FROM synced_context_data WHERE data_source_id = %s", (ds["id"],)) == [(0,)]
        # the owner's single-page statement lets the same answer through
        monkeypatch.setattr("core.integrations.rest_api._max_bytes", lambda: 20 * 1024 * 1024)
        ds = service.create_data_source("pr1d-single", "rest_api", api_endpoint="http://127.0.0.1:%d/paged" % srv.server_address[1], single_page=True)
        ids.append(ds["id"])
        assert service.get_data_source(ds["id"]).single_page is True
        assert service.sync_data_source(ds["id"]) == {"success": True, "records_synced": 1}
    finally:
        srv.shutdown()
        srv.server_close()
        for i in ids:
            _q("DELETE FROM synced_context_data WHERE data_source_id = %s", (i,))
            _q("DELETE FROM data_sources WHERE id = %s", (i,))


# ---- the first hosts that overflow a reservation are logged (Boardy, after #1776) ----

def test_the_first_overflowing_hosts_are_logged_once_each_and_the_row_still_counts_them(monkeypatch, caplog):
    monkeypatch.setattr(hc, "COUNT_PER_KEY_ROWS", 2)
    monkeypatch.setattr(hc, "OVERFLOW_SAMPLE", 3)
    hc._reset_warnings()
    with caplog.at_level("WARNING", logger=hc.logger.name):
        for h in ("a.example", "b.example"):
            hc._count("page", h, "private_refused", "untrusted")        # kept by name: nothing logged
        for h in ("n1.example", "n2.example", "n1.example", "n3.example", "n4.example", "n5.example"):
            hc._count("page", h, "private_refused", "untrusted")
    lines = [r.getMessage() for r in caplog.records if "counted under (other)" in r.getMessage()]
    assert [l.rsplit("host=", 1)[1] for l in lines] == ["n1.example", "n2.example", "n3.example"]     # three distinct, once each
    assert all("caller=page" in l and "reason=private_refused" in l and "trust=untrusted" in l for l in lines)
    assert all(("pid=%d " % os.getpid()) in l for l in lines)      # attribution when several workers write the same log
    other = [r for r in hc.counters() if r["host"] == "(other)"]
    assert len(other) == 1 and other[0]["count"] == 6 and other[0]["first"] and other[0]["last"]   # the row keeps count and times


def test_an_overflowing_host_is_shortened_and_cleaned_in_the_log(monkeypatch, caplog):
    monkeypatch.setattr(hc, "COUNT_PER_KEY_ROWS", 1)
    hc._reset_warnings()
    hc._count("page", "first.example", "private_refused", "untrusted")
    with caplog.at_level("WARNING", logger=hc.logger.name):
        hc._count("page", "evil\r\nFAKE LOG LINE\t" + "x" * 300, "private_refused", "untrusted")
    line = [r.getMessage() for r in caplog.records if "counted under (other)" in r.getMessage()][0]
    assert "\n" not in line and "\r" not in line and "\t" not in line and len(line.rsplit("host=", 1)[1]) <= 100


def test_a_failing_log_never_breaks_the_counter(monkeypatch):
    monkeypatch.setattr(hc, "COUNT_PER_KEY_ROWS", 1)
    monkeypatch.setattr(hc.logger, "warning", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("log broke")))
    hc._reset_warnings()
    hc._count("page", "a.example", "private_refused", "untrusted")
    hc._count("page", "b.example", "private_refused", "untrusted")
    assert sum(r["count"] for r in hc.counters()) == 2
