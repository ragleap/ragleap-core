"""ragleap_agents.state - where a paused run lives between run() and resume().

A run's state is a plain JSON-safe dict, so any store that can keep a string
works (a file, Redis, a database row). The library ships two stores: the
in-memory store and a SQLite store (standard library only).

Concurrency: resume() claims a paused run before it executes anything. A store
that offers save_if_status(run_id, state, expected_status) -> bool (an atomic
compare-and-set; both shipped stores do) makes that claim safe across threads
and processes. A store with only save() and load() cannot: if several workers
can resume the same run, give your store an atomic compare-and-set (or a row
lock) around that sequence.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import sqlite3
import threading
import time
from typing import Any, Dict, Optional, Protocol

_RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_STATUSES = frozenset({"running", "awaiting_approval", "done", "rejected", "failed", "stopped"})
_TERMINAL_STATUSES = frozenset({"done", "rejected", "failed", "stopped"})


class StateStore(Protocol):
    def save(self, run_id: str, state: Dict[str, Any]) -> None: ...

    def load(self, run_id: str) -> Optional[Dict[str, Any]]: ...


class AtomicStateStore(StateStore, Protocol):
    def save_if_status(self, run_id: str, state: Dict[str, Any], expected_status: str) -> bool:
        """Save state only if the stored state's status is expected_status. True if saved."""
        ...


class InMemoryStateStore:
    """Keeps states as JSON text, so anything that cannot be serialised
    fails here, in development, and not in a real database later."""

    def __init__(self) -> None:
        self._data: Dict[str, str] = {}
        self._lock = threading.Lock()

    def save(self, run_id: str, state: Dict[str, Any]) -> None:
        text = _serialize(run_id, state)
        with self._lock:
            self._data[run_id] = text

    def load(self, run_id: str) -> Optional[Dict[str, Any]]:
        _check_run_id(run_id)
        with self._lock:
            text = self._data.get(run_id)
        return None if text is None else _parse(run_id, text)

    def save_if_status(self, run_id: str, state: Dict[str, Any], expected_status: str) -> bool:
        text = _serialize(run_id, state)
        with self._lock:
            current = self._data.get(run_id)
            if current is None or _parse(run_id, current).get("status") != expected_status:
                return False
            self._data[run_id] = text
        return True


def _check_run_id(run_id: Any) -> None:
    if not isinstance(run_id, str) or not _RUN_ID_RE.match(run_id):
        raise ValueError("invalid run id: use 1-64 of A-Z a-z 0-9 _ -")


def _check_state(run_id: str, state: Any) -> None:
    if not isinstance(state, dict) or state.get("run_id") != run_id or state.get("status") not in _STATUSES:
        raise ValueError("invalid run state: it must be a dict whose run_id matches and whose status is known")


def _check_json_value(value: Any, active: Optional[set] = None) -> None:
    if value is None or type(value) in (str, bool, int):
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("run state must contain only finite JSON numbers")
        return
    if type(value) not in (list, dict):
        raise ValueError("run state must contain only JSON-compatible values")
    if active is None:
        active = set()
    identity = id(value)
    if identity in active:
        raise ValueError("run state must not contain cycles")
    active.add(identity)
    try:
        if type(value) is list:
            for item in value:
                _check_json_value(item, active)
        else:
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError("run state object keys must be strings")
                _check_json_value(item, active)
    finally:
        active.remove(identity)


def _serialize(run_id: str, state: Any) -> str:
    _check_run_id(run_id)
    _check_state(run_id, state)
    try:
        _check_json_value(state)
        return json.dumps(state, allow_nan=False)
    except (TypeError, ValueError, OverflowError, RecursionError):
        raise ValueError("run state must contain only JSON-compatible values") from None


def _reject_json_constant(_value: str) -> None:
    raise ValueError("non-standard JSON constant")


def _parse(run_id: str, text: Any) -> Dict[str, Any]:
    try:
        state = json.loads(text, parse_constant=_reject_json_constant)
    except (TypeError, ValueError):
        raise ValueError("stored run state is corrupt") from None
    if not isinstance(state, dict) or state.get("run_id") != run_id or state.get("status") not in _STATUSES:
        raise ValueError("stored run state is corrupt")
    try:
        _check_json_value(state)
    except ValueError:
        raise ValueError("stored run state is corrupt") from None
    return state


