"""core/court/profile_frequency.py: genotype frequency and random match probability of a given profile, checked against published examples.

Published sources (each read on 2026-12-20):
- AALBERS: Aalbers and Gettings, "Revisiting guidance on population sampling for highly polymorphic STR loci", Forensic Sci. Int. Genet. 80
  (2026) 103336, doi 10.1016/j.fsigen.2025.103336 (open access, Europe PMC PMC12382342). Table 4 gives NRC II equations 4.1 and 4.10 with
  theta = 0.01 for p = 1% and 10% (heterozygotes with a second allele at 5%), to 4 places; the text gives 0.006 for theta = 0.03 and p = 1%.
- BUTLER: J.M. Butler, "NJSP 2006 Training Workshop" statistics handout (NIST, 2006-12-05), PDF pages 7 and 12: the D3S1358 16,17 example,
  the 13-locus U.S. Caucasian profile (1 in 837 trillion) and the 5/2N minimum for N = 302.
  https://archive.gfjc.fiu.edu/workshops/resources/literature/Stats/Misc/NJSP2006_Statistics.pdf
- NIJ: "Coincidence Approach", NIJ course Population Genetics and Statistics for Forensic Analysts (created 2023-07-17, archived).
  https://nij.ojp.gov/nij-hosted-online-training-courses/population-genetics-and-statistics-forensic-analysts/statistics/frequentist-approach/coincidence-approach
Every published figure was printed from rounded steps, so each test rounds the exact result to the printed places before comparing.
"""
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import probability
from core.court import profile_frequency as F

AALBERS = "Aalbers and Gettings, Forensic Sci. Int. Genet. 80 (2026) 103336, Table 4"


def _table(loci, **more):
    return {"name": "test-table", "version": "1", "population": "synthetic", "source": "synthetic", "source_date": "2026-12-20", "loci": loci, **more}


def _round(result, places):
    value = Fraction(result["genotype_frequency"]["exact"])
    return round(value, places)


def _freq(locus, a, b, table, theta="0", source=None):
    out = F.genotype_frequency(locus, a, b, table, theta, source)
    assert out["ok"] is True, out
    return out


# ---------------------------------------------------------------- published known answers

def test_aalbers_table_4_balding_nichols_with_theta_one_percent():
    table = _table({"L": {"rare": "0.01", "common": "0.10", "other": "0.05"}})
    cases = [("rare", "rare", "0.0012"), ("rare", "other", "0.0023"), ("common", "common", "0.0149"), ("common", "other", "0.0126")]
    for a, b, printed in cases:
        out = _freq("L", a, b, table, "0.01", AALBERS)
        assert _round(out, 4) == Fraction(printed), (a, b)
        assert "4.10" in out["formula"] and out["theta_source"] == AALBERS
    assert _freq("L", "common", "common", table, "0.01", AALBERS)["genotype_frequency"]["exact"] == "301/20200"


def test_aalbers_table_4_product_rule_and_the_theta_three_percent_sentence():
    table = _table({"L": {"rare": "0.01", "common": "0.10", "other": "0.05"}})
    for a, b, printed in [("rare", "rare", "0.0001"), ("rare", "other", "0.0010"), ("common", "common", "0.0100"), ("common", "other", "0.0100")]:
        out = _freq("L", a, b, table)
        assert _round(out, 4) == Fraction(printed) and "4.1" in out["formula"]
    assert _round(_freq("L", "rare", "rare", table, "0.03", AALBERS), 3) == Fraction("0.006")


def test_butler_d3s1358_heterozygote():
    out = _freq("D3S1358", "16", "17", _table({"D3S1358": {"16": "0.2533", "17": "0.2152"}}))
    assert _round(out, 4) == Fraction("0.1090") and out["genotype_frequency"]["exact"] == "681377/6250000"
    assert round(1 / Fraction(out["genotype_frequency"]["exact"]), 2) == Fraction("9.17")


def test_nij_d3s1358_heterozygote_without_theta():
    out = _freq("D3S1358", "15", "17", _table({"D3S1358": {"15": "0.2904", "17": "0.2000"}}))
    # NIJ prints 2pq as 0.11616 in its theta example and as 0.1161 here: the 4-place figure is cut, not rounded (rounding gives 0.1162)
    assert Fraction(out["genotype_frequency"]["exact"]) == Fraction("0.11616")
    assert Fraction(int(Fraction("0.11616") * 10 ** 4), 10 ** 4) == Fraction("0.1161")


