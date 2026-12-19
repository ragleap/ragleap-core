"""docs/court-ciphers.md says what core/court/ciphers.py does: functions, error codes, limits, defaults and what it does not do."""
import inspect
import pathlib
import re

from core.court import ciphers as C

DOC = (pathlib.Path(__file__).resolve().parent.parent / "docs" / "court-ciphers.md").read_text()
SRC = inspect.getsource(C)
PUBLIC = sorted(n for n, f in inspect.getmembers(C, inspect.isfunction) if not n.startswith("_") and f.__module__ == C.__name__)
CODES = ["bad_text", "too_big", "bad_alphabet", "too_few_letters", "bad_reference_table", "bad_threshold", "bad_min_letters", "bad_shift",
         "bad_direction", "bad_key", "bad_encoding", "bad_value", "bad_scheme", "bad_data", "bad_kind", "bad_expected"]


def test_no_jekyll_tags():
    assert "{{" not in DOC and "{%" not in DOC


def test_every_function_has_its_own_heading():
    assert PUBLIC == sorted(["caesar", "caesar_shifts", "check_digit", "checksum", "check_encoding", "classify", "columnar_transposition", "letter_profile", "vigenere"])
    headings = [h[3:].strip() for h in DOC.splitlines() if h.startswith("## ")]
    for name in PUBLIC:
        assert name in headings, name


def test_error_codes_match_in_both_directions():
    in_source = set(re.findall(r'_fail\("([a-z0-9_]+)"', SRC))
    assert in_source == set(CODES)
    section = DOC.split("## Error codes", 1)[1]
    assert set(re.findall(r"`([a-z0-9_]+)`", section)) == in_source


def test_readings_reasons_and_choices_are_the_ones_in_the_code():
    for word in (*C.READINGS, *C.DIRECTIONS, *C.ENCODINGS, *C.SCHEMES, *C.KINDS):
        assert f"`{word}`" in DOC, word
    for reason in ("length_not_a_multiple_of_4", "bad_padding", "character_outside_alphabet", "odd_length", "does_not_decode"):
        assert f"`{reason}`" in DOC and f'"{reason}"' in SRC, reason


def test_the_numbers_in_the_page_are_the_numbers_in_the_code():
    assert (C.MAX_TEXT, C.MAX_KEY, C.MAX_ALPHABET, C.MIN_REPEAT, C.MAX_REPEAT, C.MAX_REPEATS, C.MAX_POSITIONS, C.MAX_DIGITS, C.MIN_LETTERS, C.PRECISION, C.MAX_IBAN_BBAN, C.MAX_BYTES) == (
        100000, 100, 64, 3, 5, 100, 50, 64, 300, 60, 30, 1000000)
    assert ("At most 100000 characters of text, keys of at most 100 letters, alphabets of 2 to 64 characters, repeated runs of 3 to 5 letters with "
            "at most 100 repeats and 50 positions each shown, Luhn numbers of at most 64 digits, IBANs of at most 34 characters, and at most 1000000 bytes for `checksum` (text is measured after UTF-8 encoding). `classify` needs 300 letters unless told otherwise.") in DOC
    assert (C.DEFAULT_LANGUAGE_IC_FLOOR, C.DEFAULT_RANDOM_IC_CEILING, C.DEFAULT_MAX_DISTANCE) == ("0.055", "0.047", "0.5")
    for text in ("language floor (0.055 unless given)", "random ceiling (0.047 unless given)", "`max_distance` (0.5 unless given)", "At least 300 letters are needed", "`chance_distance`",
                 "computed with 60 digits", "supplied shift of 0 to 25", "each of Caesar's 26 shifts", "repeated runs of 3 to 5 letters"):
        assert text in DOC, text


def test_the_page_says_what_it_does_not_do():
    assert "library only, nothing calls it yet" in DOC and "It is off by default" in DOC
    for text in ("It does not break modern encryption.", "It does not guess keys or passwords", "It does not reach any system.", "It does not hash",
                 "It does not name an author, a cause or a match", "a float is refused because it is not exact",
                 "not values from a published source", "the latest table is never substituted"):
        assert text in DOC, text
    assert C.NOTE_READING == "A reading holds under these assumptions and thresholds only. It does not name an author, a cause or a match."
