"""Known-answer tests for core/court/ciphers.py.

Published examples: the Caesar, Vigenere and columnar transposition examples on the English Wikipedia pages for those ciphers, the classic
ATTACKATDAWN / LEMON Vigenere textbook example, the RFC 4648 section 10 test vectors, the Luhn example 79927398713 and the ISBN examples
0-306-40615-2 and 978-0-306-40615-7, the IBAN example GB82 WEST 1234 5698 7654 32 from the Wikipedia IBAN article,
the EAN-13 example 4006381333931 and the UPC-A example 036000291452 from the Wikipedia EAN and UPC articles,
the ISSN examples 0317-8471 and 1050-124X from issn.org and 0378-5955 from the Wikipedia ISSN article,
the VIN sample in 49 CFR 565.15 Table VI (1G4AH59H45G118341) and the VIN 1M8GDM9AXKP042788 from the Wikipedia VIN article,
and the CRC-32 check value 0xCBF43926 for "123456789" from the RevEng CRC catalogue. The Gettysburg Address (Bliss copy, public domain, text from abrahamlincolnonline.org) is a published
text; the ciphertexts made from it in these tests are synthetic. Tests marked "synthetic" use hand-made inputs.
"""
import base64
from decimal import Decimal
from fractions import Fraction

import pytest

from core.court import ciphers as C

TABLE = ("english-letter-counts", "1")
GETTYSBURG = (
    'Four score and seven years ago our fathers brought forth on this continent, a new nation, conceived in Liberty, and '
    'dedicated to the proposition that all men are created equal. Now we are engaged in a great civil war, testing whether '
    'that nation, or any nation so conceived and so dedicated, can long endure. We are met on a great battle-field of that '
    'war. We have come to dedicate a portion of that field, as a final resting place for those who here gave their lives that'
    ' that nation might live. It is altogether fitting and proper that we should do this. But, in a larger sense, we can not '
    'dedicate -- we can not consecrate -- we can not hallow -- this ground. The brave men, living and dead, who struggled '
    'here, have consecrated it, far above our poor power to add or detract. The world will little note, nor long remember '
    'what we say here, but it can never forget what they did here. It is for us the living, rather, to be dedicated here to '
    'the unfinished work which they who fought here have thus far so nobly advanced. It is rather for us to be here dedicated'
    ' to the great task remaining before us -- that from these honored dead we take increased devotion to that cause for '
    'which they gave the last full measure of devotion -- that we here highly resolve that these dead shall not have died in '
    'vain -- that this nation, under God, shall have a new birth of freedom -- and that government of the people, by the '
    'people, for the people, shall not perish from the earth.'
)


# ---------------------------------------------------------------- published known answers

def test_vigenere_textbook_example():
    assert C.vigenere("ATTACKATDAWN", "LEMON")["text"] == "LXFOPVEFRNHR"
    assert C.vigenere("LXFOPVEFRNHR", "LEMON", "decode")["text"] == "ATTACKATDAWN"


def test_vigenere_wikipedia_example_keeps_case_and_spaces_without_using_the_key():
    out = C.vigenere("attacking tonight", "oculorhinolaryngology")
    assert out["ok"] and out["text"] == "ovnlqbpvt hznzeuz" and out["key_length"] == 21
    assert C.vigenere("ovnlqbpvt hznzeuz", "OCULORHINOLARYNGOLOGY", "decode")["text"] == "attacking tonight"


def test_caesar_wikipedia_example_left_shift_of_3_is_right_shift_of_23():
    plain, cipher = "THE QUICK BROWN FOX JUMPS OVER THE LAZY DOG", "QEB NRFZH YOLTK CLU GRJMP LSBO QEB IXWV ALD"
    assert C.caesar(plain, 23)["text"] == cipher
    assert C.caesar(cipher, 3)["text"] == plain
    assert C.caesar(cipher, 23, "decode")["text"] == plain


