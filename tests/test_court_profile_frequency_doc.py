"""docs/court-profile-frequency.md says what core/court/profile_frequency.py does: functions, error codes, limits and what it does not do."""
import inspect
import pathlib
import re
from fractions import Fraction

from core.court import forensics, probability
from core.court import profile_frequency as F

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-profile-frequency.md").read_text()
SRC = inspect.getsource(F)
PUBLIC = sorted(n for n, f in inspect.getmembers(F, inspect.isfunction) if not n.startswith("_") and f.__module__ == F.__name__)
CODES = ["bad_table", "bad_table_label", "missing_source", "missing_source_date", "bad_minimum_frequency", "bad_loci", "bad_locus_table", "bad_frequency",
         "frequencies_sum_above_one", "too_big", "bad_theta", "missing_theta_source", "bad_locus", "locus_not_in_table", "bad_allele", "allele_not_in_table",
         "zero_frequency", "genotype_frequency_above_one", "bad_profile", "bad_profile_id", "bad_profile_loci", "bad_alleles", "mixture_refused", "single_allele_at_locus"]


def test_no_jekyll_tags_and_ascii_only():
    assert "{{" not in DOC and "{%" not in DOC
    assert DOC.isascii() and SRC.isascii()


def test_every_function_has_its_own_heading():
    assert PUBLIC == ["genotype_frequency", "profile_rmp"]
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name
    for heading in ("What it does not do", "The prosecutor's fallacy", "Limits", "Error codes", "Sources"):
        assert heading in headings, heading


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_the_formulas_in_the_page_are_the_formulas_in_the_code():
    for formula in F.FORMULAS.values():
        assert f"`{formula.rsplit(' (', 1)[0]}`" in DOC, formula
    for field in F.TABLE_FIELDS + F.OPTIONAL_TABLE_FIELDS + F.PROFILE_FIELDS:
        assert f"`{field}`" in DOC, field
    assert "`match_probability_input`" in DOC and "probability.match_probability(input, population)" in DOC and "below its floor of 1e-80" in DOC and "Fraction(result[" in DOC
    assert F.NOTE_MIXTURE in DOC and "rounded down to a whole number" in DOC and "cut down, not rounded" in DOC


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (F.MAX_LOCI, F.MAX_ALLELES, F.MAX_LABEL, F.MAX_SOURCE, F.MAX_ONE_IN_BITS, F.SHORT_DIGITS, F.SCIENTIFIC_DIGITS) == (100, 200, 100, 500, 3000, 3, 4)
    assert forensics.MAX_NUMBER_TEXT == 400 and probability.MIN_P == Fraction(1, 10 ** 80)
    assert (str(F.MAX_THETA), str(F.SUM_TOLERANCE)) == ("1/4", "1/100")
    assert ("At most 100 loci in a table or a profile, at most 200 alleles at a locus, labels of at most 100 characters and sources of at most 500. "
            "Numbers are limited to 256 bits in their numerator and denominator. Theta is from 0 to 1/4. A \"1 in N\" with more than 3000 bits is "
            "refused as `too_big`.") in DOC
    assert "1 plus 1/100" in DOC and "keeps 3 significant digits" in DOC and "4-digit scientific form" in DOC and "scientific form of the probability is rounded up" in DOC


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It never calls genotypes from raw data", "single-source profiles only", "Profile ids are opaque labels and it never names a person",
                 "a float is refused because it is not exact", "This module does not compute them.", "this module never picks one",
                 "1 minus it is not the chance that the person tested is the source", "HTTP 403"):
        assert text in DOC, text
