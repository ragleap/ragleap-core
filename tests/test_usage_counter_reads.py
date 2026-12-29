"""Strict counter reads distinguish absent evidence, a recorded zero and a spent budget."""
from types import SimpleNamespace

import pytest

from core import gate_budget, tool_usage
from core.connector_host import denials
from core.connector_host.usage import BudgetChecker, MemoryCounterStore, StoreUnavailable


class _Cursor:
    def __init__(self, row):
        self.row = row

    def execute(self, sql, params):
        assert sql == "SELECT value FROM tool_usage WHERE counter_key = %s"
        assert params == ("fixture",)

    def fetchone(self):
        return self.row

    def close(self):
        pass


class _Connection:
    def __init__(self, row):
        self.row = row
        self.closed = False

    def cursor(self):
        return _Cursor(self.row)

    def commit(self):
        pass

    def close(self):
        self.closed = True


@pytest.mark.parametrize("value", [0, 3])
def test_recorded_counter_is_returned_by_both_stores(monkeypatch, value):
    memory = MemoryCounterStore()
    memory.add("fixture", value)
    connection = _Connection((value,))
    monkeypatch.setattr(tool_usage, "get_connection", lambda: connection)
    assert memory.read("fixture") == value
    assert tool_usage.DatabaseCounterStore().read("fixture") == value
    assert connection.closed


def test_missing_memory_counter_is_unverifiable():
    store = MemoryCounterStore()
    with pytest.raises(StoreUnavailable):
        store.read("fixture")
    assert "fixture" not in store.values


def test_missing_database_counter_is_unverifiable(monkeypatch):
    connection = _Connection(None)
    monkeypatch.setattr(tool_usage, "get_connection", lambda: connection)
    with pytest.raises(StoreUnavailable):
        tool_usage.DatabaseCounterStore().read("fixture")
    assert connection.closed


def test_database_read_failure_is_unverifiable_without_raw_error(monkeypatch):
    def down():
        raise RuntimeError("private fixture detail")

    monkeypatch.setattr(tool_usage, "get_connection", down)
    with pytest.raises(StoreUnavailable) as error:
        tool_usage.DatabaseCounterStore().read("fixture")
    assert "private fixture detail" not in str(error.value)


def test_reservation_distinguishes_recorded_zero_limit_and_store_failure():
    policy = SimpleNamespace(allowed=True, declaration_id="fixture", operation="inert",
                             budgets={"max_calls_per_run": 1})
    store = MemoryCounterStore()
    store.add("run:r:fixture:calls", 0)
    checker = BudgetChecker(store)
    assert checker.reserve(policy, "r", "d") is None
    assert checker.reserve(policy, "r", "d").error == denials.E_BUDGET_EXCEEDED
    store.unavailable = True
    assert checker.reserve(policy, "r", "d").error == denials.E_BUDGET_STORE_UNAVAILABLE


def test_gate_keeps_atomic_first_reservation_and_distinct_refusal_codes(monkeypatch):
    store = MemoryCounterStore()
    sent, refused = [], []
    monkeypatch.setattr(gate_budget, "_store", lambda: store)
    monkeypatch.setattr(gate_budget, "_limits", lambda action: ("fixture", {"max_calls_per_run": 1}))

    def send():
        sent.append(True)
        return "ok"

    with gate_budget.for_run("r"):
        assert gate_budget.counted("inert", send, refused.append) == "ok"
        assert gate_budget.counted("inert", send, refused.append).failure == "budget_exceeded"
        store.unavailable = True
        assert gate_budget.counted("inert", send, refused.append).failure == "budget_store_unavailable"
    assert sent == [True]
    assert refused == ["budget_exceeded", "budget_store_unavailable"]
