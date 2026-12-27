"""GET /ready: a short, bounded database check that a load balancer can call without a key (#2404).

No test here needs a database: core.db.connect is replaced, except in one test that connects to a closed port.
A check that hangs waits on an event, and the fixture releases it, so no thread outlives its test.
"""
import asyncio
import concurrent.futures
import logging
import re
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from core import api, auth_throttle, db

READY = {"status": "ready"}
NOT_READY = {"status": "not_ready"}
DSN = "postgresql://marker-user:marker-password@marker-host:5432/marker_db_test"
MARKERS = ("marker-user", "marker-password", "marker-host", "marker_db_test", "marker-message")
HANG_LIMIT = 10          # a hung check gives up by itself after this, so a wrong implementation fails instead of blocking the run
MARGIN = 3               # a slow machine is allowed this much on top of a deadline; well below HANG_LIMIT


class DatabaseDown(Exception):
    """Its name may be logged, its text may not."""


class ThreadStopped(BaseException):
    """Not an Exception, as SystemExit is not."""


def down():
    return DatabaseDown("marker-message: cannot reach " + DSN)


class FakeCursor:
    def __init__(self, conn):
        self.conn = conn

    def execute(self, query, params=None):
        text = " ".join((query % tuple(params) if params else query).lower().split()).rstrip("; ")
        self.conn.events.append(text)
        self.conn.database.on_execute(text)

    def fetchone(self):
        return (1,)

    def fetchall(self):
        return [(1,)]

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeConnection:
    def __init__(self, database):
        self.database = database
        self.events = []         # statements, "rollback", "commit" and "close", in order
        self.autocommit = False

    def cursor(self, *args, **kwargs):
        return FakeCursor(self)

    def rollback(self):
        self.events.append("rollback")

    def commit(self):
        self.events.append("commit")

    def close(self):
        self.events.append("close")


class FakeDatabase:
    """Stands in for core.db.connect. `fail_at` and `hang_at` are None, "connect", or the start of a statement in lower case."""

    def __init__(self):
        self.fail_at = None
        self.hang_at = None
        self.calls = []          # (dsn, kwargs) of every connection asked for
        self.connections = []
        self.entered = threading.Event()
        self.release = threading.Event()

    def _step(self, name):
        if self.hang_at and name.startswith(self.hang_at):
            release = self.release      # a test can give the next check an event of its own
            self.entered.set()
            release.wait(HANG_LIMIT)
        if self.fail_at and name.startswith(self.fail_at):
            raise down()

    def connect(self, dsn, **kwargs):
        self.calls.append((dsn, kwargs))
        self._step("connect")
        conn = FakeConnection(self)
        self.connections.append(conn)
        return conn

    def on_execute(self, text):
        self._step(text)


@pytest.fixture(autouse=True)
def readiness(monkeypatch):
    """The module under test with no remembered result, a deadline no healthy check can reach, and a cache that does not expire."""
    from core import readiness as module
    module.reset()
    monkeypatch.setattr(module, "DEADLINE_SECONDS", 8.0)
    monkeypatch.setattr(module, "CACHE_SECONDS", 60.0)
    monkeypatch.setattr(api, "RAGLEAP_API_KEY", "")
    yield module
    module.reset()


@pytest.fixture
def settle():
    """Wait for the threads started since the test began: a check may write its log line just after the answer was sent."""
    before = set(threading.enumerate())

    def wait():
        for thread in set(threading.enumerate()) - before:
            thread.join(5)

    return wait


@pytest.fixture
def database(readiness, settle, monkeypatch):
    fake = FakeDatabase()
    monkeypatch.setenv("DATABASE_URL", DSN)
    monkeypatch.setattr(db, "connect", fake.connect)
    yield fake
    fake.release.set()
    settle()


@pytest.fixture
def client():
    return TestClient(api.app)


def outcome(response):
    return response.status_code, response.json()


def in_one_loop(exercise):
    """Run `exercise(client)` with a client whose requests share one event loop, as they do on a real server."""
    async def main():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test.invalid") as c:
            await exercise(c)
    asyncio.run(main())


# ---- the two answers ----

def test_ready_when_the_database_answers(client, database):
    r = client.get("/ready")
    assert outcome(r) == (200, READY)
    assert r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("fail_at", ["connect", "set local", "select 1"])
def test_not_ready_when_the_connection_or_a_query_fails(client, database, fail_at):
    database.fail_at = fail_at
    r = client.get("/ready")
    assert outcome(r) == (503, NOT_READY)
    assert r.headers["cache-control"] == "no-store"