def test_butler_minimum_allele_frequency_five_over_2n():
    rule = {"value": "5/604", "rule": "5/2N with N = 302", "source": "Butler, NJSP 2006 handout, PDF page 12 (NRC II 5/2N rule)"}
    table = _table({"D3S1358": {"11": "0.0017", "16": "0.2533"}}, minimum_frequency=rule)
    out = _freq("D3S1358", "11", "11", table)
    used = out["frequencies_used"][0]
    assert used["raised_to_minimum"] is True and used["frequency"]["exact"] == "5/604"
    assert round(Fraction(5, 604), 5) == Fraction("0.00828")
    assert out["table"]["minimum_frequency"]["rule"] == "5/2N with N = 302"
    assert _freq("D3S1358", "16", "16", table)["frequencies_used"][0]["raised_to_minimum"] is False


# ---------------------------------------------------------------- the formulas

def test_theta_zero_reduces_the_balding_nichols_formulas_to_the_product_rule():
    values = [Fraction(1, 1000), Fraction(1, 100), Fraction(1, 7), Fraction(1, 2), Fraction(9, 10), Fraction(1)]
    for p in values:
        for q in values:
            assert F._balding_nichols(p, q, False, Fraction(0)) == 2 * p * q == F._product_rule(p, q, False)
        assert F._balding_nichols(p, p, True, Fraction(0)) == p * p == F._product_rule(p, p, True)


def test_theta_zero_through_the_public_function_is_the_product_rule():
    table = _table({"L": {"a": "1/3", "b": "1/5"}})
    assert _freq("L", "a", "b", table, 0)["genotype_frequency"]["exact"] == "2/15"
    assert _freq("L", "a", "a", table, "0")["genotype_frequency"]["exact"] == "1/9"
    assert _freq("L", "a", "a", table, 0)["theta_source"] is None


def test_balding_nichols_is_not_always_above_the_product_rule():
    # synthetic: for two common alleles 4.10b is slightly below 2pq, so the module does not claim it is always larger
    table = _table({"L": {"a": "1/2", "b": "2/5"}})
    with_theta = Fraction(_freq("L", "a", "b", table, "1/100", "synthetic")["genotype_frequency"]["exact"])
    assert with_theta < Fraction(2, 5)


def test_genotype_results_carry_table_assumptions_and_notes():
    table = _table({"L": {"a": "1/10", "b": "1/20"}})
    out = _freq("L", "a", "b", table, "1/100", "synthetic")
    assert out["table"] == {"name": "test-table", "version": "1", "population": "synthetic", "source": "synthetic", "source_date": "2026-12-20",
                            "minimum_frequency": None}
    assert out["statement"].startswith("Under these assumptions the calculation gives a genotype frequency of")
    assert F.ASSUMPTION_THETA in out["assumptions"] and F.ASSUMPTION_UNRELATED in out["assumptions"]
    assert F.NOTE_CONDITIONAL in out["notes"] and F.NOTE_GIVEN in out["notes"] and F.NOTE_EXPERT in out["notes"]
    plain = _freq("L", "a", "b", table)
    assert F.ASSUMPTION_HWE in plain["assumptions"] and F.NOTE_CONDITIONAL not in plain["notes"]
    for text in (out["statement"], *out["notes"]):
        assert "is a match" not in text and "is the source" not in text


