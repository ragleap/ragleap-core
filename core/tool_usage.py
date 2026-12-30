"""Durable counters for tool call limits, in the table tool_usage. Nothing uses them yet: the gate is wired in a later step.

It has the methods the usage checker (BudgetChecker) calls. Any database error is raised, never swallowed, so the
checker refuses with budget_store_unavailable, which is a different code from budget_exceeded."""
from datetime import datetime, timezone
from typing import Optional

from core.employees._db import get_connection
from core.usage_errors import StoreUnavailable


def utc_day(now: Optional[datetime] = None) -> str:
    """The daily limit rolls over at 00:00 UTC, whatever the server's time zone."""
    return (now or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%d")


class DatabaseCounterStore:
    name = "database table tool_usage"

    def _run(self, sql: str, params: tuple) -> Optional[int]:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            row = cur.fetchone()
            conn.commit()
            cur.close()
            return None if row is None else int(row[0])
        finally:
            conn.close()

    def incr_if_below(self, key: str, limit: int) -> Optional[int]:
        """One statement, so callers at the same moment cannot pass the limit together. None when the limit is reached."""
        if limit < 1:
            return None
        return self._run(
            "INSERT INTO tool_usage (counter_key, value) VALUES (%s, 1) "
            "ON CONFLICT (tenant_id, counter_key) DO UPDATE SET value = tool_usage.value + 1, updated_at = now() "
            "WHERE tool_usage.value < %s RETURNING value", (key, limit))

    def add(self, key: str, amount: int) -> int:
        return self._run(
            "INSERT INTO tool_usage (counter_key, value) VALUES (%s, %s) "
            "ON CONFLICT (tenant_id, counter_key) DO UPDATE SET value = tool_usage.value + EXCLUDED.value, updated_at = now() "
            "RETURNING value", (key, amount))

    def release(self, key: str) -> None:
        """Gives one call back. Only for a call that certainly did not run."""
        self._run("UPDATE tool_usage SET value = value - 1, updated_at = now() WHERE counter_key = %s AND value > 0 "
                  "RETURNING value", (key,))

    def read(self, key: str) -> int:
        """Read recorded evidence; absence is not a verified zero or proof the limit is hit."""
        try:
            value = self._run("SELECT value FROM tool_usage WHERE counter_key = %s", (key,))
        except Exception:
            raise StoreUnavailable("counter could not be read") from None
        if value is None:
            raise StoreUnavailable("no recorded counter")
        return value