def test_columnar_transposition_wikipedia_example_without_padding():
    out = C.columnar_transposition("WEAREDISCOVEREDFLEEATONCE", "ZEBRAS")
    assert out["text"] == "EVLNACDTESEAROFODEECWIREE"
    assert out["column_order"] == [5, 3, 2, 4, 6, 1]
    assert C.columnar_transposition("EVLNACDTESEAROFODEECWIREE", "zebras", "decode")["text"] == "WEAREDISCOVEREDFLEEATONCE"


@pytest.mark.parametrize("plain,b64,b16", [
    ("", "", ""), ("f", "Zg==", "66"), ("fo", "Zm8=", "666F"), ("foo", "Zm9v", "666F6F"),
    ("foob", "Zm9vYg==", "666F6F62"), ("fooba", "Zm9vYmE=", "666F6F6261"), ("foobar", "Zm9vYmFy", "666F6F626172"),
])
def test_rfc4648_vectors(plain, b64, b16):
    for text, encoding in ((b64, "base64"), (b16, "hex"), (b16.lower(), "hex")):
        out = C.check_encoding(text, encoding)
        assert out["ok"] and out["valid"] and out["reason"] is None
        assert out["decoded_text"] == plain and out["decoded_bytes"] == len(plain) and out["decodes_as_utf8"]


def test_luhn_published_example():
    out = C.check_digit("79927398713", "luhn")
    assert out["valid"] and out["check_digit_expected"] == "3" and out["weighted_sum_without_check_digit"] == 67
    wrong = C.check_digit("79927398710", "luhn")
    assert wrong["ok"] and not wrong["valid"] and wrong["check_digit_given"] == "0" and wrong["check_digit_expected"] == "3"


def test_isbn_published_examples():
    ten = C.check_digit("0-306-40615-2", "isbn10")
    assert ten["valid"] and ten["digits"] == "0306406152" and ten["weighted_sum_without_check_digit"] == 130
    thirteen = C.check_digit("978-0-306-40615-7", "isbn13")
    assert thirteen["valid"] and thirteen["weighted_sum_without_check_digit"] == 93
    assert not C.check_digit("0-306-40615-3", "isbn10")["valid"]
    assert C.check_digit("978 0 306 40615 6", "isbn13")["check_digit_expected"] == "7"


def test_isbn10_check_digit_x():
    # synthetic: 0-8044-2957 needs a remainder of 10, written X
    assert C.check_digit("0-8044-2957-X", "isbn10")["valid"]
    assert C.check_digit("080442957x", "isbn10")["check_digit_given"] == "X"
    assert C.check_digit("0-8044-2957-1", "isbn10")["check_digit_expected"] == "X"


LUHN_KEYS = set(C.check_digit("79927398713", "luhn"))


def test_iban_published_example():
    # published: GB82 WEST 1234 5698 7654 32 from the Wikipedia IBAN article (rearranged number 3214282912345698765432161182, mod 97 = 1)
    out = C.check_digit("GB82 WEST 1234 5698 7654 32", "iban")
    assert out["ok"] and out["valid"] and out["digits"] == "GB82WEST12345698765432"
    assert out["check_digit_given"] == "82" and out["check_digit_expected"] == "82" and set(out) == LUHN_KEYS
    assert int("3214282912345698765432161182") % 97 == 1
    assert C.check_digit("gb82-west-1234-5698-7654-32", "iban")["valid"]
    wrong = C.check_digit("GB82 WEST 1234 5698 7654 33", "iban")
    assert wrong["ok"] and not wrong["valid"] and wrong["check_digit_given"] == "82"
    assert any("not checked" in n for n in out["notes"])


@pytest.mark.parametrize("bban,expected,other", [("WEST00000009", "98", "01"), ("WEST00000027", "97", "00"), ("WEST00000088", "02", "99")])
def test_iban_check_digits_00_01_99_pass_the_remainder_rule(bban, expected, other):
    # synthetic: the other pair also leaves remainder 1 mod 97; the standard is silent on it, so it passes and the usual pair is shown
    assert C.check_digit("GB" + expected + bban, "iban")["valid"]
    out = C.check_digit("GB" + other + bban, "iban")
    assert out["ok"] and out["valid"] and out["check_digit_given"] == other and out["check_digit_expected"] == expected
    assert not C.check_digit("GB" + f"{(int(other) + 1) % 100:02d}" + bban, "iban")["valid"]