def test_genotype_refusals():
    table = _table({"L": {"a": "1/10", "b": "1/20", "z": "0"}})
    assert F.genotype_frequency("M", "a", "b", table, 0)["error"] == "locus_not_in_table"
    assert F.genotype_frequency("L", "x", "b", table, 0)["error"] == "allele_not_in_table"
    assert F.genotype_frequency("L", "z", "b", table, 0)["error"] == "zero_frequency"
    assert F.genotype_frequency("L", "a", "b", table, "1/100")["error"] == "missing_theta_source"
    assert F.genotype_frequency("L", "a", "b", table, "1/2", "synthetic")["error"] == "bad_theta"
    assert F.genotype_frequency("L", "a", "b", table, "-1/100", "synthetic")["error"] == "bad_theta"
    assert F.genotype_frequency("L", "a", "b", _table({"L": {"a": "0.6", "b": "0.6"}}), 0)["error"] == "frequencies_sum_above_one"
    assert F.genotype_frequency("L", "a", "b", _table({"L": {"a": "0.5", "b": "0.505"}}), 0)["ok"] is True
    assert F.genotype_frequency("L", "a", "b", {**table, "extra": 1}, 0)["error"] == "bad_table"
    assert F.genotype_frequency("L", "a", "b", {**table, "source": " "}, 0)["error"] == "missing_source"
    assert F.genotype_frequency("L", "a", "b", {**table, "source_date": None}, 0)["error"] == "missing_source_date"
    assert F.genotype_frequency("L", "a", "b", {**table, "population": ""}, 0)["error"] == "bad_table_label"
    many = _table({"L": {str(i): "1/1000" for i in range(F.MAX_ALLELES + 1)}})
    assert F.genotype_frequency("L", "1", "2", many, 0)["error"] == "too_big"
    loci = _table({str(i): {"a": "1/2"} for i in range(F.MAX_LOCI + 1)})
    assert F.genotype_frequency("1", "a", "a", loci, 0)["error"] == "too_big"
    big_minimum = _table({"L": {"a": "1/100", "b": "1/100"}}, minimum_frequency={"value": "9/10", "rule": "synthetic", "source": "synthetic"})
    assert F.genotype_frequency("L", "a", "b", big_minimum, 0)["error"] == "genotype_frequency_above_one"
    assert F.genotype_frequency("L", "a", "a", big_minimum, 0)["ok"] is True
    with_zero_and_rule = _table({"L": {"a": "1/10", "z": "0"}}, minimum_frequency={"value": "1/100", "rule": "synthetic", "source": "synthetic"})
    assert F.genotype_frequency("L", "z", "a", with_zero_and_rule, 0)["frequencies_used"][0]["raised_to_minimum"] is True


# ---------------------------------------------------------------- whole profiles

BUTLER_PROFILE = [("D3S1358", "16", "0.2533", "17", "0.2152"), ("VWA", "17", "0.2815", "18", "0.2003"), ("FGA", "21", "0.1854", "22", "0.2185"),
                  ("D8S1179", "12", "0.1854", "14", "0.1656"), ("D21S11", "28", "0.1589", "30", "0.2782"), ("D18S51", "14", "0.1374", "16", "0.1391"),
                  ("D5S818", "12", "0.3841", "13", "0.1407"), ("D13S317", "11", "0.3394", "14", "0.0480"), ("D7S820", "9", "0.1772", "9", "0.1772"),
                  ("D16S539", "9", "0.1126", "11", "0.3212"), ("TH01", "6", "0.2318", "6", "0.2318"), ("TPOX", "8", "0.5348", "8", "0.5348"),
                  ("CSF1PO", "10", "0.2169", "10", "0.2169")]


def _butler():
    loci = {locus: {a: pa, b: pb} for locus, a, pa, b, pb in BUTLER_PROFILE}
    table = _table(loci, name="butler-2006-handout-page-7", population="U.S. Caucasian (N = 302), as printed on the slide",
                   source="Butler, NJSP 2006 Training Workshop statistics handout, PDF page 7", source_date="2006-12-05")
    profile = {"profile_id": "P-0001", "loci": {locus: [a, b] for locus, a, _, b, _ in BUTLER_PROFILE}}
    return profile, table


def test_butler_thirteen_locus_profile_is_one_in_837_trillion():
    profile, table = _butler()
    out = F.profile_rmp(profile, table, 0)
    assert out["ok"] is True and out["loci_used"] == 13 and out["partial"] is False and out["loci_not_typed"] == []
    assert out["one_in"] == 836576205995208 and out["one_in_short"] == "1 in 8.36 x 10^14"
    assert round(Fraction(out["one_in"], 10 ** 12)) == 837                      # the handout: "1 in 837 trillion"
    assert [row["locus"] for row in out["loci"]] == [row[0] for row in BUTLER_PROFILE]
    assert round(1 / Fraction(out["loci"][0]["genotype_frequency"]["exact"]), 2) == Fraction("9.17")
    assert F.ASSUMPTION_LOCI in out["assumptions"] and F.NOTE_FALLACY in out["notes"] and F.NOTE_POPULATION in out["notes"]
    assert out["statement"] == ("Under these assumptions the calculation gives a random match probability of about 1.196 x 10^-15 (1 in 8.36 x 10^14) "
                                "for profile P-0001 at 13 loci.")


