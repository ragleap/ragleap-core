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
    ("standard-atomic-weights", "1"): _Table(
        name="standard-atomic-weights",
        version="1",
        source="CIAAW Abridged Standard Atomic Weights 2024, https://www.ciaaw.org/abridged-atomic-weights.htm",
        source_date="table titled 2024 (Atomic Weights 2021 plus the 2024 Gd, Lu and Zr revisions); page Last-Modified 2024-10-23; read 2026-12-20",
        # The abridged value and its plus-or-minus for each of the 84 elements the table gives a value for, copied as printed (trailing zeros
        # kept). These are the abridged values, not the interval standard atomic weights and not conventional values. CIAAW's standard atomic
        # weights page reads value +- U as
        # "atomic-weight values of normal materials are expected to lie" in [value - U, value + U]. Footnote letters as printed: g (geological or
        # biological materials outside the limits are known), m (modified isotopic compositions in commercial material), r (range in normal
        # terrestrial material). Atomic weights are dimensionless, so the unit is 1.
        values=(
            ("H", "1.0080", "1"), ("H:uncertainty", "0.0002", "1"), ("H:footnotes", "m", "CIAAW footnote letters"),
            ("He", "4.0026", "1"), ("He:uncertainty", "0.0001", "1"), ("He:footnotes", "g r", "CIAAW footnote letters"),
            ("Li", "6.94", "1"), ("Li:uncertainty", "0.06", "1"), ("Li:footnotes", "m", "CIAAW footnote letters"),
            ("Be", "9.0122", "1"), ("Be:uncertainty", "0.0001", "1"),
            ("B", "10.81", "1"), ("B:uncertainty", "0.02", "1"), ("B:footnotes", "m", "CIAAW footnote letters"),
            ("C", "12.011", "1"), ("C:uncertainty", "0.002", "1"),
            ("N", "14.007", "1"), ("N:uncertainty", "0.001", "1"), ("N:footnotes", "m", "CIAAW footnote letters"),
            ("O", "15.999", "1"), ("O:uncertainty", "0.001", "1"), ("O:footnotes", "m", "CIAAW footnote letters"),
            ("F", "18.998", "1"), ("F:uncertainty", "0.001", "1"),
            ("Ne", "20.180", "1"), ("Ne:uncertainty", "0.001", "1"), ("Ne:footnotes", "g m", "CIAAW footnote letters"),
            ("Na", "22.990", "1"), ("Na:uncertainty", "0.001", "1"),
            ("Mg", "24.305", "1"), ("Mg:uncertainty", "0.002", "1"),
            ("Al", "26.982", "1"), ("Al:uncertainty", "0.001", "1"),
            ("Si", "28.085", "1"), ("Si:uncertainty", "0.001", "1"),
            ("P", "30.974", "1"), ("P:uncertainty", "0.001", "1"),
            ("S", "32.06", "1"), ("S:uncertainty", "0.02", "1"),
            ("Cl", "35.45", "1"), ("Cl:uncertainty", "0.01", "1"), ("Cl:footnotes", "m", "CIAAW footnote letters"),
            ("Ar", "39.95", "1"), ("Ar:uncertainty", "0.16", "1"),
            ("K", "39.098", "1"), ("K:uncertainty", "0.001", "1"),
            ("Ca", "40.078", "1"), ("Ca:uncertainty", "0.004", "1"), ("Ca:footnotes", "g", "CIAAW footnote letters"),
            ("Sc", "44.956", "1"), ("Sc:uncertainty", "0.001", "1"),
            ("Ti", "47.867", "1"), ("Ti:uncertainty", "0.001", "1"),
            ("V", "50.942", "1"), ("V:uncertainty", "0.001", "1"),
            ("Cr", "51.996", "1"), ("Cr:uncertainty", "0.001", "1"),
            ("Mn", "54.938", "1"), ("Mn:uncertainty", "0.001", "1"),
            ("Fe", "55.845", "1"), ("Fe:uncertainty", "0.002", "1"),
            ("Co", "58.933", "1"), ("Co:uncertainty", "0.001", "1"),
            ("Ni", "58.693", "1"), ("Ni:uncertainty", "0.001", "1"), ("Ni:footnotes", "r", "CIAAW footnote letters"),
            ("Cu", "63.546", "1"), ("Cu:uncertainty", "0.003", "1"), ("Cu:footnotes", "r", "CIAAW footnote letters"),
            ("Zn", "65.38", "1"), ("Zn:uncertainty", "0.02", "1"), ("Zn:footnotes", "r", "CIAAW footnote letters"),
            ("Ga", "69.723", "1"), ("Ga:uncertainty", "0.001", "1"),
            ("Ge", "72.630", "1"), ("Ge:uncertainty", "0.008", "1"),
            ("As", "74.922", "1"), ("As:uncertainty", "0.001", "1"),
            ("Se", "78.971", "1"), ("Se:uncertainty", "0.008", "1"), ("Se:footnotes", "r", "CIAAW footnote letters"),
            ("Br", "79.904", "1"), ("Br:uncertainty", "0.003", "1"),
            ("Kr", "83.798", "1"), ("Kr:uncertainty", "0.002", "1"), ("Kr:footnotes", "g m", "CIAAW footnote letters"),
            ("Rb", "85.468", "1"), ("Rb:uncertainty", "0.001", "1"), ("Rb:footnotes", "g", "CIAAW footnote letters"),
            ("Sr", "87.62", "1"), ("Sr:uncertainty", "0.01", "1"), ("Sr:footnotes", "g r", "CIAAW footnote letters"),
            ("Y", "88.906", "1"), ("Y:uncertainty", "0.001", "1"),
            ("Zr", "91.222", "1"), ("Zr:uncertainty", "0.003", "1"), ("Zr:footnotes", "g", "CIAAW footnote letters"),
            ("Nb", "92.906", "1"), ("Nb:uncertainty", "0.001", "1"),
            ("Mo", "95.95", "1"), ("Mo:uncertainty", "0.01", "1"), ("Mo:footnotes", "g", "CIAAW footnote letters"),
            ("Ru", "101.07", "1"), ("Ru:uncertainty", "0.02", "1"), ("Ru:footnotes", "g", "CIAAW footnote letters"),
            ("Rh", "102.91", "1"), ("Rh:uncertainty", "0.01", "1"),
            ("Pd", "106.42", "1"), ("Pd:uncertainty", "0.01", "1"), ("Pd:footnotes", "g", "CIAAW footnote letters"),
            ("Ag", "107.87", "1"), ("Ag:uncertainty", "0.01", "1"), ("Ag:footnotes", "g", "CIAAW footnote letters"),
            ("Cd", "112.41", "1"), ("Cd:uncertainty", "0.01", "1"), ("Cd:footnotes", "g", "CIAAW footnote letters"),
            ("In", "114.82", "1"), ("In:uncertainty", "0.01", "1"),
            ("Sn", "118.71", "1"), ("Sn:uncertainty", "0.01", "1"), ("Sn:footnotes", "g", "CIAAW footnote letters"),
            ("Sb", "121.76", "1"), ("Sb:uncertainty", "0.01", "1"), ("Sb:footnotes", "g", "CIAAW footnote letters"),
            ("Te", "127.60", "1"), ("Te:uncertainty", "0.03", "1"), ("Te:footnotes", "g", "CIAAW footnote letters"),
            ("I", "126.90", "1"), ("I:uncertainty", "0.01", "1"),
            ("Xe", "131.29", "1"), ("Xe:uncertainty", "0.01", "1"), ("Xe:footnotes", "g m", "CIAAW footnote letters"),
            ("Cs", "132.91", "1"), ("Cs:uncertainty", "0.01", "1"),
            ("Ba", "137.33", "1"), ("Ba:uncertainty", "0.01", "1"),
            ("La", "138.91", "1"), ("La:uncertainty", "0.01", "1"), ("La:footnotes", "g", "CIAAW footnote letters"),
            ("Ce", "140.12", "1"), ("Ce:uncertainty", "0.01", "1"), ("Ce:footnotes", "g", "CIAAW footnote letters"),
            ("Pr", "140.91", "1"), ("Pr:uncertainty", "0.01", "1"),
            ("Nd", "144.24", "1"), ("Nd:uncertainty", "0.01", "1"), ("Nd:footnotes", "g", "CIAAW footnote letters"),
            ("Sm", "150.36", "1"), ("Sm:uncertainty", "0.02", "1"), ("Sm:footnotes", "g", "CIAAW footnote letters"),
            ("Eu", "151.96", "1"), ("Eu:uncertainty", "0.01", "1"), ("Eu:footnotes", "g", "CIAAW footnote letters"),
            ("Gd", "157.25", "1"), ("Gd:uncertainty", "0.01", "1"), ("Gd:footnotes", "g", "CIAAW footnote letters"),
            ("Tb", "158.93", "1"), ("Tb:uncertainty", "0.01", "1"),
            ("Dy", "162.50", "1"), ("Dy:uncertainty", "0.01", "1"), ("Dy:footnotes", "g", "CIAAW footnote letters"),
            ("Ho", "164.93", "1"), ("Ho:uncertainty", "0.01", "1"),
            ("Er", "167.26", "1"), ("Er:uncertainty", "0.01", "1"), ("Er:footnotes", "g", "CIAAW footnote letters"),
            ("Tm", "168.93", "1"), ("Tm:uncertainty", "0.01", "1"),
            ("Yb", "173.05", "1"), ("Yb:uncertainty", "0.02", "1"), ("Yb:footnotes", "g", "CIAAW footnote letters"),
            ("Lu", "174.97", "1"), ("Lu:uncertainty", "0.01", "1"), ("Lu:footnotes", "g", "CIAAW footnote letters"),
            ("Hf", "178.49", "1"), ("Hf:uncertainty", "0.01", "1"),
            ("Ta", "180.95", "1"), ("Ta:uncertainty", "0.01", "1"),
            ("W", "183.84", "1"), ("W:uncertainty", "0.01", "1"),
            ("Re", "186.21", "1"), ("Re:uncertainty", "0.01", "1"),
            ("Os", "190.23", "1"), ("Os:uncertainty", "0.03", "1"), ("Os:footnotes", "g", "CIAAW footnote letters"),
            ("Ir", "192.22", "1"), ("Ir:uncertainty", "0.01", "1"),
            ("Pt", "195.08", "1"), ("Pt:uncertainty", "0.02", "1"),
            ("Au", "196.97", "1"), ("Au:uncertainty", "0.01", "1"),
            ("Hg", "200.59", "1"), ("Hg:uncertainty", "0.01", "1"),
            ("Tl", "204.38", "1"), ("Tl:uncertainty", "0.01", "1"),
            ("Pb", "207.2", "1"), ("Pb:uncertainty", "1.1", "1"),
            ("Bi", "208.98", "1"), ("Bi:uncertainty", "0.01", "1"),
            ("Th", "232.04", "1"), ("Th:uncertainty", "0.01", "1"), ("Th:footnotes", "g", "CIAAW footnote letters"),
            ("Pa", "231.04", "1"), ("Pa:uncertainty", "0.01", "1"),
            ("U", "238.03", "1"), ("U:uncertainty", "0.01", "1"), ("U:footnotes", "g m", "CIAAW footnote letters"),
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
