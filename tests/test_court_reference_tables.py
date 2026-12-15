from fractions import Fraction

import pytest

from core.court.reference_tables import lookup


@pytest.mark.parametrize("key,expected", [("kilo", 1000), ("centi", Fraction(1, 100)), ("milli", Fraction(1, 1000))])
def test_exact_versioned_prefixes(key, expected):
    result = lookup("si-prefix-scale", "1", key)
    assert result["ok"]
    assert Fraction(result["exact"]) == expected
    assert result["unit"] == "1"
    assert result["table"] == {
        "name": "si-prefix-scale", "version": "1",
        "source": "https://doi.org/10.59161/AUEZ1291", "source_date": "2026",
    }


@pytest.mark.parametrize("args,error", [
    (("si-prefix-scale", "2", "kilo"), "unknown_table_version"),
    (("unknown", "1", "kilo"), "unknown_table_version"),
    (("si-prefix-scale", "1", "Kilo"), "unknown_reference_key"),
    (("si-prefix-scale", "", "kilo"), "bad_reference"),
    (("si-prefix-scale", ["1"], "kilo"), "bad_reference"),
    (("si-prefix-scale", "1", "x" * 81), "bad_reference"),
])
def test_fail_closed(args, error):
    assert lookup(*args) == {"ok": False, "error": error}


def test_mutation_cannot_change_snapshot():
    result = lookup("si-prefix-scale", "1", "kilo")
    result["table"]["source"] = "changed"
    assert lookup("si-prefix-scale", "1", "kilo")["table"]["source"].startswith("https://doi.org/")