@pytest.mark.parametrize("value", ["GB82", "12WEST1234", "GB8AWEST1", "G182WEST", "GB82WEST!", "GB82" + "1" * 31, "GB82WEST١٢٣", "GB82ſEST1", "ĞB82WEST1"])
def test_iban_bad_shape(value):
    assert C.check_digit(value, "iban") == {"ok": False, "error": "bad_value"}


def test_longest_iban_is_accepted():
    assert C.check_digit("GB00" + "1" * C.MAX_IBAN_BBAN, "iban")["ok"]


def test_ean13_published_example():
    # published: 4006381333931 from the Wikipedia EAN article (products 4, 0, 0, 18, 3, 24, 1, 9, 3, 9, 9, 9, sum 89)
    out = C.check_digit("4006381333931", "ean13")
    assert out["valid"] and out["weighted_sum_without_check_digit"] == 89 and out["check_digit_expected"] == "1" and set(out) == LUHN_KEYS
    assert not C.check_digit("4006381333932", "ean13")["valid"]
    assert any("GS1" in n for n in out["notes"])


def test_upca_published_example():
    # published: 036000291452 from the Wikipedia UPC article (14 * 3 + 16 = 58, check digit 10 - 8 = 2)
    out = C.check_digit("0 36000 29145 2", "upca")
    assert out["valid"] and out["weighted_sum_without_check_digit"] == 58 and out["digits"] == "036000291452"
    assert C.check_digit("036000291450", "upca")["check_digit_expected"] == "2"


def test_a_upca_with_a_leading_zero_is_the_same_ean13():
    # synthetic: GS1 weights count from the right, so a leading 0 does not change the check digit
    assert C.check_digit("0036000291452", "ean13")["valid"] and C.check_digit("0036000291452", "ean13")["weighted_sum_without_check_digit"] == 58


@pytest.mark.parametrize("value,scheme", [("400638133393", "ean13"), ("40063813339311", "ean13"), ("400638133393X", "ean13"), ("03600029145", "upca"),
                                          ("03600029145٢", "upca"), ("4006381333931", "upca")])
def test_gs1_bad_shape(value, scheme):
    assert C.check_digit(value, scheme) == {"ok": False, "error": "bad_value"}


def test_issn_published_examples():
    # published: 0317-8471 and 1050-124X from issn.org ("What is an ISSN?"), 0378-5955 (weighted sum 160) from the Wikipedia ISSN article
    out = C.check_digit("0317-8471", "issn")
    assert out["valid"] and out["digits"] == "03178471" and out["check_digit_expected"] == "1" and set(out) == LUHN_KEYS
    assert C.check_digit("0378-5955", "issn")["weighted_sum_without_check_digit"] == 160
    x = C.check_digit("1050-124X", "issn")
    assert x["valid"] and x["check_digit_expected"] == "X"
    assert C.check_digit("1050-124x", "issn")["check_digit_given"] == "X"
    assert not C.check_digit("0317-8472", "issn")["valid"] and C.check_digit("1050-1240", "issn")["check_digit_expected"] == "X"


@pytest.mark.parametrize("value", ["0317-847", "0317-84711", "X317-8471", "0317-847Y", "0317-847١"])
def test_issn_bad_shape(value):
    assert C.check_digit(value, "issn") == {"ok": False, "error": "bad_value"}


def test_vin_published_examples():
    # published: the 49 CFR 565.15 Table VI sample 1G4AH59H?5G118341 (sum 411, check digit 4) and 1M8GDM9AXKP042788 from the Wikipedia VIN article (sum 351)
    cfr = C.check_digit("1G4AH59H45G118341", "vin")
    assert cfr["valid"] and cfr["weighted_sum_without_check_digit"] == 411 and cfr["check_digit_expected"] == "4" and set(cfr) == LUHN_KEYS
    wiki = C.check_digit("1M8GDM9AXKP042788", "vin")
    assert wiki["valid"] and wiki["weighted_sum_without_check_digit"] == 351 and wiki["check_digit_expected"] == "X"
    assert C.check_digit("1m8gdm9axkp042788", "vin")["valid"]
    assert any("North American" in n for n in wiki["notes"])


