"""
Who did what: a plain record of every state-changing request made by a signed-in person.

The API key middleware (core/api.py) calls schedule() after each POST, PUT, PATCH and DELETE once it knows who is
calling: the person (or "Owner (shared key)"), their role, the method, the path and the answer status. Denied attempts
(403) are recorded too. Not recorded: reads, requests with no valid key, and the chat routes (a conversation is not a
change, and its text is private). Never recorded: bodies, query strings or keys, only the path.

record() never raises, and schedule() never makes a request wait for the database. If the table is missing (db/schema.sql
not applied yet) the event is dropped with a warning, repeated every few minutes with a failure count while the write
keeps failing, so a long outage stays visible instead of hiding behind one early line. A person's name is copied into each row, so the history stays
readable after the person is removed. The table is not trimmed: delete old rows yourself if it grows too large.
"""
import asyncio
import hashlib
import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
NOT_RECORDED_PREFIXES = ("/chat",)
_tasks = set()

# A failing audit write warns once, then again every WARN_INTERVAL_SECONDS with the count of failures since
# the last warning. Warnings carry only the event name and the exception type, never content or exception text.
WARN_INTERVAL_SECONDS = 300.0
_warn_state = {}          # failure point -> {"pending": failures since the last warning, "last_warned": monotonic time or None}
_warn_lock = threading.Lock()


def _failure_warning(key):
    """Count one audit failure at `key`. Returns (warn, failures_since_last_warning, is_repeat)."""
    now = time.monotonic()
    with _warn_lock:
        state = _warn_state.setdefault(key, {"pending": 0, "last_warned": None})
        state["pending"] += 1
        if state["last_warned"] is None or now - state["last_warned"] >= WARN_INTERVAL_SECONDS:
            count = state["pending"]
            is_repeat = state["last_warned"] is not None
            state["pending"] = 0
            state["last_warned"] = now
            return True, count, is_repeat
    return False, 0, False


def _clear_failure(key):
    """A success at `key` ends the episode: the next failure warns at once, as a first warning."""
    with _warn_lock:
        _warn_state.pop(key, None)


def _repeat_note(count, is_repeat):
    if not is_repeat:
        return ""
    return " (%d failure%s since the last warning)" % (count, "" if count == 1 else "s")


def _connect():
    from core import document_store
    return document_store._connect()


audit_logger = logging.getLogger("ragleap.audit")


def sha256_hex(text) -> str:
    return hashlib.sha256(str(text if text is not None else "").encode("utf-8", "replace")).hexdigest()