def test_not_ready_when_the_port_is_closed(client, settle, monkeypatch, caplog):
    """The real core.db.connect: nothing listens on port 1, so the connection is refused at once."""
    pytest.importorskip("psycopg2")
    caplog.set_level(logging.INFO)
    monkeypatch.setenv("DATABASE_URL", "postgresql://nobody:nothing@127.0.0.1:1/closed_test")
    assert outcome(client.get("/ready")) == (503, NOT_READY)
    settle()
    assert "OperationalError" in caplog.text
    assert "127.0.0.1" not in caplog.text and "nobody" not in caplog.text


# ---- what is sent to the database ----

def test_check_uses_the_application_connection_with_a_connect_timeout_and_no_options(client, database):
    client.get("/ready")
    assert len(database.calls) == 1
    dsn, kwargs = database.calls[0]
    assert dsn == DSN
    assert kwargs.get("connect_timeout") == 2
    assert "options" not in kwargs          # a pooler such as PgBouncer can refuse this startup parameter
    # libpq uses these on this side only, so nothing of them is sent to a pooler: a dead peer is noticed in seconds, not in hours
    assert {k: v for k, v in kwargs.items() if k != "connect_timeout"} == {
        "keepalives": 1, "keepalives_idle": 1, "keepalives_interval": 1, "keepalives_count": 2, "tcp_user_timeout": 2000}


def test_without_database_url_the_check_uses_the_default_address_of_the_application(client, database, monkeypatch):
    monkeypatch.delenv("DATABASE_URL")
    assert client.get("/ready").status_code == 200
    assert [dsn for dsn, _ in database.calls] == ["postgresql://ragleap:ragleap@localhost:5432/ragleap_core"]    # as in core/settings.py


def test_statement_timeout_is_set_in_the_transaction_of_the_query(client, database, settle):
    client.get("/ready")
    settle()
    assert len(database.connections) == 1
    conn = database.connections[0]
    assert conn.autocommit is False         # SET LOCAL has no effect outside a transaction
    assert re.fullmatch(r"set local statement_timeout (=|to) '?1000(ms)?'?", conn.events[0]), conn.events
    assert conn.events[1:] == ["select 1", "rollback", "close"]


@pytest.mark.parametrize("fail_at", [None, "set local", "select 1"])
def test_connection_is_closed_on_every_path(client, database, settle, fail_at):
    database.fail_at = fail_at
    client.get("/ready")
    settle()
    assert [c.events.count("close") for c in database.connections] == [1]
    assert database.connections[0].events[-1] == "close"


def test_limits_are_the_agreed_ones(monkeypatch, readiness):
    monkeypatch.undo()          # the fixture changed them for the other tests
    assert (readiness.DEADLINE_SECONDS, readiness.CACHE_SECONDS) == (2, 1)
    assert (readiness.ABANDON_SECONDS, readiness.MAX_ABANDONED) == (30, 2)


# ---- nothing about the failure leaves the server ----

@pytest.mark.parametrize("fail_at", ["connect", "select 1"])
def test_failure_details_are_not_in_the_answer_or_the_log(client, database, settle, caplog, fail_at):
    caplog.set_level(logging.DEBUG)
    database.fail_at = fail_at
    r = client.get("/ready")
    settle()
    assert r.status_code == 503
    assert "DatabaseDown" in caplog.text            # the log line exists, so the search below looks at something
    seen = r.text + repr(r.headers.multi_items()) + caplog.text + repr([vars(record) for record in caplog.records])
    assert [m for m in MARKERS if m in seen] == []


def test_only_a_change_of_state_is_logged(client, database, settle, readiness, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.05)

    def check(expected):
        assert client.get("/ready").status_code == expected
        settle()
        time.sleep(0.1)         # longer than the cache time, so the next call checks again

    database.fail_at = "connect"
    check(503)
    check(503)
    database.fail_at = None
    check(200)
    check(200)
    assert len(database.calls) == 4
    lines = [(r.levelname, "DatabaseDown" in r.getMessage()) for r in caplog.records if "readiness" in r.name]
    assert lines == [("WARNING", True), ("INFO", False)]


