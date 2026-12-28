"""ReviewQueue: what an agent proposes waits for a person before it becomes memory.

propose() stores a pending proposal and never a memory entry. approve() writes the entry and closes the
proposal in one transaction, and needs the hash of the text the reviewer saw. A proposal that is approved,
rejected or expired keeps no text. The queue is a table in the store's file, created on first use."""
from __future__ import annotations

import hashlib
import sqlite3
import unicodedata
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Callable, List, Optional

from ragleap_security import Scope, check_size, require_scope

from .model import (CONSOLIDATION_SOURCE, ID_RE, KINDS, SOURCE_RE, TRUSTS, InvalidEntryError, MemoryEntry,
                    MemoryStoreError, NotFoundError, QuotaExceededError)
from .sharded import ShardedStore
from .sqlite_store import SQLiteStore, _iso, _scope_clause

STATES = ("pending", "approved", "rejected", "expired")
MAX_PENDING_CEILING = 1000
MAX_PROPOSAL_BYTES_CEILING = 8192
MAX_DAYS_CEILING = 365
MAX_LIST = 200
# Zero-width joiner and non-joiner are needed to write several scripts and emoji.
_ALLOWED_INVISIBLE = frozenset("\n\t\u200c\u200d")

_DDL = (
    "CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY, tenant TEXT NOT NULL, subject TEXT, agent TEXT,"
    " session TEXT, kind TEXT NOT NULL, text TEXT NOT NULL, text_hash TEXT NOT NULL, source TEXT NOT NULL,"
    " proposed_by TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN ('pending','approved','rejected','expired')),"
    " created_at TEXT NOT NULL, decided_at TEXT, decided_by TEXT, entry_id TEXT)",
    "CREATE INDEX IF NOT EXISTS proposals_scope ON proposals(tenant, subject, agent, session, state)",
)
_EXACT = "tenant = ? AND subject IS ? AND agent IS ? AND session IS ?"


class DuplicateProposalError(MemoryStoreError):
    """The same text is already pending, or was rejected recently, in this scope."""


def text_hash(text: str) -> str:
    """The hash approve() asks for: SHA-256 (hex) of the text as UTF-8."""
    if not isinstance(text, str):
        raise InvalidEntryError("text must be a string")
    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        raise InvalidEntryError("text is not valid Unicode") from None
    return hashlib.sha256(data).hexdigest()


def _hidden(ch: str) -> bool:
    if ch in _ALLOWED_INVISIBLE:
        return False
    # controls, format characters (bidi overrides, tag characters...), surrogates, private use,
    # and the supplementary variation selectors, which can carry data a reader does not see
    return unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Co") or 0xE0100 <= ord(ch) <= 0xE01EF


@dataclass(frozen=True)
class Proposal:
    id: str
    scope: Scope
    kind: str
    text: str  # empty once the proposal is decided
    text_hash: str
    source: str
    proposed_by: str
    state: str
    created_at: str
    decided_at: "str | None" = None
    decided_by: "str | None" = None
    entry_id: "str | None" = None


def _to_proposal(r: sqlite3.Row) -> Proposal:
    return Proposal(r["id"], Scope(r["tenant"], r["subject"], r["agent"], r["session"]), r["kind"], r["text"],
                    r["text_hash"], r["source"], r["proposed_by"], r["state"], r["created_at"], r["decided_at"],
                    r["decided_by"], r["entry_id"])


