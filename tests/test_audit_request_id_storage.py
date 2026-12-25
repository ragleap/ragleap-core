"""Request IDs persist alongside state-changing HTTP audit rows."""
import asyncio
from datetime import datetime, timezone
from pathlib import Path

from core import audit, request_context, tenant


class Cursor:
    def __init__(self, rows=()):
        self.rows = list(rows)
        self.sql = ""
        self.params = None

    def execute(self, sql, params):
        self.sql = sql
        self.params = params

    def fetchall(self):
        return self.rows

    def close(self):
        pass


class Connection:
    def __init__(self, rows=()):
        self._cursor = Cursor(rows)

    def cursor(self):
        return self._cursor

    def commit(self):
        pass

    def close(self):
        pass


def test_record_persists_the_bound_request_id(monkeypatch):
    connection = Connection()
    monkeypatch.setattr(audit, "_connect", lambda: connection)
    token = request_context.bind("request-123")
    try:
        audit.record({"name": "owner", "role": "owner", "kind": "user"}, "post", "/settings", 200)
    finally:
        request_context.unbind(token)

    assert "request_id" in connection._cursor.sql
    assert connection._cursor.params[-1] == "request-123"


def test_schedule_captures_the_request_id_before_the_context_is_cleared(monkeypatch):
    connection = Connection()
    monkeypatch.setattr(audit, "_connect", lambda: connection)

    async def write_then_clear_context():
        token = request_context.bind("request-async-456")
        audit.schedule({"name": "owner", "role": "owner", "kind": "user"}, "PATCH", "/settings", 200)
        request_context.unbind(token)
        await asyncio.gather(*list(audit._tasks))

    asyncio.run(write_then_clear_context())

    assert connection._cursor.params[-1] == "request-async-456"


def test_list_events_returns_the_persisted_request_id(monkeypatch):
    row = (8, datetime.now(timezone.utc), "owner", "owner", "user", None, "POST", "/settings", 200, "request-789")
    connection = Connection([row])
    monkeypatch.setattr(audit, "_connect", lambda: connection)
    monkeypatch.setattr(tenant, "enabled", lambda: False)

    result = audit.list_events(limit=10)

    assert "request_id" in connection._cursor.sql
    assert result[0]["request_id"] == "request-789"


def test_schema_adds_the_column_for_existing_and_new_installs():
    root = Path(__file__).resolve().parents[1]
    schema = (root / "db" / "schema.sql").read_text(encoding="utf-8")

    assert "request_id TEXT" in schema
    assert "ALTER TABLE audit_events ADD COLUMN IF NOT EXISTS request_id TEXT;" in schema