def test_no_log_line_is_written_while_the_lock_is_held(client, database, settle, readiness, monkeypatch):
    """A slow log handler must not hold the lock: the event loop takes it for every call."""
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.0)
    seen = []

    class Handler(logging.Handler):
        def emit(self, record):
            seen.append((record.levelname, readiness._lock.locked()))

    handler = Handler()
    monkeypatch.setattr(readiness.logger, "level", logging.INFO)
    readiness.logger.addHandler(handler)
    try:
        database.fail_at = "connect"
        client.get("/ready")                # the thread of the check logs the failure
        settle()
        database.fail_at = None
        client.get("/ready")                # and the recovery
        settle()
        monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.2)
        database.hang_at = "connect"
        client.get("/ready")                # a caller logs the timeout
    finally:
        readiness.logger.removeHandler(handler)
    assert seen == [("WARNING", False), ("INFO", False), ("WARNING", False)]


# ---- a check that hangs ----

@pytest.mark.parametrize("hang_at", ["connect", "select 1"])
def test_hung_check_is_not_ready_at_the_deadline(client, database, readiness, monkeypatch, hang_at):
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.2)
    database.hang_at = hang_at
    started = time.monotonic()
    r = client.get("/ready")
    elapsed = time.monotonic() - started
    assert outcome(r) == (503, NOT_READY)
    assert r.headers["cache-control"] == "no-store"
    assert database.entered.is_set()
    assert elapsed < 0.2 + MARGIN


def test_calls_after_the_deadline_start_no_second_check_and_do_not_wait(client, database, readiness, monkeypatch):
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 1.0)
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.05)
    database.hang_at = "connect"
    assert outcome(client.get("/ready")) == (503, NOT_READY)
    time.sleep(0.1)             # longer than the cache time: a remembered result is not what stops the second check
    started = time.monotonic()
    assert [outcome(client.get("/ready")) for _ in range(5)] == [(503, NOT_READY)] * 5
    assert time.monotonic() - started < 1.0         # five calls together take less than one deadline
    assert len(database.calls) == 1


def test_ready_again_after_a_hung_check_ends(client, database, settle, readiness, monkeypatch):
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.2)
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.05)
    database.hang_at = "select 1"
    assert outcome(client.get("/ready")) == (503, NOT_READY)
    database.hang_at = None
    database.release.set()
    settle()
    assert database.connections[0].events[-1] == "close"
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 8.0)
    time.sleep(0.1)
    assert outcome(client.get("/ready")) == (200, READY)
    assert len(database.calls) == 2


def test_a_late_answer_is_recorded_and_kept_as_not_ready(client, database, settle, readiness, monkeypatch, caplog):
    """Nobody waits any more when the deadline passes, so only the check itself can record that it was too slow."""
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.3)
    database.hang_at = "select 1"

    async def exercise():
        caller = asyncio.create_task(readiness.is_ready())
        assert await asyncio.to_thread(database.entered.wait, 5)
        caller.cancel()
        await asyncio.gather(caller, return_exceptions=True)
        await asyncio.sleep(0.5)

    asyncio.run(exercise())
    database.hang_at = None
    database.release.set()
    settle()
    assert database.connections[0].events[-2:] == ["rollback", "close"]     # the database did answer in the end
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 8.0)
    assert outcome(client.get("/ready")) == (503, NOT_READY)
    assert len(database.calls) == 1                                         # the answer above is the kept one
    assert [(r.levelname, "TimeoutError" in r.getMessage()) for r in caplog.records if "readiness" in r.name] == [("WARNING", True)]


def test_calls_after_the_deadline_do_not_wait_on_the_hung_check(database, readiness, monkeypatch, caplog):
    """Each wait leaves a callback on the check until it ends, so an unbounded number of late calls must not add any."""
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.1)
    database.hang_at = "connect"
    waits = []
    wrap_future = asyncio.wrap_future
    monkeypatch.setattr(readiness.asyncio, "wrap_future", lambda *a, **kw: waits.append(1) or wrap_future(*a, **kw))

    async def exercise():
        assert await readiness.is_ready() is False
        assert len(waits) == 1
        assert [await readiness.is_ready() for _ in range(50)] == [False] * 50
        assert len(waits) == 1

    asyncio.run(exercise())


def test_a_late_call_logs_the_timeout_when_no_earlier_caller_did(database, readiness, monkeypatch, caplog):
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.2)
    database.hang_at = "connect"

    async def exercise():
        caller = asyncio.create_task(readiness.is_ready())
        assert await asyncio.to_thread(database.entered.wait, 5)
        caller.cancel()
        await asyncio.gather(caller, return_exceptions=True)
        await asyncio.sleep(0.4)
        assert await readiness.is_ready() is False

    asyncio.run(exercise())
    assert ["TimeoutError" in r.getMessage() for r in caplog.records if "readiness" in r.name] == [True]