def test_nij_three_locus_product_and_the_rounding_down():
    # The NIJ page gives three genotype frequencies, not alleles. Each is written here as a heterozygote 2pq with p = 1/2 and q = the printed
    # value, which reproduces the printed frequency exactly. NIJ prints 1 in 10,941 from its rounded product 0.0000914; the exact product
    # gives 10938.43..., rounded down to 10938.
    table = _table({"D3S1358": {"h": "1/2", "q": "0.07534"}, "vWA": {"h": "1/2", "q": "0.02725"}, "FGA": {"h": "1/2", "q": "0.04453"}})
    profile = {"profile_id": "nij-example", "loci": {"D3S1358": ["h", "q"], "vWA": ["h", "q"], "FGA": ["h", "q"]}}
    out = F.profile_rmp(profile, table, 0)
    rmp = Fraction(out["random_match_probability"]["exact"])
    assert rmp == Fraction("0.07534") * Fraction("0.02725") * Fraction("0.04453")
    assert round(rmp, 7) == Fraction("0.0000914")
    assert out["one_in"] == 10938 and out["one_in_short"] == "1 in 1.09 x 10^4"
    assert round(1 / Fraction("0.0000914")) == 10941


def test_partial_profiles_are_flagged_in_table_order():
    profile, table = _butler()
    profile["loci"] = {"TPOX": ["8", "8"], "D3S1358": ["16", "17"]}
    out = F.profile_rmp(profile, table, 0)
    assert out["partial"] is True and out["loci_used"] == 2 and F.NOTE_PARTIAL in out["notes"]
    assert out["loci_not_typed"] == [row[0] for row in BUTLER_PROFILE if row[0] not in ("TPOX", "D3S1358")]
    assert [row["locus"] for row in out["loci"]] == ["TPOX", "D3S1358"]


def test_mixtures_single_alleles_and_unknown_loci_are_refused():
    _, table = _butler()
    mixture = {"profile_id": "x", "loci": {"D3S1358": ["15", "16", "17"]}}
    out = F.profile_rmp(mixture, table, 0)
    assert out["error"] == "mixture_refused" and out["reason"] == "single-source profiles only; mixtures need an expert and other methods"
    assert F.profile_rmp({"profile_id": "x", "loci": {"D3S1358": ["16"]}}, table, 0)["error"] == "single_allele_at_locus"
    assert F.profile_rmp({"profile_id": "x", "loci": {"PENTA E": ["5", "7"]}}, table, 0)["error"] == "locus_not_in_table"
    assert F.profile_rmp({"profile_id": "x", "loci": {"D3S1358": ["16", "20"]}}, table, 0)["error"] == "allele_not_in_table"
    assert F.profile_rmp({"profile_id": "x", "loci": {}}, table, 0)["error"] == "bad_profile_loci"
    assert F.profile_rmp({"profile_id": "x", "loci": {"D3S1358": []}}, table, 0)["error"] == "bad_alleles"
    assert F.profile_rmp({"profile_id": " ", "loci": {"D3S1358": ["16", "17"]}}, table, 0)["error"] == "bad_profile_id"
    assert F.profile_rmp({"loci": {"D3S1358": ["16", "17"]}}, table, 0)["error"] == "bad_profile"


def test_theta_raises_the_rmp_of_the_butler_profile_and_needs_a_source():
    profile, table = _butler()
    plain = F.profile_rmp(profile, table, 0)
    with_theta = F.profile_rmp(profile, table, "0.01", "NRC II theta for U.S. populations, as cited by the NIJ course (synthetic choice here)")
    assert Fraction(with_theta["random_match_probability"]["exact"]) > Fraction(plain["random_match_probability"]["exact"])
    assert with_theta["one_in"] < plain["one_in"] and F.NOTE_CONDITIONAL in with_theta["notes"]
    assert F.profile_rmp(profile, table, "0.01")["error"] == "missing_theta_source"


