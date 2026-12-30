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
    """Wait for the threads started since the test began, and for those they start: a log line may be written after the answer was sent."""
    before = set(threading.enumerate())

    def wait():
        deadline = time.monotonic() + 5
        while (started := set(threading.enumerate()) - before) and time.monotonic() < deadline:
            for thread in started:
                thread.join(max(0, deadline - time.monotonic()))

    return wait


@pytest.fixture
def database(readiness, settle, monkeypatch):
    fake = FakeDatabase()
    monkeypatch.setenv("DATABASE_URL", DSN)
    monkeypatch.setattr(db, "connect", fake.connect)
    yield fake
    fake.release.set()
    settle()


class SlowHandler(logging.Handler):
    """A synchronous log handler that blocks in every line while `gate` is not set."""

    def __init__(self):
        super().__init__()
        self.gate = threading.Event()
        self.gate.set()
        self.entered = threading.Event()        # a line has arrived while the gate was closed
        self.left = threading.Event()           # and such a line has been let through
        self.levels = []

    def emit(self, record):
        self.levels.append(record.levelname)
        if not self.gate.is_set():
            self.entered.set()
            self.gate.wait(HANG_LIMIT)
            self.left.set()


@pytest.fixture
def slow_log(database, readiness, caplog):
    """Depends on `database`, so the gate is open again before that fixture waits for the threads."""
    handler = SlowHandler()
    caplog.set_level(logging.INFO, logger=readiness.logger.name)
    readiness.logger.addHandler(handler)
    yield handler
    handler.gate.set()
    readiness.logger.removeHandler(handler)


@pytest.fixture
def client():
    return TestClient(api.app)


def outcome(response):
    return response.status_code, response.json()


def wait_until(condition):
    """Wait a bounded time. The caller asserts afterwards, so a condition that never holds fails there."""
    deadline = time.monotonic() + 5
    while not condition() and time.monotonic() < deadline:
        time.sleep(0.005)


def threads_named(name):
    return [t for t in threading.enumerate() if t.name == name]


def readiness_lines(caplog, count):
    """The records of the module, after a bounded wait for `count` of them. For a test in which a hung check makes settle() useless."""
    def lines():
        return [r for r in caplog.records if "readiness" in r.name]

    wait_until(lambda: len(lines()) >= count and not threads_named("readiness-log"))
    return lines()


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


def test_no_log_line_is_written_while_the_lock_is_held(client, database, settle, readiness, monkeypatch, caplog):
    """A slow log handler must not hold the lock: the event loop takes it for every call."""
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.0)
    seen = []

    class Handler(logging.Handler):
        def emit(self, record):
            free = readiness._lock.acquire(timeout=1)       # not locked(): another thread may hold it for a moment
            if free:
                readiness._lock.release()
            seen.append((record.levelname, free))

    handler = Handler()
    caplog.set_level(logging.INFO, logger=readiness.logger.name)
    readiness.logger.addHandler(handler)
    try:
        database.fail_at = "connect"
        client.get("/ready")                # the failure
        settle()
        database.fail_at = None
        client.get("/ready")                # and the recovery
        settle()
        monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.2)
        database.hang_at = "connect"
        client.get("/ready")                # and the timeout, which a caller notices
        wait_until(lambda: len(seen) == 3)
    finally:
        readiness.logger.removeHandler(handler)
    assert seen == [("WARNING", True), ("INFO", True), ("WARNING", True)]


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
    assert ["TimeoutError" in r.getMessage() for r in readiness_lines(caplog, 1)] == [True]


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
    assert len(readiness_lines(caplog, 1)) == 1         # written before the next change, which could replace it
    database.hang_at = None
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 8.0)
    monkeypatch.setattr(readiness, "ABANDON_SECONDS", 0)
    assert client.get("/ready").status_code == 200

    def remembered():
        return dict(readiness._state), [r.getMessage() for r in caplog.records if "readiness" in r.name]

    readiness_lines(caplog, 2)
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

