"""The durable call counters: exact under concurrency, and an unreadable store is not reported as a spent budget."""
import threading
from datetime import datetime, timedelta, timezone

import pytest

from core import tool_usage
from core.connector_host import denials
from core.connector_host.usage import BudgetChecker, StoreUnavailable
from core.employees._db import get_connection

KEY = "run:TEST-USAGE:calls"


@pytest.fixture(autouse=True)
def _clean():
    def wipe():
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("DELETE FROM tool_usage WHERE counter_key LIKE '%TEST-USAGE%'")
            conn.commit()
        finally:
            conn.close()

    wipe()
    yield
    wipe()


def test_callers_at_the_same_moment_never_pass_the_limit():
    store, got = tool_usage.DatabaseCounterStore(), []
    start = threading.Barrier(20)

    def call():
        start.wait()
        got.append(store.incr_if_below(KEY, 5))

    threads = [threading.Thread(target=call) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(v for v in got if v is not None) == [1, 2, 3, 4, 5] and got.count(None) == 15
    assert store.read(KEY) == 5


def test_a_released_call_can_be_used_again_and_never_goes_below_zero():
    store = tool_usage.DatabaseCounterStore()
    assert store.incr_if_below(KEY, 1) == 1 and store.incr_if_below(KEY, 1) is None
    store.release(KEY)
    store.release(KEY)
    assert store.read(KEY) == 0 and store.incr_if_below(KEY, 1) == 1


def test_one_release_gives_back_exactly_one_call():
    store = tool_usage.DatabaseCounterStore()
    for _ in range(3):
        store.incr_if_below(KEY, 3)
    store.release(KEY)
    assert store.read(KEY) == 2


def test_a_limit_below_one_allows_nothing():
    store = tool_usage.DatabaseCounterStore()
    assert store.incr_if_below(KEY, 0) is None
    with pytest.raises(StoreUnavailable):
        store.read(KEY)


def test_missing_counter_and_recorded_zero_are_distinct():
    store = tool_usage.DatabaseCounterStore()
    with pytest.raises(StoreUnavailable):
        store.read(KEY)
    assert store.add(KEY, 0) == 0
    assert store.read(KEY) == 0
    assert store.incr_if_below(KEY, 1) == 1
    assert store.incr_if_below(KEY, 1) is None
    assert store.read(KEY) == 1


def test_a_spent_budget_and_an_unreadable_store_have_different_codes(monkeypatch):
    class Policy:
        allowed, declaration_id, operation = True, "builtin.test", "op"
        budgets = {"max_calls_per_run": 1}

    checker = BudgetChecker(tool_usage.DatabaseCounterStore())
    assert checker.reserve(Policy(), "TEST-USAGE", "2026-12-28") is None
    assert checker.reserve(Policy(), "TEST-USAGE", "2026-12-28").error == denials.E_BUDGET_EXCEEDED

    def down():
        raise RuntimeError("database down")

    monkeypatch.setattr(tool_usage, "get_connection", down)
    assert checker.reserve(Policy(), "TEST-USAGE", "2026-12-28").error == denials.E_BUDGET_STORE_UNAVAILABLE


def test_the_day_rolls_over_at_midnight_utc():
    india = timezone(timedelta(hours=5, minutes=30))
    assert tool_usage.utc_day(datetime(2026, 12, 29, 5, 29, tzinfo=india)) == "2026-12-28"
    assert tool_usage.utc_day(datetime(2026, 12, 29, 5, 30, tzinfo=india)) == "2026-12-29"
