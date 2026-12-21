from fractions import Fraction

import pytest

from core.court.reference_tables import lookup, validate_replay_record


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


def test_replay_uses_the_saved_exact_version_and_detaches_result():
    original = lookup("si-prefix-scale", "1", "milli")
    checked = validate_replay_record(original)
    assert checked == original
    assert checked["table"] is not original["table"]


@pytest.mark.parametrize(("part", "value"), [
    ("exact", "1/100"), ("unit", "m"), ("key", "kilo"),
    ("source", "https://example.invalid/changed"), ("source_date", "2025"),
])
def test_replay_refuses_edited_metadata_or_values(part, value):
    record = lookup("si-prefix-scale", "1", "milli")
    where = record["table"] if part in ("source", "source_date") else record
    where[part] = value
    assert validate_replay_record(record) == {"ok": False, "error": "reference_record_mismatch"}


def test_no_unknown_version_or_bad_record_fallback():
    record = lookup("si-prefix-scale", "1", "milli")
    record["table"]["version"] = "later"
    assert validate_replay_record(record) == {"ok": False, "error": "unknown_table_version"}
    assert validate_replay_record({"table": []}) == {"ok": False, "error": "bad_reference_record"}


def test_english_letter_counts_are_pinned_as_published():
    result = lookup("english-letter-counts", "1", "E")
    assert result["ok"] and result["exact"] == "445155370175" and result["unit"] == "letters"
    assert result["table"]["source"] == "https://norvig.com/mayzner.html"
    letters = [lookup("english-letter-counts", "1", chr(65 + i)) for i in range(26)]
    assert all(r["ok"] for r in letters)
    assert sum(int(r["exact"]) for r in letters) == 3_563_505_777_820
    assert lookup("english-letter-counts", "1", "e") == {"ok": False, "error": "unknown_reference_key"}


def test_standard_gravity_is_exact_and_sourced():
    result = lookup("standard-gravity", "1", "g_n")
    assert result["ok"] and Fraction(result["exact"]) == Fraction(980665, 100000) and result["unit"] == "m/s^2"
    assert result["table"]["source"] == "https://physics.nist.gov/cgi-bin/cuu/Value?gn"
    assert "2022 CODATA" in result["table"]["source_date"]
    assert validate_replay_record(result) == result


@pytest.mark.parametrize("key,expected", [("23.976", Fraction(24000, 1001)), ("25", 25), ("29.97", Fraction(30000, 1001)),
                                          ("59.94", Fraction(60000, 1001)), ("60", 60)])
def test_video_frame_rates_are_the_exact_h262_values(key, expected):
    result = lookup("video-frame-rates", "1", key)
    assert result["ok"] and Fraction(result["exact"]) == expected and result["unit"] == "frames per second"
    assert "Table 6-4" in result["table"]["source"] and validate_replay_record(result) == result


def test_carbon_14_half_life_is_pinned_with_its_uncertainty():
    value, spread = lookup("carbon-14-half-life", "1", "half_life"), lookup("carbon-14-half-life", "1", "uncertainty")
    assert value["ok"] and value["exact"] == "5700" and value["unit"] == "y"
    assert spread["ok"] and spread["exact"] == "30" and spread["unit"] == "y"
    assert value["table"]["source"] == "https://www.nndc.bnl.gov/nudat3/decaysearchdirect.jsp?nuc=14C&unc=NDS"
    assert "Ajzenberg-Selove" in value["table"]["source_date"] and "2026-12-19" in value["table"]["source_date"]
    assert validate_replay_record(value) == value and validate_replay_record(spread) == spread


@pytest.mark.parametrize("key,value,uncertainty", [("H", "1.0080", "0.0002"), ("C", "12.011", "0.002"), ("N", "14.007", "0.001"),
                                                   ("O", "15.999", "0.001"), ("Na", "22.990", "0.001"), ("S", "32.06", "0.02"),
                                                   ("Cl", "35.45", "0.01"), ("Cu", "63.546", "0.003"), ("Te", "127.60", "0.03"),
                                                   ("I", "126.90", "0.01"), ("Pb", "207.2", "1.1")])
def test_standard_atomic_weights_are_the_ciaaw_abridged_values_as_printed(key, value, uncertainty):
    result = lookup("standard-atomic-weights", "1", key)
    assert result["ok"] and result["exact"] == value and result["unit"] == "1"
    assert lookup("standard-atomic-weights", "1", key + ":uncertainty")["exact"] == uncertainty
    assert result["table"]["source"].endswith("https://www.ciaaw.org/abridged-atomic-weights.htm")
    assert "2024" in result["table"]["source_date"] and "read 2026-12-20" in result["table"]["source_date"]
    assert validate_replay_record(result) == result


def test_standard_atomic_weights_cover_84_elements_with_footnotes_as_printed():
    from core.court.reference_tables import _TABLES
    values = _TABLES[("standard-atomic-weights", "1")].values
    assert len([key for key, _, _ in values if ":" not in key]) == 84
    assert lookup("standard-atomic-weights", "1", "He:footnotes")["exact"] == "g r"
    assert lookup("standard-atomic-weights", "1", "C:footnotes") == {"ok": False, "error": "unknown_reference_key"}
    assert lookup("standard-atomic-weights", "1", "Tc") == {"ok": False, "error": "unknown_reference_key"}
