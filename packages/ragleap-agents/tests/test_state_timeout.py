"""SQLite state-store timeout configuration must be validated consistently."""

import pytest

from ragleap_agents import SQLiteStateStore


@pytest.mark.parametrize(
    "timeout",
    [True, False, "1", None, -0.1, float("nan"), float("inf"), float("-inf"), 10**1000],
)
def test_invalid_sqlite_timeout_is_rejected(timeout, tmp_path):
    with pytest.raises(ValueError, match="timeout must be a finite non-negative number"):
        SQLiteStateStore(tmp_path / "state.db", timeout=timeout)


def test_zero_timeout_is_valid(tmp_path):
    store = SQLiteStateStore(tmp_path / "state.db", timeout=0)
    store.save("r1", {"run_id": "r1", "status": "done"})

    assert store.load("r1") == {"run_id": "r1", "status": "done"}
