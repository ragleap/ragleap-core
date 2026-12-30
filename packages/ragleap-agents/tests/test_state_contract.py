"""Both state stores must enforce the same strict JSON contract."""

import json
import sqlite3

import pytest

from ragleap_agents import InMemoryStateStore, SQLiteStateStore


def _store(kind, tmp_path):
    if kind == "memory":
        return InMemoryStateStore()
    return SQLiteStateStore(tmp_path / "state.db")


@pytest.mark.parametrize("kind", ["memory", "sqlite"])
def test_both_stores_validate_run_ids_and_state_identity(kind, tmp_path):
    store = _store(kind, tmp_path)

    with pytest.raises(ValueError, match="invalid run id"):
        store.save("../bad", {"run_id": "../bad", "status": "done"})
    with pytest.raises(ValueError, match="invalid run id"):
        store.load("../bad")
    with pytest.raises(ValueError, match="run state"):
        store.save("r1", {"run_id": "other", "status": "done"})
    with pytest.raises(ValueError, match="run state"):
        store.save_if_status(
            "r1", {"run_id": "other", "status": "running"}, "awaiting_approval"
        )


@pytest.mark.parametrize("kind", ["memory", "sqlite"])
@pytest.mark.parametrize(
    "value",
    [
        float("nan"),
        float("inf"),
        float("-inf"),
        {1: "non-string key"},
        (1, 2),
    ],
)
def test_both_stores_reject_non_json_values(kind, value, tmp_path):
    store = _store(kind, tmp_path)
    state = {"run_id": "r1", "status": "done", "extra": value}

    with pytest.raises(ValueError, match="JSON-compatible"):
        store.save("r1", state)


@pytest.mark.parametrize("kind", ["memory", "sqlite"])
def test_both_stores_reject_cyclic_state(kind, tmp_path):
    store = _store(kind, tmp_path)
    cycle = []
    cycle.append(cycle)
    state = {"run_id": "r1", "status": "done", "extra": cycle}

    with pytest.raises(ValueError, match="JSON-compatible"):
        store.save("r1", state)


@pytest.mark.parametrize("kind", ["memory", "sqlite"])
def test_both_stores_refuse_nonstandard_numbers_in_stored_json(kind, tmp_path):
    store = _store(kind, tmp_path)
    store.save("r1", {"run_id": "r1", "status": "done"})
    corrupt = json.dumps({"run_id": "r1", "status": "done"})[:-1] + ',"value":NaN}'

    if kind == "memory":
        store._data["r1"] = corrupt
    else:
        with sqlite3.connect(tmp_path / "state.db") as connection:
            connection.execute(
                "UPDATE runs SET state = ? WHERE run_id = ?", (corrupt, "r1")
            )

    with pytest.raises(ValueError, match="stored run state is corrupt"):
        store.load("r1")