def test_an_error_that_is_not_an_exception_still_ends_the_check(client, database, settle, readiness, monkeypatch, caplog):
    def stop(dsn, **kwargs):
        raise ThreadStopped("marker-message")

    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.05)
    with monkeypatch.context() as patch:
        patch.setattr(db, "connect", stop)
        started = time.monotonic()
        assert outcome(client.get("/ready")) == (503, NOT_READY)
        assert time.monotonic() - started < 5       # well before the deadline of 8 seconds
    settle()
    assert "ThreadStopped" in caplog.text and "marker-message" not in caplog.text
    time.sleep(0.1)
    assert outcome(client.get("/ready")) == (200, READY)


@pytest.mark.parametrize("error", [ValueError, ThreadStopped])
def test_the_callers_get_an_answer_also_when_the_log_line_fails(database, settle, readiness, monkeypatch, caplog, error):
    caplog.set_level(logging.INFO)
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.0)
    attempts = []

    def broken(*args):
        attempts.append(args)
        raise error("the log is broken")

    monkeypatch.setattr(readiness.logger, "warning", broken)
    database.fail_at = "connect"
    check = concurrent.futures.Future()
    readiness._state.update(check=check, started=time.monotonic())
    readiness._run(check, readiness._state["started"])
    assert check.done() and check.result() is False
    assert readiness._state["check"] is None
    settle()
    assert len(attempts) == 1
    database.fail_at = None
    assert asyncio.run(readiness.is_ready()) is True
    settle()
    assert "passes again" in caplog.text        # one broken line does not end the logging


def refuse_threads(patch, name):
    """No thread with this name can be started. Returns the list of the refused ones."""
    start, refused = threading.Thread.start, []

    def refuse(self):
        if self.name == name:
            refused.append(self)
            raise RuntimeError("cannot start new thread")
        start(self)

    patch.setattr(threading.Thread, "start", refuse)
    return refused


def test_not_ready_when_no_thread_can_be_started(database, settle, readiness, monkeypatch, caplog):
    with monkeypatch.context() as patch:
        refused = refuse_threads(patch, "readiness")
        assert asyncio.run(readiness.is_ready()) is False
        assert len(refused) == 1
    settle()
    assert "RuntimeError" in caplog.text
    assert asyncio.run(readiness.is_ready()) is True


# ---- a log handler that blocks ----

def test_a_blocked_log_handler_does_not_stop_the_event_loop_at_a_timeout(database, slow_log, readiness, monkeypatch):
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.2)
    database.hang_at = "connect"
    slow_log.gate.clear()
    ticks = []

    async def tick():
        while True:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.01)

    async def exercise():
        ticker = asyncio.create_task(tick())
        started = time.monotonic()
        assert await readiness.is_ready() is False
        assert time.monotonic() - started < 0.2 + MARGIN
        assert await asyncio.to_thread(slow_log.entered.wait, 5)       # the warning is being written, and blocks
        assert await readiness.is_ready() is False
        await asyncio.sleep(0.05)
        ticker.cancel()
        assert not slow_log.left.is_set()                               # all of the above happened while it was blocked
        assert max(b - a for a, b in zip(ticks, ticks[1:])) < MARGIN

    asyncio.run(exercise())
    assert slow_log.levels == ["WARNING"]


def test_a_blocked_log_handler_does_not_change_the_answer_of_the_first_caller(database, slow_log, settle, readiness, monkeypatch):
    """The caller that started the check and one that reads its kept result must not get different answers."""
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.0)
    database.fail_at = "connect"
    assert asyncio.run(readiness.is_ready()) is False
    settle()
    assert slow_log.levels == ["WARNING"]
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 60.0)
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 2.0)
    database.fail_at = None
    slow_log.gate.clear()

    async def exercise():
        first = asyncio.create_task(readiness.is_ready())
        assert await asyncio.to_thread(slow_log.entered.wait, 5)       # the recovery is being written, and blocks
        later = await readiness.is_ready()
        assert (await first, later) == (True, True)
        assert not slow_log.left.is_set()

    asyncio.run(exercise())
    assert len(database.calls) == 2                                     # the later caller did get the kept result
    assert slow_log.levels == ["WARNING", "INFO"]