class SQLiteStateStore:
    """A durable store in one SQLite file (standard library only).

    - JSON text only; nothing is unpickled.
    - A new file is created with mode 0600 (an existing file keeps its mode).
    - Run ids are limited to 1-64 of A-Z a-z 0-9 _ -.
    - save_if_status is atomic across threads and processes (BEGIN IMMEDIATE).
    - A stored row that is not valid JSON, is not a dict, names another run or
      has an unknown status is refused with ValueError, never executed.
    - The file is not encrypted. Protect it like the data it holds: tool
      arguments and observations are saved in it.
    - Use a real file path. ':memory:' is refused: every connection would get
      its own empty database.
    """

    def __init__(self, path: Any, timeout: float = 30.0) -> None:
        if not isinstance(path, (str, os.PathLike)) or os.fspath(path) in ("", ":memory:"):
            raise ValueError("path must be a file path (':memory:' is not supported)")
        self._path = os.fspath(path)
        self._timeout = float(timeout)
        if not os.path.exists(self._path):
            os.close(os.open(self._path, os.O_CREAT | os.O_RDWR, 0o600))
        with self._db() as db:
            db.execute("CREATE TABLE IF NOT EXISTS runs (run_id TEXT PRIMARY KEY, state TEXT NOT NULL, updated REAL NOT NULL)")
            db.execute("CREATE INDEX IF NOT EXISTS runs_updated ON runs(updated, run_id)")

    @contextlib.contextmanager
    def _db(self):
        conn = sqlite3.connect(self._path, timeout=self._timeout, isolation_level=None)
        try:
            yield conn
        finally:
            conn.close()

    def save(self, run_id: str, state: Dict[str, Any]) -> None:
        text = _serialize(run_id, state)
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO runs (run_id, state, updated) VALUES (?, ?, ?)", (run_id, text, time.time()))

    def load(self, run_id: str) -> Optional[Dict[str, Any]]:
        _check_run_id(run_id)
        with self._db() as db:
            row = db.execute("SELECT state FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return None if row is None else _parse(run_id, row[0])

    def save_if_status(self, run_id: str, state: Dict[str, Any], expected_status: str) -> bool:
        text = _serialize(run_id, state)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                row = db.execute("SELECT state FROM runs WHERE run_id = ?", (run_id,)).fetchone()
                if row is None or _parse(run_id, row[0])["status"] != expected_status:
                    db.execute("ROLLBACK")
                    return False
                db.execute("UPDATE runs SET state = ?, updated = ? WHERE run_id = ?", (text, time.time(), run_id))
                db.execute("COMMIT")
                return True
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise

    def prune_terminal(self, older_than: float) -> int:
        """Delete terminal runs last updated at or before the Unix timestamp.

        Running and approval-paused runs are never removed. This is an explicit
        maintenance operation; the store does not apply retention automatically.
        Invalid stored rows are preserved for separate inspection.
        This explicit scan holds a write transaction to prevent a concurrent
        save from being removed based on stale state.
        """
        if isinstance(older_than, bool) or not isinstance(older_than, (int, float)):
            raise ValueError("older_than must be a finite Unix timestamp")
        try:
            cutoff = float(older_than)
        except (OverflowError, ValueError):
            raise ValueError("older_than must be a finite Unix timestamp") from None
        if not math.isfinite(cutoff):
            raise ValueError("older_than must be a finite Unix timestamp")
        removed = 0
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                after_updated = float("-inf")
                after_run_id = ""
                while True:
                    rows = db.execute(
                        "SELECT run_id, state, updated FROM runs WHERE updated <= ? "
                        "AND (updated > ? OR (updated = ? AND run_id > ?)) "
                        "ORDER BY updated, run_id LIMIT 500",
                        (cutoff, after_updated, after_updated, after_run_id),
                    ).fetchall()
                    if not rows:
                        break
                    after_run_id, after_updated = rows[-1][0], rows[-1][2]
                    doomed = []
                    for run_id, text, _updated in rows:
                        try:
                            state = _parse(run_id, text)
                        except ValueError:
                            continue
                        if state["status"] in _TERMINAL_STATUSES:
                            doomed.append((run_id,))
                    if doomed:
                        db.executemany("DELETE FROM runs WHERE run_id = ?", doomed)
                        removed += len(doomed)
                db.execute("COMMIT")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise
        return removed
