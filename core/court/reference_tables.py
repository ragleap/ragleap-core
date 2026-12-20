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
        # Peter Norvig, "English Letter Frequency Counts: Mayzner Revisited": the exact counts in the page's letter chart; they add up to the
        # page's stated total of 3,563,505,777,820 letters.
        values=(
            ("A", "286527429118", "letters"),
            ("B", "52905544693", "letters"),
            ("C", "119155568598", "letters"),
            ("D", "136017528785", "letters"),
            ("E", "445155370175", "letters"),
            ("F", "85635440629", "letters"),
            ("G", "66615316232", "letters"),
            ("H", "180074687596", "letters"),
            ("I", "269731642485", "letters"),
            ("J", "5657910830", "letters"),
            ("K", "19261229433", "letters"),
            ("L", "144998552911", "letters"),
            ("M", "89506734085", "letters"),
            ("N", "257770795264", "letters"),
            ("O", "272276534337", "letters"),
            ("P", "76112599849", "letters"),
            ("Q", "4292916949", "letters"),
            ("R", "223767519675", "letters"),
            ("S", "232082812755", "letters"),
            ("T", "330535289102", "letters"),
            ("U", "97273082907", "letters"),
            ("V", "37532682260", "letters"),
            ("W", "59712390260", "letters"),
            ("X", "8369138754", "letters"),
            ("Y", "59331661972", "letters"),
            ("Z", "3205398166", "letters"),
        ),
    ),
    ("standard-gravity", "1"): _Table(
        name="standard-gravity",
        version="1",
        source="https://physics.nist.gov/cgi-bin/cuu/Value?gn",
        source_date="2022 CODATA recommended values; exact by definition since the 3rd CGPM (1901)",
        # NIST lists the standard acceleration of gravity g_n as 9.806 65 m s^-2, exact. It is a conventional value, not local gravity.
        values=(("g_n", "9.80665", "m/s^2"),),
    ),
    ("video-frame-rates", "1"): _Table(
        name="video-frame-rates",
        version="1",
        source="ITU-T Rec. H.262 | ISO/IEC 13818-2, Table 6-4 frame_rate_value (https://www.itu.int/rec/T-REC-H.262)",
        source_date="checked against the Draft International Standard, ISO/IEC JTC1/SC29/WG11 N0702, 25 March 1994",
        # The eight frame_rate_value entries for frame_rate_code 0001 to 1000. The key is the rounded rate written with a decimal point;
        # the table prints 23,976, 29,97 and 59,94 with decimal commas.
        values=(
            ("23.976", "24000/1001", "frames per second"),
            ("24", "24", "frames per second"),
            ("25", "25", "frames per second"),
            ("29.97", "30000/1001", "frames per second"),
            ("30", "30", "frames per second"),
            ("50", "50", "frames per second"),
            ("59.94", "60000/1001", "frames per second"),
            ("60", "60", "frames per second"),
        ),
    ),
    ("carbon-14-half-life", "1"): _Table(
        name="carbon-14-half-life",
        version="1",
        source="https://www.nndc.bnl.gov/nudat3/decaysearchdirect.jsp?nuc=14C&unc=NDS",
        source_date="ENSDF evaluation by F. Ajzenberg-Selove, Nuclear Physics A523, 1 (1991); NuDat 3 page read 2026-12-19",
        # NuDat 3 lists the 14C half-life as 5700 y with uncertainty 30 y (a standard uncertainty, not a hard bound). "y" is the year as printed.
        values=(("half_life", "5700", "y"), ("uncertainty", "30", "y")),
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