def test_a_one_in_too_long_to_show_is_too_big():
    tiny = "1/" + str(2 ** 250)
    table = _table({f"L{i}": {"a": tiny} for i in range(7)})
    profile = {"profile_id": "x", "loci": {f"L{i}": ["a", "a"] for i in range(7)}}
    assert F.profile_rmp(profile, table, 0)["error"] == "too_big"
    profile["loci"] = {f"L{i}": ["a", "a"] for i in range(5)}
    assert F.profile_rmp(profile, table, 0)["ok"] is True


def test_the_scientific_form_rounds_up():
    assert F._scientific(Fraction(1, 3)) == "3.334 x 10^-1" and F._scientific(Fraction(1, 100)) == "1 x 10^-2"
    assert F._scientific(Fraction(2, 3 * 10 ** 20)) == "6.667 x 10^-21"


def test_the_rmp_passes_to_match_probability_with_its_fallacy_notes():
    # synthetic population size: 300 million people who could be the source
    profile, table = _butler()
    out = F.profile_rmp(profile, table, 0)
    assert out["match_probability_input"] == out["random_match_probability"]["exact"] and F.NOTE_HANDOFF in out["notes"]
    expected = probability.match_probability(out["match_probability_input"], 300_000_000)
    assert expected["ok"] is True
    assert Fraction(expected["expected_other_matches"]["exact"]) == 300_000_000 * Fraction(out["random_match_probability"]["exact"])
    assert "A match shows that a person cannot be ruled out, not that the person is the source." in expected["notes"]
    tiny = "1/" + str(2 ** 250)
    small = F.profile_rmp({"profile_id": "x", "loci": {"L0": ["a", "a"]}}, _table({"L0": {"a": tiny}}), 0)
    assert small["ok"] is True and small["match_probability_input"] is None
    assert probability.match_probability(small["random_match_probability"]["exact"], 10)["ok"] is False
    assert probability.match_probability(Fraction(small["random_match_probability"]["exact"]), 10)["ok"] is False


def test_a_long_exact_text_goes_to_match_probability_as_a_fraction():
    # synthetic 24-locus table with 4-place frequencies and theta 1/100: the exact text passes the 400 characters parse_number reads
    loci = {f"L{i}": {"a": f"0.1{i * 37 % 1000:03d}", "b": f"0.2{i * 53 % 1000:03d}"} for i in range(24)}
    out = F.profile_rmp({"profile_id": "x", "loci": {k: ["a", "b"] for k in loci}}, _table(loci), "1/100", "synthetic")
    assert len(out["random_match_probability"]["exact"]) > 400 and out["match_probability_input"] is None
    assert probability.match_probability(out["random_match_probability"]["exact"], 10 ** 9)["ok"] is False
    expected = probability.match_probability(Fraction(out["random_match_probability"]["exact"]), 10 ** 9)
    assert expected["ok"] is True


def test_results_are_deterministic():
    profile, table = _butler()
    assert F.profile_rmp(profile, table, "1/100", "synthetic") == F.profile_rmp(profile, table, "1/100", "synthetic")


# ---------------------------------------------------------------- never raises

BAD = [None, True, False, [], {}, set(), {1: 2, "a": 3}, 1.5, float("nan"), float("inf"), Decimal("NaN"), "x", "nan", "inf", "", b"x",
       object(), 10 ** 5000, -10 ** 5000, -1, [[1, [2]]], {"low": [], "high": {}}, Fraction(1, 3 ** 4000), "1e999", "\u00b2", [{}], [None]]
MINIMUM = {"value": "1/100", "rule": "synthetic rule", "source": "synthetic"}
GOOD_TABLE = _table({"L": {"a": "1/10", "b": "1/20"}, "M": {"x": "1/3", "y": "1/4"}}, minimum_frequency=MINIMUM)
GOOD_PROFILE = {"profile_id": "P-1", "loci": {"L": ["a", "b"], "M": ["x", "x"]}}
VALID = {
    "genotype_frequency": ("L", "a", "b", GOOD_TABLE, "1/100", "synthetic"),
    "profile_rmp": (GOOD_PROFILE, GOOD_TABLE, "1/100", "synthetic"),
}
TEXT_OK = {("genotype_frequency", 5), ("profile_rmp", 3)}       # any non-blank text is a valid theta source


def _refused(out, where):
    assert type(out) is dict and out["ok"] is False and isinstance(out["error"], str), where


