"""docs/court-fatigue.md says what core/court/fatigue.py does: functions, units, error codes, limits, sources and what it does not do."""
import inspect
import pathlib
import re

from core.court import fatigue as C

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-fatigue.md").read_text()
SRC = inspect.getsource(C)
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)


def test_no_jekyll_tags_and_no_dashes_or_curly_quotes():
    assert "{{" not in DOC and "{%" not in DOC
    for char in map(chr, (0x2013, 0x2014, 0x2018, 0x2019, 0x201C, 0x201D)):
        assert char not in DOC and char not in SRC, repr(char)


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["axial_stress", "bending_stress", "safety_factor", "basquin_life", "miner_damage", "endurance_check"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    literal = set(re.findall(r'"((?:bad|mixed|missing|unknown)_[a-z_]+|life_out_of_range)"', SRC))
    made = {f"bad_{k}" for k in ("force", "area", "moment", "section_modulus", "stress", "strength", "endurance_limit")}
    assert literal | made == set(C.ERRORS)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == set(C.ERRORS)


def test_choices_and_units_are_the_ones_in_the_code():
    for word in (*C.FORMS, *C.STATUSES, *C.POSITIONS):
        assert f"`{word}`" in DOC, word
    for kind in ("force", "area", "moment", "section_modulus", "stress"):
        for unit in C.UNITS[kind]:
            assert f"`{unit}`" in DOC, unit
    assert f"name `{C.UNITS['name']}`, version {C.UNITS['version']}" in DOC
    assert "page created 2016-02-01, updated 2025-08-18, read 2026-12-20" in DOC and C.UNITS["source_date"].startswith("page created 2016-02-01")


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (C.MAX_BLOCKS, C.MAX_VALUE_BITS, C.MAX_EXPONENT, C.MAX_LIFE_FACTOR, C.MAX_LOG10_CYCLES, C.MAX_SOURCE, C.MAX_NAME, C.PRECISION, C.PLACES,
            C.BOUND_PLACES) == (500, 256, 100, 1000, 40, 500, 60, 60, 40, 12)
    assert ("At most 500 load blocks, numbers of at most 256 bits, curve powers of at most 100, life factors of 1 to 1000, lives from 10^-40 "
            "to 10^40 cycles, sources of at most 500 characters and names of at most 60 characters. Lives with a fractional power use 60 "
            "significant digits.") in DOC
    for text in ("computed with 60 significant digits", "rounded outward to 40 decimal places", "decimals with 12 places rounded outward",
                 "|1/b| at most 100", "F from 1 to 1000"):
        assert text in DOC, text


def test_the_page_names_its_sources():
    for text in ("https://web.njit.edu/~sengupta/met%20301/cyclic_loading%20finite.pdf", "https://doi.org/10.3390/met11020204",
                 "https://doi.org/10.3390/ma14237335", "nist-guide-si-appendix-b9", "315,646", "0.4 + 0.2015"):
        assert text in DOC, text
    assert "Hectors and De Waele (2021)" in SRC


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It holds no material table", "does not do fracture mechanics", "It does not convert between SI and US customary units",
                 "It does not say that a part failed, why it failed or that fatigue caused anything", "a float is refused because it is not exact",
                 "Neither gives a single range for D at failure, so this module states none"):
        assert text in DOC, text
    assert C.NOTE_CAUSE.startswith("Under these assumptions the calculation gives the numbers above.")