# ---- a check that never returns ----

def test_ready_again_while_the_first_check_still_hangs(client, database, readiness, monkeypatch):
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.1)
    monkeypatch.setattr(readiness, "ABANDON_SECONDS", 0.3)
    database.hang_at = "connect"
    assert outcome(client.get("/ready")) == (503, NOT_READY)
    database.hang_at = None                 # new connections work again; the first one is never answered
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 8.0)
    time.sleep(0.4)
    assert outcome(client.get("/ready")) == (200, READY)
    assert len(database.calls) == 2


@pytest.mark.parametrize("fail_at", [None, "connect"])
def test_a_given_up_check_that_ends_later_changes_nothing(client, database, settle, readiness, monkeypatch, caplog, fail_at):
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.1)
    database.hang_at = "connect"
    assert client.get("/ready").status_code == 503
    database.hang_at = None
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 8.0)
    monkeypatch.setattr(readiness, "ABANDON_SECONDS", 0)
    assert client.get("/ready").status_code == 200

    def remembered():
        return dict(readiness._state), [r.getMessage() for r in caplog.records if "readiness" in r.name]

    before = remembered()
    assert len(before[1]) == 2              # not ready, then ready again
    database.fail_at = fail_at
    database.release.set()
    settle()
    assert remembered() == before
    assert outcome(client.get("/ready")) == (200, READY)
    assert len(database.calls) == 2


def test_the_number_of_checks_that_hang_is_limited(client, database, readiness, monkeypatch):
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.05)
    database.hang_at = "connect"
    limit = 1 + readiness.MAX_ABANDONED
    before = set(threading.enumerate())
    releases = []

    def hung():
        return [t for t in set(threading.enumerate()) - before if t.name == "readiness"]

    def call_when_the_check_is_old():
        monkeypatch.setattr(readiness, "ABANDON_SECONDS", 0)
        assert outcome(client.get("/ready")) == (503, NOT_READY)
        monkeypatch.setattr(readiness, "ABANDON_SECONDS", 30)

    try:
        for _ in range(limit):
            releases.append(threading.Event())
            database.release = releases[-1]
            database.entered.clear()
            call_when_the_check_is_old()
            assert database.entered.wait(5)
        for _ in range(20):
            call_when_the_check_is_old()
        assert (len(database.calls), len(hung())) == (limit, limit)

        releases[0].set()                   # a given-up check ends and frees its place
        deadline = time.monotonic() + 5
        while len(hung()) == limit and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(hung()) == limit - 1
        assert client.get("/ready").status_code == 503
        assert len(database.calls) == limit         # the end of a given-up check does not end the running one
        for _ in range(20):
            call_when_the_check_is_old()
        assert (len(database.calls), len(hung())) == (limit + 1, limit)
    finally:
        for release in releases:
            release.set()


def test_other_requests_are_served_while_a_check_hangs(database):
    """60 waiting calls are more than the 40 worker threads of the server, so a waiting call must not hold one either."""
    database.hang_at = "connect"

    async def exercise(c):
        waiting = [asyncio.create_task(c.get("/ready")) for _ in range(60)]
        try:
            assert await asyncio.to_thread(database.entered.wait, 5)
            health = await asyncio.wait_for(c.get("/health"), timeout=5)
            assert outcome(health) == (200, {"status": "ok"})
            assert (await asyncio.wait_for(c.get("/office"), timeout=5)).status_code == 200
            assert not any(task.done() for task in waiting)
        finally:
            database.release.set()
            answers = await asyncio.gather(*waiting)
        assert [outcome(r) for r in answers] == [(200, READY)] * 60

    in_one_loop(exercise)


# ---- how many checks run ----

def test_simultaneous_calls_share_one_check(database):
    database.hang_at = "connect"

    async def exercise(c):
        waiting = [asyncio.create_task(c.get("/ready")) for _ in range(20)]
        try:
            assert await asyncio.to_thread(database.entered.wait, 5)
            await c.get("/health")          # a full round trip gives every waiting call time to arrive
            assert len(database.calls) == 1
        finally:
            database.release.set()
            answers = await asyncio.gather(*waiting)
        assert [outcome(r) for r in answers] == [(200, READY)] * 20
        assert len(database.calls) == 1

    in_one_loop(exercise)