def emit(event: str, content=None, **fields) -> None:
    """Write one JSON audit line on the "ragleap.audit" logger, so a log shipper can keep it.

    The line starts with "AUDIT " and holds: ts (UTC), audit (the event name) and the fields given (empty ones are
    left out, each cut to 200 characters). If content is given, only its sha256 is written (content_sha256, of the
    full text); the text itself is never written. Turn the lines off with AUDIT_LOG_LINES=false. Never raises:
    if the line cannot be written, a warning is logged instead (repeated at intervals with a failure count
    while the sink keeps failing), so the action is never silently unrecorded.
    """
    if os.environ.get("AUDIT_LOG_LINES", "true").strip().lower() in ("false", "0", "no"):
        return
    try:
        line = {"ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "audit": event}
        for k, v in fields.items():
            if v is not None and v != "":
                line[k] = v if isinstance(v, (bool, int, float)) else str(v)[:200]
        from core import tenant
        if tenant.enabled():
            line.setdefault("tenant", tenant.current_tenant())      # one shared log shipper: every line says whose it is
        if "request_id" not in line:
            try:
                from core import request_context
                if request_context.current():
                    line["request_id"] = request_context.current()
                _clear_failure("emit_request_id")
            except Exception as e:
                warn, count, is_repeat = _failure_warning("emit_request_id")
                if warn:
                    logger.warning("could not attach the request id to audit event %r (%s)%s; the line is written without it",
                                   event, type(e).__name__, _repeat_note(count, is_repeat))
        if content is not None:
            line["content_sha256"] = sha256_hex(content)
        audit_logger.info("AUDIT %s", json.dumps(line, sort_keys=True, ensure_ascii=False))
        _clear_failure("emit")
    except Exception as e:
        warn, count, is_repeat = _failure_warning("emit")
        if warn:
            logger.warning("could not emit audit event %r (%s)%s; the action it describes is not in the audit log",
                           event, type(e).__name__, _repeat_note(count, is_repeat))


def should_record(method: str, path: str) -> bool:
    return (method or "").upper() in WRITE_METHODS and not any(
        (path or "") == p or (path or "").startswith(p + "/") for p in NOT_RECORDED_PREFIXES)


def record(actor: dict, method: str, path: str, status: int) -> None:
    """Write one event. Never raises."""
    try:
        conn = _connect()
        try:
            cur = conn.cursor()
            cur.execute("INSERT INTO audit_events (actor_name, actor_role, actor_kind, actor_user, method, path, status) "
                        "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                        (str(actor.get("name") or "unknown")[:120], str(actor.get("role") or "unknown"),
                         str(actor.get("kind") or "unknown"), actor.get("user_id"), method.upper(), (path or "")[:300],
                         int(status)))
            conn.commit()
        finally:
            conn.close()
        _clear_failure("record")
    except Exception as e:
        warn, count, is_repeat = _failure_warning("record")
        if warn:
            logger.warning("could not write an audit event (%s)%s; is db/schema.sql applied?",
                           type(e).__name__, _repeat_note(count, is_repeat))


def schedule(actor: dict, method: str, path: str, status: int) -> None:
    """Record in the background so the request never waits for the database."""
    if not actor or not should_record(method, path):
        return
    try:
        task = asyncio.get_running_loop().create_task(asyncio.to_thread(record, actor, method, path, status))
    except RuntimeError:
        record(actor, method, path, status)
        return
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def _parse_time(value, name):
    """An ISO 8601 time (UTC when it has no zone). Empty means no limit. Raises ValueError with a clear message."""
    if value in (None, ""):
        return None
    try:
        t = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        raise ValueError("%s must be an ISO 8601 time, for example 2026-11-09T00:00:00Z" % name)
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def list_events(limit: int = 100, actor: str = None, method: str = None, path: str = None, status: int = None,
                since: str = None, until: str = None, before_id: int = None) -> list:
    """Newest first. Optional filters, all combined with AND: actor (exact name), method, path (starts with),
    status, since (at or after), until (before) and before_id (only rows older than that id, to read the next page).
    """
    limit = max(1, min(int(limit), 500))
    sql = "SELECT id, at, actor_name, actor_role, actor_kind, actor_user, method, path, status FROM audit_events"
    where, params = [], []
    from core import tenant
    if tenant.enabled():
        # Row-level security does this too when it is applied; the filter is kept so an audit export is one tenant's even without it.
        where.append("tenant_id = %s")
        params.append(tenant.current_tenant())
    if actor:
        where.append("actor_name = %s")
        params.append(actor)
    if method:
        where.append("method = %s")
        params.append(str(method).strip().upper())
    if path:
        where.append("path LIKE %s ESCAPE '\\'")
        params.append(str(path).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
    if status is not None:
        where.append("status = %s")
        params.append(int(status))
    t_since, t_until = _parse_time(since, "since"), _parse_time(until, "until")
    if t_since:
        where.append("at >= %s")
        params.append(t_since)
    if t_until:
        where.append("at < %s")
        params.append(t_until)
    if before_id is not None:
        where.append("id < %s")
        params.append(int(before_id))
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY id DESC LIMIT %s"
    params.append(limit)
    conn = _connect()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        rows = cur.fetchall()
    finally:
        conn.close()
    return [{"id": r[0], "at": r[1].isoformat() if r[1] else None, "actor": r[2], "role": r[3], "kind": r[4],
             "user_id": str(r[5]) if r[5] else None, "method": r[6], "path": r[7], "status": r[8]} for r in rows]