def test_vin_wrong_or_non_digit_position_9_is_a_fact_not_a_refusal():
    # synthetic: a changed check digit, and a letter in position 9 as some non North American VINs have
    for value in ("1M8GDM9A1KP042788", "1M8GDM9AZKP042788"):
        out = C.check_digit(value, "vin")
        assert out["ok"] and not out["valid"] and out["check_digit_expected"] == "X"


@pytest.mark.parametrize("value", ["1M8GDM9AXKP04278", "1M8GDM9AXKP0427888", "1M8GDM9AXKP04278I", "OM8GDM9AXKP042788", "1M8GDM9AXKP04278Q",
                                   "1M8GDM9AXKP04278٨", "1M8GDM9AXKP04278!", "1M8GDM9AXKP04278ſ"])
def test_vin_bad_shape(value):
    assert C.check_digit(value, "vin") == {"ok": False, "error": "bad_value"}


def test_crc32_published_check_value():
    # published: CRC-32/ISO-HDLC check value 0xCBF43926 for "123456789" in the RevEng CRC catalogue
    out = C.checksum("123456789", "crc32")
    assert out == {**out, "ok": True, "kind": "crc32", "bytes": 9, "value": "cbf43926", "expected": None, "matches": None}
    assert C.checksum(b"123456789", "crc32", "CBF43926")["matches"] is True
    assert C.checksum(bytearray(b"123456789"), "crc32", "cbf43926")["matches"] is True
    miss = C.checksum("123456780", "crc32", "cbf43926")
    assert miss["ok"] and miss["matches"] is False and miss["expected"] == "cbf43926"
    assert any("not a cryptographic hash" in n for n in out["notes"])


def test_crc32_text_is_utf8_and_empty_data_is_zero():
    # synthetic: text is read as UTF-8, and the CRC-32 of nothing is 0
    assert C.checksum("é", "crc32")["value"] == C.checksum("é".encode(), "crc32")["value"] and C.checksum("é", "crc32")["bytes"] == 2
    assert C.checksum("", "crc32")["value"] == "00000000" and C.checksum(b"", "crc32", "00000000")["matches"]