def test_a_caller_that_goes_away_does_not_stop_the_check_for_the_others(database, readiness):
    database.hang_at = "connect"

    async def exercise():
        leaves, stays = [asyncio.create_task(readiness.is_ready()) for _ in range(2)]
        try:
            assert await asyncio.to_thread(database.entered.wait, 5)
            leaves.cancel()
            await asyncio.gather(leaves, return_exceptions=True)
            assert leaves.cancelled() and not stays.done()
        finally:
            database.release.set()
        assert await stays is True

    asyncio.run(exercise())
    assert len(database.calls) == 1


# ---- a check that breaks in an unexpected way ----

def test_an_error_that_is_not_an_exception_still_ends_the_check(client, database, readiness, monkeypatch, caplog):
    def stop(dsn, **kwargs):
        raise ThreadStopped("marker-message")

    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.05)
    with monkeypatch.context() as patch:
        patch.setattr(db, "connect", stop)
        started = time.monotonic()
        assert outcome(client.get("/ready")) == (503, NOT_READY)
        assert time.monotonic() - started < 5       # well before the deadline of 8 seconds
    assert "ThreadStopped" in caplog.text and "marker-message" not in caplog.text
    time.sleep(0.1)
    assert outcome(client.get("/ready")) == (200, READY)


def test_the_callers_get_an_answer_also_when_the_log_line_fails(database, readiness, monkeypatch):
    def broken(*args):
        raise ValueError("the log is broken")

    monkeypatch.setattr(readiness.logger, "warning", broken)
    database.fail_at = "connect"
    check = concurrent.futures.Future()
    readiness._state.update(check=check, started=time.monotonic())
    with pytest.raises(ValueError):
        readiness._run(check, readiness._state["started"])
    assert check.done() and check.result() is False
    assert readiness._state["check"] is None


def test_not_ready_when_no_thread_can_be_started(database, readiness, monkeypatch, caplog):
    def refuse(self):
        raise RuntimeError("cannot start new thread")

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", refuse)
        assert asyncio.run(readiness.is_ready()) is False
    assert "RuntimeError" in caplog.text
    assert asyncio.run(readiness.is_ready()) is True


@pytest.mark.parametrize("fail_at, expected", [(None, (200, READY)), ("connect", (503, NOT_READY))])
def test_result_is_kept_for_the_cache_time(client, database, fail_at, expected):
    database.fail_at = fail_at
    assert [outcome(client.get("/ready")) for _ in range(2)] == [expected] * 2
    assert len(database.calls) == 1


def test_recovered_database_is_ready_after_the_cache_time(client, database, readiness, monkeypatch):
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.05)
    database.fail_at = "connect"
    assert outcome(client.get("/ready")) == (503, NOT_READY)
    database.fail_at = None
    time.sleep(0.1)
    assert outcome(client.get("/ready")) == (200, READY)
    assert len(database.calls) == 2


# ---- access, and /health ----

def test_no_key_is_needed_also_during_a_lockout(client, database, monkeypatch):
    monkeypatch.setattr(api, "RAGLEAP_API_KEY", "k-test")
    monkeypatch.setattr(auth_throttle, "blocked_seconds", lambda client_id: 900)
    assert client.get("/settings", headers={"x-api-key": "k-test"}).status_code == 429
    assert outcome(client.get("/ready")) == (200, READY)


def test_health_is_unchanged_and_starts_no_check(client, database):
    database.fail_at = "connect"
    assert outcome(client.get("/health")) == (200, {"status": "ok"})
    assert database.calls == []
    assert outcome(client.get("/ready")) == (503, NOT_READY)
    assert outcome(client.get("/health")) == (200, {"status": "ok"})
    assert len(database.calls) == 1


def test_a_check_given_up_while_it_reports_its_end_is_not_counted_as_hanging(client, database, readiness, settle, monkeypatch):
    # Otherwise each such moment takes one place of MAX_ABANDONED for ever, and in the end a check that hangs is never given up.
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.05)
    monkeypatch.setattr(readiness, "ABANDON_SECONDS", 0)
    record, paused, go_on = readiness._record, threading.Event(), threading.Event()

    def slow_record(*args, **kwargs):
        if threading.current_thread().name == "readiness" and not paused.is_set():
            paused.set()
            go_on.wait(HANG_LIMIT)
        record(*args, **kwargs)

    monkeypatch.setattr(readiness, "_record", slow_record)
    try:
        client.get("/ready")
        assert paused.wait(HANG_LIMIT)
        client.get("/ready")                    # gives the first check up and starts another
        assert len(database.calls) == 2
    finally:
        go_on.set()
    settle()
    assert readiness._abandoned == set()
