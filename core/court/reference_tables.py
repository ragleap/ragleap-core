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
    ("english-letter-counts", "1"): _Table(
        name="english-letter-counts",
        version="1",
        source="https://norvig.com/mayzner.html",
        source_date="Google Books Ngrams English 20120701 corpus; the page itself is undated",
        # Peter Norvig, "English Letter Frequency Counts: Mayzner Revisited", counts as published (billions, rounded to 0.1).
        values=(
            ("A", "286.5", "10^9 letters"),
            ("B", "52.9", "10^9 letters"),
            ("C", "119.2", "10^9 letters"),
            ("D", "136.0", "10^9 letters"),
            ("E", "445.2", "10^9 letters"),
            ("F", "85.6", "10^9 letters"),
            ("G", "66.6", "10^9 letters"),
            ("H", "180.1", "10^9 letters"),
            ("I", "269.7", "10^9 letters"),
            ("J", "5.7", "10^9 letters"),
            ("K", "19.3", "10^9 letters"),
            ("L", "145.0", "10^9 letters"),
            ("M", "89.5", "10^9 letters"),
            ("N", "257.8", "10^9 letters"),
            ("O", "272.3", "10^9 letters"),
            ("P", "76.1", "10^9 letters"),
            ("Q", "4.3", "10^9 letters"),
            ("R", "223.8", "10^9 letters"),
            ("S", "232.1", "10^9 letters"),
            ("T", "330.5", "10^9 letters"),
            ("U", "97.3", "10^9 letters"),
            ("V", "37.5", "10^9 letters"),
            ("W", "59.7", "10^9 letters"),
            ("X", "8.4", "10^9 letters"),
            ("Y", "59.3", "10^9 letters"),
            ("Z", "3.2", "10^9 letters"),
        ),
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
