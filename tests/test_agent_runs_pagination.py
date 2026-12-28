"""Database-free tests for stable agent-run keyset pagination."""

from datetime import datetime, timezone
import uuid

import pytest

from core import agent_loop


class FakeCursor:
    def __init__(self, rows):
        self.rows = rows
        self.sql = None
        self.params = None
        self.closed = False

    def execute(self, sql, params):
        self.sql = sql
        self.params = params

    def fetchall(self):
        return self.rows

    def close(self):
        self.closed = True


class FakeConnection:
    def __init__(self, rows):
        self.cur = FakeCursor(rows)
        self.closed = False

    def cursor(self):
        return self.cur

    def close(self):
        self.closed = True


def run_row(run_id, created_at, status="done"):
    values = {
        "id": uuid.UUID(str(run_id)),
        "role": "support",
        "query": f"query-{run_id}",
        "context_answer": "",
        "status": status,
        "steps": [],
        "tainted": False,
        "pending_action_id": None,
        "summary": "",
        "created_at": created_at,
        "updated_at": created_at,
        "parent_id": None,
        "depth": 0,
        "cancel_requested": False,
        "tokens_used": 0,
    }
    return tuple(values[column] for column in agent_loop._COLS.split(", "))


def test_pages_use_status_filter_and_stable_timestamp_id_order(monkeypatch):
    run_ids = [uuid.UUID(int=value) for value in (3, 2, 1)]
    times = [datetime(2026, 2, 3, 12, 0, tzinfo=timezone.utc)] * 3
    first_connection = FakeConnection([
        run_row(run_ids[0], times[0]),
        run_row(run_ids[1], times[1]),
        run_row(run_ids[2], times[2]),
    ])
    monkeypatch.setattr(agent_loop, "get_connection", lambda: first_connection)

    first_page = agent_loop.list_runs_page(limit=2, status="done")

    assert [run["id"] for run in first_page["runs"]] == [str(run_ids[0]), str(run_ids[1])]
    assert first_page["next_cursor"]
    assert first_connection.cur.params == ["done", 3]
    assert "ORDER BY created_at DESC, id DESC LIMIT %s" in first_connection.cur.sql
    assert first_connection.closed and first_connection.cur.closed

    second_connection = FakeConnection([run_row(run_ids[2], times[2])])
    monkeypatch.setattr(agent_loop, "get_connection", lambda: second_connection)

    second_page = agent_loop.list_runs_page(
        limit=2,
        status="done",
        cursor=first_page["next_cursor"],
    )

    assert [run["id"] for run in second_page["runs"]] == [str(run_ids[2])]
    assert second_page["next_cursor"] is None
    assert second_connection.cur.params == [
        "done",
        times[1],
        uuid.UUID(str(run_ids[1])),
        3,
    ]
    assert "(created_at, id) < (%s, %s)" in second_connection.cur.sql


def test_page_limit_is_clamped_and_list_runs_keeps_list_response(monkeypatch):
    connection = FakeConnection([])
    monkeypatch.setattr(agent_loop, "get_connection", lambda: connection)

    page = agent_loop.list_runs_page(limit=1000)
    assert page == {"runs": [], "next_cursor": None}
    assert connection.cur.params == [agent_loop.MAX_RUN_PAGE_SIZE + 1]

    connection = FakeConnection([])
    monkeypatch.setattr(agent_loop, "get_connection", lambda: connection)
    assert agent_loop.list_runs(limit=50) == []


@pytest.mark.parametrize(
    "cursor",
    [
        "",
        "not-a-cursor",
        "eyJ2ZXJzaW9uIjoxLCJjcmVhdGVkX2F0IjoiMjAyNi0wMi0wM1QxMDowMDowMCIsImlkIjoiYmFkIn0",
    ],
)
def test_invalid_cursors_are_rejected_before_database_access(monkeypatch, cursor):
    monkeypatch.setattr(
        agent_loop,
        "get_connection",
        lambda: pytest.fail("invalid cursors must not acquire a database connection"),
    )

    with pytest.raises(ValueError, match="invalid cursor"):
        agent_loop.list_runs_page(cursor=cursor)


def test_cursor_rejects_oversized_values_before_database_access(monkeypatch):
    monkeypatch.setattr(
        agent_loop,
        "get_connection",
        lambda: pytest.fail("oversized cursors must not acquire a database connection"),
    )

    with pytest.raises(ValueError, match="invalid cursor"):
        agent_loop.list_runs_page(cursor="x" * 513)