def _bounded(name: str, value: Any, ceiling: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= ceiling:
        raise InvalidEntryError(f"{name} must be an int from 1 to {ceiling}")
    return value


def _name(what: str, value: Any) -> str:
    if not isinstance(value, str) or not SOURCE_RE.match(value):
        raise InvalidEntryError(f"invalid {what}")
    return value


class ReviewQueue:
    def __init__(self, store: "SQLiteStore | ShardedStore", *, max_pending: int = 200, max_text_bytes: int = 4096,
                 duplicate_days: int = 30, pending_days: int = 30):
        if not isinstance(store, (SQLiteStore, ShardedStore)):
            raise InvalidEntryError("store must be a SQLiteStore or a ShardedStore")
        self.store = store
        self.max_pending = _bounded("max_pending", max_pending, MAX_PENDING_CEILING)
        self.max_text_bytes = _bounded("max_text_bytes", max_text_bytes, MAX_PROPOSAL_BYTES_CEILING)
        self.duplicate_days = _bounded("duplicate_days", duplicate_days, MAX_DAYS_CEILING)
        self.pending_days = _bounded("pending_days", pending_days, MAX_DAYS_CEILING)

    def _run(self, scope: Any, fn: Callable[[SQLiteStore, Scope, sqlite3.Connection], Any]) -> Any:
        """Run fn in one transaction on the file that holds scope's tenant."""
        def work(store: SQLiteStore, sc: Scope) -> Any:
            with store._tx() as db:
                for ddl in _DDL:
                    db.execute(ddl)
                return fn(store, sc, db)

        if isinstance(self.store, ShardedStore):
            return self.store._run(scope, work)
        return work(self.store, require_scope(scope))

    @staticmethod
    def _before(store: SQLiteStore, days: int) -> str:
        return _iso(store._clock() - timedelta(days=days))

    def _find(self, db: sqlite3.Connection, scope: Scope, proposal_id: Any) -> sqlite3.Row:
        row = None
        if isinstance(proposal_id, str) and ID_RE.match(proposal_id):
            clause, params = _scope_clause(scope)
            row = db.execute(f"SELECT * FROM proposals WHERE id = ? AND {clause}", [proposal_id, *params]).fetchone()
        if row is None:
            raise NotFoundError("no such proposal")
        return row

    def _open(self, store: SQLiteStore, db: sqlite3.Connection, scope: Scope, proposal_id: Any) -> sqlite3.Row:
        row = self._find(db, scope, proposal_id)
        if row["state"] != "pending":
            raise InvalidEntryError("the proposal is not pending")
        if row["created_at"] <= self._before(store, self.pending_days):
            raise InvalidEntryError("the proposal has expired")
        return row

    @staticmethod
    def _close(store: SQLiteStore, db: sqlite3.Connection, proposal_id: str, state: str, who: Optional[str],
               entry_id: Optional[str] = None) -> None:
        db.execute("UPDATE proposals SET state = ?, text = '', decided_at = ?, decided_by = ?, entry_id = ?"
                   " WHERE id = ?", [state, _iso(store._clock()), who, entry_id, proposal_id])

    def propose(self, scope: Scope, text: str, *, kind: str = "fact", source: str, proposed_by: str) -> Proposal:
        """Store a pending proposal in exactly `scope`. It is not memory and search never returns it."""
        if kind not in KINDS:
            raise InvalidEntryError("invalid kind")
        _name("source", source)
        _name("proposed_by", proposed_by)
        if source == CONSOLIDATION_SOURCE:
            raise InvalidEntryError("that source is reserved")
        if not isinstance(text, str) or not text.strip():
            raise InvalidEntryError("text must be a non-empty string")
        digest = text_hash(text)
        check_size(text, self.max_text_bytes, "text")
        if any(_hidden(c) for c in text):
            raise InvalidEntryError("text has control or invisible characters that a reviewer could not see")

        def work(store: SQLiteStore, sc: Scope, db: sqlite3.Connection) -> Proposal:
            check_size(text, store.max_text_bytes, "text")
            exact = [sc.tenant, sc.subject, sc.agent, sc.session]
            # decided rows are only needed for the duplicate window
            db.execute(f"DELETE FROM proposals WHERE {_EXACT} AND state != 'pending' AND decided_at <= ?",
                       [*exact, self._before(store, self.duplicate_days)])
            stale = self._before(store, self.pending_days)
            self._expire(store, db, f"{_EXACT} AND created_at <= ?", [*exact, stale], sc)
            if db.execute(f"SELECT 1 FROM proposals WHERE {_EXACT} AND text_hash = ? AND state IN"
                          " ('pending','rejected')", [*exact, digest]).fetchone():
                raise DuplicateProposalError("this text is already pending or was rejected recently")
            n = db.execute(f"SELECT COUNT(*) FROM proposals WHERE {_EXACT} AND state = 'pending'", exact).fetchone()[0]
            if n >= self.max_pending:
                raise QuotaExceededError("the review queue of this scope is full")
            pid = uuid.uuid4().hex
            db.execute("INSERT INTO proposals(id, tenant, subject, agent, session, kind, text, text_hash, source,"
                       " proposed_by, state, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,'pending',?)",
                       [pid, *exact, kind, text, digest, source, proposed_by, _iso(store._clock())])
            store._log("memory.proposed", sc, {"id": pid, "kind": kind, "bytes": len(text.encode("utf-8"))})
            return _to_proposal(self._find(db, sc, pid))

        return self._run(scope, work)

    def list(self, scope: Scope, *, state: str = "pending", limit: int = 50) -> "List[Proposal]":
        """Proposals `scope` covers, oldest first. Pending ones past pending_days are not listed."""
        if state not in STATES:
            raise InvalidEntryError("invalid state")
        limit = _bounded("limit", limit, MAX_LIST)

        def work(store: SQLiteStore, sc: Scope, db: sqlite3.Connection) -> "List[Proposal]":
            clause, params = _scope_clause(sc)
            sql = f"SELECT * FROM proposals WHERE {clause} AND state = ?"
            args = [*params, state]
            if state == "pending":
                sql += " AND created_at > ?"
                args.append(self._before(store, self.pending_days))
            rows = db.execute(sql + " ORDER BY created_at, id LIMIT ?", [*args, limit]).fetchall()
            return [_to_proposal(r) for r in rows]

        return self._run(scope, work)

    def approve(self, scope: Scope, proposal_id: str, *, approver: str, text_hash: str,
                trust: str = "model") -> MemoryEntry:
        """Write the proposal as a memory entry in the proposal's own scope. `text_hash` is the hash of the
        text the reviewer saw. `trust` is "model" unless the approver names another level."""
        _name("approver", approver)
        if trust not in TRUSTS:
            raise InvalidEntryError("invalid trust")

        def work(store: SQLiteStore, sc: Scope, db: sqlite3.Connection) -> MemoryEntry:
            row = self._open(store, db, sc, proposal_id)
            actual = hashlib.sha256(row["text"].encode("utf-8")).hexdigest()
            if not isinstance(text_hash, str) or text_hash != actual or actual != row["text_hash"]:
                raise InvalidEntryError("text_hash does not match the proposal")
            meta = {"proposal_id": row["id"], "proposed_by": row["proposed_by"], "approved_by": approver}
            exact, exp, meta_json = store._validate_new(
                Scope(row["tenant"], row["subject"], row["agent"], row["session"]), row["text"], row["kind"],
                row["source"], trust, 0.5, None, meta)
            entry = store._insert(db, exact, row["text"], row["kind"], row["source"], trust, 0.5, exp, (), meta_json)
            self._close(store, db, row["id"], "approved", approver, entry.id)
            store._log("memory.add", exact, {"id": entry.id, "kind": entry.kind, "trust": trust})
            store._log("memory.approved", exact, {"id": row["id"], "entry": entry.id, "trust": trust,
                                                  "approver": approver})
            return entry

        return self._run(scope, work)

    def reject(self, scope: Scope, proposal_id: str, *, approver: str) -> None:
        _name("approver", approver)

        def work(store: SQLiteStore, sc: Scope, db: sqlite3.Connection) -> None:
            row = self._open(store, db, sc, proposal_id)
            self._close(store, db, row["id"], "rejected", approver)
            store._log("memory.rejected", Scope(row["tenant"], row["subject"], row["agent"], row["session"]),
                       {"id": row["id"], "approver": approver})

        self._run(scope, work)

    def _expire(self, store: SQLiteStore, db: sqlite3.Connection, where: str, params: list, scope: Scope) -> int:
        ids = [r["id"] for r in db.execute(f"SELECT id FROM proposals WHERE {where} AND state = 'pending'", params)]
        for pid in ids:
            self._close(store, db, pid, "expired", None)
        if ids:
            store._log("memory.expired", scope, {"count": len(ids)})
        return len(ids)

    def expire(self, scope: Scope, *, older_than: Optional[timedelta] = None) -> int:
        """Close pending proposals older than `older_than` (default pending_days); returns how many."""
        if older_than is not None and (not isinstance(older_than, timedelta) or older_than < timedelta(0)):
            raise InvalidEntryError("older_than must be a timedelta of zero or more")

        def work(store: SQLiteStore, sc: Scope, db: sqlite3.Connection) -> int:
            age = timedelta(days=self.pending_days) if older_than is None else older_than
            clause, params = _scope_clause(sc)
            limit = _iso(store._clock() - min(age, timedelta(days=36500)))
            return self._expire(store, db, f"{clause} AND created_at <= ?", [*params, limit], sc)

        return self._run(scope, work)