@pytest.mark.parametrize("data,kind,expected,code", [
    ("\ud800", "crc32", None, "bad_data"), (None, "crc32", None, "bad_data"), (123, "crc32", None, "bad_data"), (memoryview(b"x"), "crc32", None, "bad_data"),
    ("x", "md5", None, "bad_kind"), ("x", ["crc32"], None, "bad_kind"), ("x", "crc32", "cbf4392", "bad_expected"), ("x", "crc32", "0xcbf439", "bad_expected"),
    ("x", "crc32", "cbf4_926", "bad_expected"), ("x", "crc32", " cbf4392", "bad_expected"), ("x", "crc32", 0xCBF43926, "bad_expected"),
    ("x", "crc32", "cbf4392٦", "bad_expected"),
    ("x" * (C.MAX_BYTES + 1), "crc32", None, "too_big"), (b"x" * (C.MAX_BYTES + 1), "crc32", None, "too_big"), ("é" * (C.MAX_BYTES // 2 + 1), "crc32", None, "too_big"),
])
def test_checksum_refusals(data, kind, expected, code):
    assert C.checksum(data, kind, expected) == {"ok": False, "error": code}


def test_largest_checksum_input_is_accepted():
    assert C.checksum(b"\0" * C.MAX_BYTES, "crc32")["bytes"] == C.MAX_BYTES


# ---------------------------------------------------------------- the Gettysburg Address and synthetic ciphertexts made from it

def test_plain_text_reads_as_plain_or_transposition():
    out = C.classify(GETTYSBURG, *TABLE)
    assert out["ok"] and out["consistent_with"] == "plain_or_transposition"
    assert out["reading"].startswith("Under these assumptions the letter counts are consistent with")
    assert out["evidence"]["letters"] == 1149
    assert out["evidence"]["index_of_coincidence"] == {"exact": "48119/659526", "decimal": "0.072959974285"}
    assert out["reference"]["source"] == "https://norvig.com/mayzner.html"
    assert out["thresholds"]["min_letters"] == 300 and out["thresholds"]["language_ic_floor"]["exact"] == "11/200"


def test_transposition_keeps_the_reading_and_the_counts():
    moved = C.columnar_transposition(GETTYSBURG, "LINCOLN")["text"]
    assert sorted(moved) == sorted(GETTYSBURG)
    a, b = C.classify(GETTYSBURG, *TABLE), C.classify(moved, *TABLE)
    assert b["consistent_with"] == "plain_or_transposition" and a["evidence"] == b["evidence"]
    assert C.columnar_transposition(moved, "LINCOLN", "decode")["text"] == GETTYSBURG


def test_caesar_shift_reads_as_simple_substitution_and_the_ranking_finds_it():
    shifted = C.caesar(GETTYSBURG, 3)["text"]
    out = C.classify(shifted, *TABLE)
    assert out["consistent_with"] == "simple_substitution"
    assert "simple substitution cipher" in out["reading"]
    ranking = C.caesar_shifts(shifted, *TABLE)
    assert ranking["ok"] and len(ranking["ranking"]) == 26 and ranking["ranking"][0]["shift"] == 3
    assert C.caesar(shifted, ranking["ranking"][0]["shift"], "decode")["text"] == GETTYSBURG


def test_mixed_alphabet_substitution_reads_as_simple_substitution():
    key = "QWERTYUIOPASDFGHJKLZXCVBNM"
    table = str.maketrans(C.ENGLISH + C.ENGLISH.lower(), key + key.lower())
    out = C.classify(GETTYSBURG.translate(table), *TABLE)
    assert out["consistent_with"] == "simple_substitution"


@pytest.mark.parametrize("key", ["LEMON", "KEY", "LINCOLN"])
def test_vigenere_reads_as_polyalphabetic(key):
    cipher = C.vigenere(GETTYSBURG, key)["text"]
    assert C.classify(cipher, *TABLE)["consistent_with"] == "polyalphabetic_or_random"
    assert C.vigenere(cipher, key, "decode")["text"] == GETTYSBURG


def test_kasiski_repeats_in_a_vigenere_text():
    # synthetic: a repeated plain phrase under a 5-letter key repeats in the ciphertext at a multiple of 5
    cipher = C.vigenere("THEMANANDTHEWOMANSAW" * 2, "LEMON")["text"]
    rows = {r["letters"]: r for r in C.letter_profile(cipher)["repeats"]}
    long_ones = [r for r in rows.values() if len(r["letters"]) == 5]
    assert long_ones and all(r["spacing_gcd"] == 20 for r in long_ones)


# ---------------------------------------------------------------- letter_profile, synthetic

def test_index_of_coincidence_and_entropy_of_small_texts():
    out = C.letter_profile("aa bb!")
    assert out["letters"] == 4 and out["characters"] == 6
    assert out["index_of_coincidence"] == {"exact": "1/3", "decimal": "0.333333333333"}
    assert out["entropy_bits_per_letter"] == "1"
    assert out["counts"]["A"] == 2 and out["counts"]["Z"] == 0
    assert C.letter_profile("AAAA")["entropy_bits_per_letter"] == "0"
    assert C.letter_profile("AAAA")["index_of_coincidence"]["exact"] == "1"
    uniform = C.letter_profile(C.ENGLISH)
    assert uniform["index_of_coincidence"]["exact"] == "0" and uniform["entropy_bits_per_letter"] == "4.70043971814"
    assert uniform["maximum_entropy_bits_per_letter"] == "4.70043971814"
    assert uniform["uniform_index_of_coincidence"]["exact"] == "1/26"


def test_custom_alphabet_and_upper_casing():
    out = C.letter_profile("0110 1001", "01")
    assert out["counts"] == {"0": 4, "1": 4} and Fraction(out["index_of_coincidence"]["exact"]) == Fraction(24, 56)
    assert C.letter_profile("straße", "ABCDEFGHIJKLMNOPQRSTUVWXYZ")["letters"] == 7


def test_repeat_positions_and_spacings():
    out = C.letter_profile("ABCXXABCYYABC")
    row = next(r for r in out["repeats"] if r["letters"] == "ABC")
    assert row == {"letters": "ABC", "occurrences": 3, "positions": [1, 6, 11], "spacings": [5, 5], "spacing_gcd": 5, "positions_truncated": False}
    assert not out["repeats_truncated"]


# ---------------------------------------------------------------- classify outcomes and thresholds, synthetic

def test_random_letters_and_other_outcomes():
    lcg, letters = 12345, []
    for _ in range(2000):
        lcg = (lcg * 1103515245 + 12345) % 2 ** 31
        letters.append(C.ENGLISH[(lcg >> 16) % 26])
    assert C.classify("".join(letters), *TABLE)["consistent_with"] == "polyalphabetic_or_random"
    assert C.classify("QZ" * 150, *TABLE)["consistent_with"] == "none_of_these"
    between = C.classify(GETTYSBURG, *TABLE, language_ic_floor="0.08", random_ic_ceiling="0.07")
    assert between["consistent_with"] == "between_thresholds" and "no reading is given" in between["reading"]


def test_every_300_letter_window_of_the_address_gets_the_expected_reading():
    # the published text in windows of the default minimum, plain and with synthetic Caesar and Vigenere encryptions
    letters = "".join(c for c in GETTYSBURG.upper() if "A" <= c <= "Z")
    for start in range(0, len(letters) - C.MIN_LETTERS + 1, 25):
        window = letters[start:start + C.MIN_LETTERS]
        plain = C.classify(window, *TABLE)
        assert plain["consistent_with"] == "plain_or_transposition", start
        assert Fraction(plain["evidence"]["chance_distance"]["exact"]) == Fraction(25, C.MIN_LETTERS)
        assert C.classify(C.caesar(window, 3)["text"], *TABLE)["consistent_with"] == "simple_substitution", start
        assert C.classify(C.vigenere(window, "LEMON")["text"], *TABLE)["consistent_with"] == "polyalphabetic_or_random", start


def test_classify_needs_enough_letters():
    assert C.classify("HELLO", *TABLE) == {"ok": False, "error": "too_few_letters", "letters": 5, "needed": 300}
    assert C.classify("HELLO THERE", *TABLE, min_letters=10)["ok"]


@pytest.mark.parametrize("kwargs", [
    {"language_ic_floor": 0.055}, {"language_ic_floor": "1"}, {"random_ic_ceiling": "0"}, {"random_ic_ceiling": "0.06"},
    {"max_distance": "0"}, {"max_distance": "x"}, {"max_distance": 0.25},
])
def test_bad_thresholds_and_floats_are_refused(kwargs):
    assert C.classify(GETTYSBURG, *TABLE, **kwargs) == {"ok": False, "error": "bad_threshold"}


@pytest.mark.parametrize("value", ["1", 1.5, "100001", "x", True])
def test_bad_min_letters(value):
    assert C.classify(GETTYSBURG, *TABLE, min_letters=value) == {"ok": False, "error": "bad_min_letters"}


@pytest.mark.parametrize("table", [("english-letter-counts", "2"), ("si-prefix-scale", "1"), ("nope", "1"), (None, "1")])
def test_unknown_or_unsuitable_reference_table(table):
    assert C.classify(GETTYSBURG, *table) == {"ok": False, "error": "bad_reference_table"}
    assert C.caesar_shifts(GETTYSBURG, *table) == {"ok": False, "error": "bad_reference_table"}


# ---------------------------------------------------------------- refusals and limits

def test_text_refusals_and_size_limit():
    big = "A" * (C.MAX_TEXT + 1)
    calls = [lambda t: C.letter_profile(t), lambda t: C.classify(t, *TABLE), lambda t: C.caesar(t, 1), lambda t: C.caesar_shifts(t, *TABLE),
             lambda t: C.vigenere(t, "A"), lambda t: C.columnar_transposition(t, "AB"), lambda t: C.check_encoding(t, "hex")]
    for call in calls:
        assert call(None) == {"ok": False, "error": "bad_text"}
        assert call(b"ABC") == {"ok": False, "error": "bad_text"}
        assert call(big) == {"ok": False, "error": "too_big"}
    assert C.letter_profile("A" * C.MAX_TEXT)["ok"]


def test_too_few_letters():
    assert C.letter_profile("A 1 2") == {"ok": False, "error": "too_few_letters"}
    assert C.caesar_shifts("123", *TABLE) == {"ok": False, "error": "too_few_letters"}


@pytest.mark.parametrize("alphabet", ["A", "AA", "ab", "A B", 5, "X" * 65, ""])
def test_bad_alphabet(alphabet):
    assert C.letter_profile("AAAA", alphabet) == {"ok": False, "error": "bad_alphabet"}


@pytest.mark.parametrize("shift", [-1, 26, "3.5", 3.0, True, None, "x"])
def test_bad_shift(shift):
    assert C.caesar("ABC", shift) == {"ok": False, "error": "bad_shift"}


def test_shift_given_as_text_and_zero():
    assert C.caesar("abc", "25")["text"] == "zab" and C.caesar("abc", 0)["text"] == "abc"


@pytest.mark.parametrize("key", ["", "LEM ON", "KEY1", "É", None, "A" * (C.MAX_KEY + 1)])
def test_bad_key(key):
    assert C.vigenere("ABC", key) == {"ok": False, "error": "bad_key"}
    assert C.columnar_transposition("ABC", key) == {"ok": False, "error": "bad_key"}


def test_longest_key_is_accepted():
    assert C.vigenere("ABC", "A" * C.MAX_KEY)["ok"] and C.columnar_transposition("ABC", "B" * C.MAX_KEY)["text"] == "ABC"


@pytest.mark.parametrize("call", [lambda: C.caesar("A", 1, "up"), lambda: C.vigenere("A", "B", "Decode"), lambda: C.columnar_transposition("A", "B", None)])
def test_bad_direction(call):
    assert call() == {"ok": False, "error": "bad_direction"}


def test_bad_encoding_and_scheme():
    assert C.check_encoding("AA", "base32") == {"ok": False, "error": "bad_encoding"}
    assert C.check_digit("79927398713", "mod97") == {"ok": False, "error": "bad_scheme"}


@pytest.mark.parametrize("value,scheme", [
    ("7", "luhn"), ("7992-73a", "luhn"), ("1" * (C.MAX_DIGITS + 1), "luhn"), ("²¹", "luhn"), (79927398713, "luhn"), (None, "isbn10"),
    ("030640615", "isbn10"), ("X306406152", "isbn10"), ("97803064061577", "isbn13"), ("978030640615X", "isbn13"), ("1" * (C.MAX_DIGITS * 2 + 1), "luhn"),
])
def test_bad_value(value, scheme):
    assert C.check_digit(value, scheme) == {"ok": False, "error": "bad_value"}


def test_longest_luhn_number_is_accepted():
    assert C.check_digit("0" * C.MAX_DIGITS, "luhn")["valid"]


@pytest.mark.parametrize("text,encoding,reason", [
    ("Zg=", "base64", "length_not_a_multiple_of_4"), ("Z===", "base64", "bad_padding"), ("Zg=A", "base64", "bad_padding"),
    ("Zm9v!A==", "base64", "character_outside_alphabet"), ("Zm9v YmFy", "base64", "length_not_a_multiple_of_4"),
    ("abc", "hex", "odd_length"), ("zz", "hex", "character_outside_alphabet"), ("66 6F", "hex", "odd_length"),
])
def test_invalid_encodings_are_facts_not_errors(text, encoding, reason):
    out = C.check_encoding(text, encoding)
    assert out["ok"] and not out["valid"] and out["reason"] == reason and out["decoded_bytes"] is None and out["decoded_text"] is None


def test_bytes_that_are_not_utf8():
    out = C.check_encoding(base64.b64encode(b"\xff\xfe").decode(), "base64")
    assert out["valid"] and out["decoded_bytes"] == 2 and not out["decodes_as_utf8"] and out["decoded_text"] is None
    assert C.check_encoding("FFFE", "hex")["decodes_as_utf8"] is False


def test_repeat_limits():
    # synthetic: many distinct repeated runs, and one run repeated many times
    many = "".join(C.ENGLISH[i % 26] + C.ENGLISH[(i * 7) % 26] + C.ENGLISH[(i * 11) % 26] for i in range(400)) * 2
    out = C.letter_profile(many)
    assert len(out["repeats"]) == C.MAX_REPEATS and out["repeats_truncated"]
    row = next(r for r in C.letter_profile("ABC" * 200)["repeats"] if r["letters"] == "ABC")
    assert row["occurrences"] == 200 and len(row["positions"]) == C.MAX_POSITIONS and row["positions_truncated"]


def test_long_repeats_come_first_so_the_cap_keeps_them():
    out = C.letter_profile(GETTYSBURG)
    lengths = [len(r["letters"]) for r in out["repeats"]]
    assert out["repeats_truncated"] and lengths[0] == C.MAX_REPEAT and lengths == sorted(lengths, reverse=True)
    assert "THATT" in [r["letters"] for r in out["repeats"]]


def test_results_carry_assumptions_and_no_identifying_words():
    for out in (C.letter_profile(GETTYSBURG), C.classify(GETTYSBURG, *TABLE), C.caesar_shifts(GETTYSBURG, *TABLE)):
        assert out["assumptions"] and out["notes"]
        assert C.NOTE_READING in out["notes"]
        text = str(out).lower()
        assert "the cause was" not in text and "this is a match" not in text


# ---------------------------------------------------------------- never raises, synthetic

BAD = [None, True, False, 0, -1, 1.5, float("nan"), Decimal("NaN"), 10 ** 5000, -10 ** 5000, "", "x", " ", "\ud800", "٣", "ſ", "\0" * 3,
       "9" * 5000, "X" * (C.MAX_TEXT + 1), b"x", bytearray(b"x"), [], {}, set(), (), [[1, [2]]], {"a": []}, object(), C.check_digit, Fraction(1, 3)]
VALID = {
    "letter_profile": ("ABCABC", C.ENGLISH),
    "classify": (GETTYSBURG, *TABLE, 300, "0.055", "0.047", "0.5"),
    "caesar": ("ABC", 3, "encode"),
    "caesar_shifts": ("ABC", *TABLE),
    "vigenere": ("ABC", "KEY", "encode"),
    "columnar_transposition": ("ABC", "KEY", "encode"),
    "check_encoding": ("Zm9v", "base64"),
    "checksum": ("123456789", "crc32", "cbf43926"),
}
SCHEME_EXAMPLES = {"luhn": "79927398713", "isbn10": "0-306-40615-2", "isbn13": "978-0-306-40615-7", "iban": "GB82 WEST 1234 5698 7654 32",
                   "ean13": "4006381333931", "upca": "036000291452", "issn": "0317-8471", "vin": "1M8GDM9AXKP042788"}
VALID.update({f"check_digit:{scheme}": (value, scheme) for scheme, value in SCHEME_EXAMPLES.items()})


def test_every_public_function_and_scheme_is_fuzzed():
    public = {n for n in dir(C) if not n.startswith("_") and callable(getattr(C, n)) and getattr(getattr(C, n), "__module__", "") == C.__name__}
    assert public == {name.split(":")[0] for name in VALID}
    assert set(SCHEME_EXAMPLES) == set(C.SCHEMES)


@pytest.mark.parametrize("name", sorted(VALID))
def test_every_bad_value_in_every_argument_position_never_raises(name):
    func, args = getattr(C, name.split(":")[0]), VALID[name]
    assert func(*args)["ok"] is True, name
    for position in range(len(args)):
        for bad in BAD:
            trial = list(args)
            trial[position] = bad
            out = func(*trial)
            assert type(out) is dict and out["ok"] in (True, False), (name, position, bad)
            if out["ok"] is False:
                assert type(out["error"]) is str, (name, position, bad)