def test_public_functions_are_the_ones_fuzzed():
    import inspect
    public = sorted(n for n, f in inspect.getmembers(F, inspect.isfunction) if not n.startswith("_") and f.__module__ == F.__name__)
    assert public == sorted(VALID)


def test_valid_arguments_work():
    for name, args in VALID.items():
        assert getattr(F, name)(*args)["ok"] is True, name


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_position_is_a_refusal(name):
    args = VALID[name]
    for position in range(len(args)):
        for bad in BAD:
            if (name, position) in TEXT_OK and isinstance(bad, str) and bad.strip():
                continue
            trial = list(args)
            trial[position] = bad
            _refused(getattr(F, name)(*trial), (name, position, bad))


def _both(table=GOOD_TABLE, profile=GOOD_PROFILE):
    return [F.genotype_frequency("L", "a", "b", table, "1/100", "synthetic"), F.profile_rmp(profile, table, "1/100", "synthetic")]


@pytest.mark.parametrize("field", F.TABLE_FIELDS + F.OPTIONAL_TABLE_FIELDS)
def test_every_bad_value_in_every_table_field_is_a_refusal(field):
    for bad in BAD:
        if bad is None and field in F.OPTIONAL_TABLE_FIELDS:
            continue                                                     # None means "no minimum rule"
        if field in F.LABEL_FIELDS + ("source", "source_date") and isinstance(bad, str) and bad.strip():
            continue
        for out in _both({**GOOD_TABLE, field: bad}):
            _refused(out, (field, bad))
    if field in F.TABLE_FIELDS:
        for out in _both({k: v for k, v in GOOD_TABLE.items() if k != field}):
            _refused(out, ("missing", field))


@pytest.mark.parametrize("field", F.MINIMUM_FIELDS)
def test_every_bad_value_in_the_minimum_rule_is_a_refusal(field):
    for bad in BAD:
        if field != "value" and isinstance(bad, str) and bad.strip():
            continue
        for out in _both({**GOOD_TABLE, "minimum_frequency": {**MINIMUM, field: bad}}):
            _refused(out, (field, bad))
    for out in _both({**GOOD_TABLE, "minimum_frequency": {k: v for k, v in MINIMUM.items() if k != field}}):
        _refused(out, ("missing", field))


def test_every_bad_allele_table_and_frequency_is_a_refusal():
    for bad in BAD:
        for out in _both({**GOOD_TABLE, "loci": {**GOOD_TABLE["loci"], "L": bad}}):
            _refused(out, ("allele table", bad))
        for out in _both({**GOOD_TABLE, "loci": {**GOOD_TABLE["loci"], "L": {"a": bad, "b": "1/20"}}}):
            _refused(out, ("frequency", bad))
    for out in _both({**GOOD_TABLE, "loci": {**GOOD_TABLE["loci"], 1: {"a": "1/2"}}}):
        _refused(out, "mixed locus keys")
    for out in _both({**GOOD_TABLE, "loci": {**GOOD_TABLE["loci"], "L": {"a": "1/10", 2: "1/10"}}}):
        _refused(out, "mixed allele keys")


@pytest.mark.parametrize("field", F.PROFILE_FIELDS)
def test_every_bad_value_in_every_profile_field_is_a_refusal(field):
    for bad in BAD:
        if field == "profile_id" and isinstance(bad, str) and bad.strip():
            continue
        _refused(F.profile_rmp({**GOOD_PROFILE, field: bad}, GOOD_TABLE, "1/100", "synthetic"), (field, bad))
    _refused(F.profile_rmp({k: v for k, v in GOOD_PROFILE.items() if k != field}, GOOD_TABLE, "1/100", "synthetic"), ("missing", field))


def test_every_bad_allele_and_locus_entry_in_a_profile_is_a_refusal():
    for bad in BAD:
        for alleles in ([bad, "b"], ["a", bad], bad):
            _refused(F.profile_rmp({**GOOD_PROFILE, "loci": {"L": alleles}}, GOOD_TABLE, "1/100", "synthetic"), (alleles,))
    _refused(F.profile_rmp({**GOOD_PROFILE, "loci": {"L": ["a", "b"], 3: ["x", "x"]}}, GOOD_TABLE, "1/100", "synthetic"), "mixed keys")
    _refused(F.profile_rmp({**GOOD_PROFILE, 7: 8}, GOOD_TABLE, "1/100", "synthetic"), "extra mixed key")