@pytest.mark.parametrize("changes", [20, 21])
def test_changes_during_a_blocked_log_line_use_one_thread_and_only_the_last_is_written(database, slow_log, settle, readiness,
                                                                                       monkeypatch, changes):
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.0)
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 2.0)
    slow_log.gate.clear()

    async def exercise():
        for n in range(changes):
            ready = n % 2 == 1              # the first change is a failure
            database.fail_at = None if ready else "connect"
            assert await readiness.is_ready() is ready
            if n == 0:
                assert await asyncio.to_thread(slow_log.entered.wait, 5)
            assert len(threads_named("readiness-log")) == 1
        return ready

    ready = asyncio.run(exercise())
    wait_until(lambda: not threads_named("readiness"))
    assert threads_named("readiness") == []             # no check is held up by the log
    assert slow_log.levels == ["WARNING"] and not slow_log.left.is_set()
    slow_log.gate.set()
    settle()
    assert len(slow_log.levels) == 2                    # the blocked line, then only the latest change
    assert slow_log.levels[-1] == ("INFO" if ready else "WARNING")


def test_a_caller_whose_wait_ends_just_after_the_check_gets_the_kept_result(database, settle, readiness, monkeypatch):
    """The result is kept a moment before the waiting caller hears of it. A slow start of the log thread makes that moment long."""
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.0)
    database.fail_at = "connect"
    assert asyncio.run(readiness.is_ready()) is False
    settle()
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 60.0)
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.2)
    database.fail_at = None
    start = threading.Thread.start

    def slow_start(self):
        if self.name == "readiness-log":
            time.sleep(0.5)
        start(self)

    monkeypatch.setattr(threading.Thread, "start", slow_start)

    async def exercise():
        return await readiness.is_ready(), await readiness.is_ready()

    assert asyncio.run(exercise()) == (True, True)
    assert len(database.calls) == 2


def test_a_failure_whose_log_thread_could_not_be_started_is_logged_by_a_later_check(database, slow_log, settle, readiness, monkeypatch):
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.0)
    database.fail_at = "connect"
    with monkeypatch.context() as patch:
        refuse_threads(patch, "readiness-log")
        assert asyncio.run(readiness.is_ready()) is False
    settle()
    assert slow_log.levels == []
    assert asyncio.run(readiness.is_ready()) is False       # no change of state, but the line is still to be written
    settle()
    assert slow_log.levels == ["WARNING"]
    assert asyncio.run(readiness.is_ready()) is False
    settle()
    assert slow_log.levels == ["WARNING"]                   # and it is written once


def test_a_reset_during_a_blocked_log_line_does_not_add_a_second_log_thread(database, slow_log, settle, readiness, monkeypatch):
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.0)
    database.fail_at = "connect"
    slow_log.gate.clear()
    assert asyncio.run(readiness.is_ready()) is False
    assert slow_log.entered.wait(5)
    readiness.reset()
    assert asyncio.run(readiness.is_ready()) is False
    assert len(threads_named("readiness-log")) == 1
    slow_log.gate.set()
    settle()
    assert slow_log.levels == ["WARNING", "WARNING"]        # the line of the time after the reset is not lost


@pytest.mark.parametrize("problem", ["fails", "hangs"])
def test_the_answer_is_the_same_when_the_log_thread_cannot_be_started(database, slow_log, settle, readiness, monkeypatch, problem):
    monkeypatch.setattr(readiness, "CACHE_SECONDS", 0.0)
    if problem == "fails":
        database.fail_at = "connect"
    else:
        monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 0.2)
        database.hang_at = "connect"
    with monkeypatch.context() as patch:
        refused = refuse_threads(patch, "readiness-log")
        assert asyncio.run(readiness.is_ready()) is False
        wait_until(lambda: refused)
        assert refused                      # the line was handed to that thread, not written by the check or the caller
    database.fail_at = database.hang_at = None
    database.release.set()
    settle()
    monkeypatch.setattr(readiness, "DEADLINE_SECONDS", 8.0)
    assert asyncio.run(readiness.is_ready()) is True
    settle()
    assert slow_log.levels[-1:] == ["INFO"]             # a later change is logged again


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
