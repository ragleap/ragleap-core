"""Pinned offline reference constants for court calculations."""
from dataclasses import asdict, dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class _Table:
    name: str
    version: str
    source: str
    source_date: str
    values: tuple[tuple[str, str, str], ...]


# Immutable snapshots. Keep old entries when adding a version so results can be replayed.
_TABLES = MappingProxyType({
    ("si-prefix-scale", "1"): _Table(
        name="si-prefix-scale",
        version="1",
        source="https://doi.org/10.59161/AUEZ1291",
        source_date="2026",
        values=(("kilo", "1000", "1"), ("centi", "1/100", "1"), ("milli", "1/1000", "1")),
    ),
})


def lookup(name, version, key) -> dict:
    """Resolve an explicit version; return an exact quantity and replay metadata."""
    if any(type(item) is not str or not 1 <= len(item) <= 80 for item in (name, version, key)):
        return {"ok": False, "error": "bad_reference"}
    table = _TABLES.get((name, version))
    if table is None:
        return {"ok": False, "error": "unknown_table_version"}
    for entry, exact, unit in table.values:
        if entry == key:
            metadata = asdict(table)
            del metadata["values"]
            return {"ok": True, "table": metadata, "key": key, "exact": exact, "unit": unit}
    return {"ok": False, "error": "unknown_reference_key"}


def validate_replay_record(record: object) -> dict:
    """Resolve a saved lookup again and refuse mismatches without mutating the record."""
    if type(record) is not dict or record.keys() != {"ok", "table", "key", "exact", "unit"}:
        return {"ok": False, "error": "bad_reference_record"}
    table = record["table"]
    if (
        record["ok"] is not True
        or type(table) is not dict
        or table.keys() != {"name", "version", "source", "source_date"}
        or any(type(value) is not str or not 1 <= len(value) <= 240 for value in table.values())
        or any(type(record[key]) is not str or not 1 <= len(record[key]) <= 80
               for key in ("key", "exact", "unit"))
    ):
        return {"ok": False, "error": "bad_reference_record"}
    expected = lookup(table["name"], table["version"], record["key"])
    if not expected["ok"]:
        return expected
    if record != expected:
        return {"ok": False, "error": "reference_record_mismatch"}
    return expected
