"""core/court/profile_frequency.py: genotype frequency and random match probability of a given profile, checked against published examples.

Published sources (each read on 2026-12-20):
- AALBERS: Aalbers and Gettings, "Revisiting guidance on population sampling for highly polymorphic STR loci", Forensic Sci. Int. Genet. 80
  (2026) 103336, doi 10.1016/j.fsigen.2025.103336 (open access, Europe PMC PMC12382342). Table 4 gives NRC II equations 4.1 and 4.10 with
  theta = 0.01 for p = 1% and 10% (heterozygotes with a second allele at 5%), to 4 places; the text gives 0.006 for theta = 0.03 and p = 1%.
- BUTLER: J.M. Butler, "NJSP 2006 Training Workshop" statistics slides (NIST, 2006-12-05), slides 6, 10 and 12: the D3S1358 16,17 example,
  the 13-locus U.S. Caucasian profile (1 in 837 trillion) and the 5/2N minimum for N = 302.
  https://archive.gfjc.fiu.edu/workshops/resources/literature/Stats/Misc/NJSP2006_Statistics.pdf
- NIJ: "Coincidence Approach", NIJ course Population Genetics and Statistics for Forensic Analysts (created 2023-07-17, archived).
  https://nij.ojp.gov/nij-hosted-online-training-courses/population-genetics-and-statistics-forensic-analysts/statistics/frequentist-approach/coincidence-approach
Every published figure was printed from rounded steps, so each test rounds the exact result to the printed places before comparing.
"""
from fractions import Fraction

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
    rule = {"value": "5/604", "rule": "5/2N with N = 302", "source": "Butler, NJSP 2006 slides, slide 12 (NRC II 5/2N rule)"}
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
    with_zero_and_rule = _table({"L": {"a": "1/10", "z": "0"}}, minimum_frequency={"value": "1/100", "rule": "synthetic", "source": "synthetic"})
    assert F.genotype_frequency("L", "z", "a", with_zero_and_rule, 0)["frequencies_used"][0]["raised_to_minimum"] is True
