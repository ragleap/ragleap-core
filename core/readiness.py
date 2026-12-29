"""Can this process reach its database now? (GET /ready)

GET /health only says that the process answers. A load balancer calls GET /ready to stop sending requests that need the database while the
database cannot be reached. The endpoint needs no key, so it says nothing about the cause, and its cost is bounded:

  * the check is `SELECT 1` on a new connection, in its own thread. It reads no table.
  * a caller waits at most DEADLINE_SECONDS, counted from the start of the check. connect_timeout alone is not a bound: it does not cover
    name resolution, or a server that accepts the connection and then stops answering.
  * callers share one check. While it is past its deadline the answer is "not ready" at once.
  * a thread that hangs cannot be stopped, so a check older than ABANDON_SECONDS is given up and the next call starts a new one: a recovered
    database is noticed also when the old check never ends. At most MAX_ABANDONED given-up checks are alive at a time, so there are never
    more than 1 + MAX_ABANDONED threads and connections, however many calls arrive.
  * the result is kept for CACHE_SECONDS.
  * log lines are written by a thread of their own, one at a time: a log handler that blocks holds at most this one extra thread.
Only a change of state is logged, with the type of the error and never its text, which can contain the host and the user.
"""
import asyncio
import concurrent.futures
import logging
import os
import threading
import time

from core import db

logger = logging.getLogger(__name__)

DEADLINE_SECONDS = 2.0
CACHE_SECONDS = 1.0
ABANDON_SECONDS = 30
MAX_ABANDONED = 2
STATEMENT_TIMEOUT_MS = 1000
# libpq applies these on this side and sends none of them to the server. They end a connection whose peer is gone within seconds.
# They do not help when the peer still acknowledges the data but never answers; ABANDON_SECONDS covers that.
CONNECT_ARGS = {"connect_timeout": 2, "keepalives": 1, "keepalives_idle": 1, "keepalives_interval": 1, "keepalives_count": 2,
                "tcp_user_timeout": 2000}       # the last one is in milliseconds
_lock = threading.Lock()
_state = {"logging": False}  # True while a log thread is active. reset() leaves it alone: that thread clears it when it ends.
_abandoned = set()          # the given-up checks whose thread has not ended


def reset() -> None:
    """Forget the last result and every check. The first failure after a start is a change of state, so it is logged."""
    with _lock:
        _state.update(ready=True, until=0.0, check=None, started=0.0, unlogged=None)
        _abandoned.clear()


reset()


def _probe() -> None:
    """Raise when the database does not answer."""
    conn = db.connect(os.environ.get("DATABASE_URL", "postgresql://ragleap:ragleap@localhost:5432/ragleap_core"), **CONNECT_ARGS)
    try:
        cur = conn.cursor()
        # Not a connection option: a pooler such as PgBouncer can refuse that, and a healthy database would look not ready.
        cur.execute(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}")
        cur.execute("SELECT 1")
        cur.fetchone()
        conn.rollback()
    finally:
        conn.close()


def _record(current, error: str, **changes) -> None:
    """Keep the result, unless `current` is no longer the current check (given up, or a reset). An empty `error` means ready."""
    with _lock:
        if "check" in changes:              # the check has ended; in the same step, or a call in between could still give it up
            _abandoned.discard(current)
        if _state["check"] is not current:
            return
        changed = _state["ready"] != (not error)
        _state.update(changes, ready=not error)
        if changed:
            _state["unlogged"] = error      # replaces a change not written yet: that one is skipped, the last line tells the last state
        if _state["unlogged"] is not None and not _state["logging"]:
            try:
                threading.Thread(target=_write_log, name="readiness-log", daemon=True).start()
                _state["logging"] = True
            except RuntimeError:            # no thread available: the next result tries again
                pass


def _write_log() -> None:
    """The body of the log thread. A slow log handler blocks only this thread: not the event loop, not a check, and not the lock."""
    while True:
        with _lock:
            error, _state["unlogged"] = _state["unlogged"], None
            if error is None:
                _state["logging"] = False   # in the same step, or a change in between would find a thread that no longer looks
                return
        try:
            if error:
                logger.warning("The database readiness check failed (%s); GET /ready answers 503.", error)
            else:
                logger.info("The database readiness check passes again.")
        except BaseException:               # a broken log handler must not stop the later lines
            pass


def _run(check, started: float) -> None:
    """The body of the thread: one check, then its result for the cache and for the callers that wait."""
    error = ""
    try:
        _probe()
    except BaseException as e:          # whatever it is, a check that does not report its end would block the next ones
        error = type(e).__name__
    now = time.monotonic()
    if not error and now - started > DEADLINE_SECONDS:
        error = "TimeoutError"          # it did answer, but the callers were already told "not ready"
    try:
        _record(check, error, check=None, until=now + CACHE_SECONDS)
    finally:
        check.set_result(not error)


async def is_ready() -> bool:
    failed_start = ""
    with _lock:
        now = time.monotonic()
        if _state["until"] > now:
            return _state["ready"]
        check = _state["check"]
        if check is not None and now - _state["started"] > ABANDON_SECONDS and len(_abandoned) < MAX_ABANDONED:
            _abandoned.add(check)
            check = _state["check"] = None
        if check is None:
            new = concurrent.futures.Future()
            new.set_running_or_notify_cancel()          # from here a caller that goes away cannot cancel it for the others
            try:
                threading.Thread(target=_run, args=(new, now), name="readiness", daemon=True).start()
                check = new
                _state.update(check=check, started=now)
            except RuntimeError as e:                   # no thread available
                failed_start = type(e).__name__
        remaining = _state["started"] + DEADLINE_SECONDS - now
    if failed_start:
        _record(None, failed_start)
        return False
    if remaining > 0:                                   # a late caller does not wait: each wait leaves a callback on the check
        try:
            return await asyncio.wait_for(asyncio.wrap_future(check), remaining)
        except asyncio.TimeoutError:
            with _lock:                                 # the check may have ended just now: give the answer that later callers get
                if _state["check"] is not check and _state["until"] > time.monotonic():
                    return _state["ready"]
    _record(check, "TimeoutError")
    return False
