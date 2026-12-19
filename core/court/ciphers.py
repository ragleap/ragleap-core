"""AI court checks for encrypted-looking text: letter counts, classical ciphers, encodings, check digits and CRC-32 (part of #1981, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Rates and test statistics are exact fractions; the Shannon entropy is irrational in general
and is given as a decimal from 60-digit arithmetic, with the counts so a reader can compute it again.

What this does and does not do: it measures text and runs the classical ciphers (Caesar, Vigenere, columnar transposition) with a key the
caller supplies. The only key it ever tries by itself is each of Caesar's 26 shifts. It does not break modern encryption, does not guess keys
or passwords, does not reach any system and does not hash (the evidence ledger already records sha256); CRC-32 here is an error-detecting
checksum, not a cryptographic hash. A reading such as "consistent with a simple substitution cipher" holds under the listed assumptions and
thresholds only; it does not name an author, a cause or a match.
"""
import base64
import binascii
import zlib
from decimal import Decimal, localcontext
from fractions import Fraction
from itertools import pairwise
from math import gcd

from core.court import forensics, reference_tables, stats

MAX_TEXT = 100_000
MAX_KEY = 100
MAX_ALPHABET = 64
MIN_REPEAT = 3
MAX_REPEAT = 5
MAX_REPEATS = 100
MAX_POSITIONS = 50
MAX_DIGITS = 64
MAX_IBAN_BBAN = 30
MAX_BYTES = 1_000_000
MIN_LETTERS = 300
PRECISION = stats.PRECISION
ENGLISH = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
DIRECTIONS = ("encode", "decode")
ENCODINGS = ("base64", "hex")
KINDS = ("crc32",)
SCHEMES = ("luhn", "isbn10", "isbn13", "iban", "ean13", "upca", "issn", "vin")
DEFAULT_LANGUAGE_IC_FLOOR = "0.055"
DEFAULT_RANDOM_IC_CEILING = "0.047"
DEFAULT_MAX_DISTANCE = "0.5"
_DIGITS = "0123456789"
_HEX = "0123456789abcdefABCDEF"
_ASCII_LETTERS = ENGLISH + ENGLISH.lower()
_BASE64 = _ASCII_LETTERS + _DIGITS + "+/"
NOTE_READING = "A reading holds under these assumptions and thresholds only. It does not name an author, a cause or a match."
NOTE_THRESHOLDS = "The default thresholds are this module's own choices, not values from a published source. They are listed in the result."
READINGS = {
    "plain_or_transposition": "consistent with plain text in the reference language or with a transposition cipher (the letters are the expected ones, possibly moved)",
    "simple_substitution": "consistent with a simple substitution cipher (one fixed letter-for-letter swap, a Caesar shift is one)",
    "polyalphabetic_or_random": "consistent with a polyalphabetic cipher such as Vigenere, or with random letters",
    "between_thresholds": "between the two index of coincidence thresholds; no reading is given",
    "none_of_these": "not consistent with any of these readings: the letter shares do not match the reference in either order",
}


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _text_ok(text):
    """None when the text can be used, else the refusal."""
    if not isinstance(text, str):
        return _fail("bad_text")
    if len(text) > MAX_TEXT:
        return _fail("too_big")
    return None


def _letters(text, alphabet):
    """The letter stream: each character upper-cased (which can change the length, as with the German sharp s), then only alphabet letters kept."""
    allowed = set(alphabet)
    return [c for ch in text for c in ch.upper() if c in allowed]


def _alphabet_ok(alphabet):
    return (isinstance(alphabet, str) and 2 <= len(alphabet) <= MAX_ALPHABET and len(set(alphabet)) == len(alphabet)
            and all(c.upper() == c and not c.isspace() for c in alphabet))


def _ic(counts, n):
    return Fraction(sum(c * (c - 1) for c in counts), n * (n - 1))


def _entropy(counts, n) -> str:
    with localcontext() as ctx:
        ctx.prec = PRECISION
        ln2 = Decimal(2).ln()
        total = sum(Decimal(c) / n * (Decimal(c) / n).ln() for c in counts if c)
        value = -total / ln2
    return format(value + 0, ".12g")


def _repeats(stream):
    """Repeated runs of MIN_REPEAT to MAX_REPEAT letters, with 1-based positions in the letter stream and the gaps between them (Kasiski)."""
    found = []
    for length in range(MAX_REPEAT, MIN_REPEAT - 1, -1):
        seen = {}
        for i in range(len(stream) - length + 1):
            seen.setdefault("".join(stream[i:i + length]), []).append(i + 1)
        found.extend((gram, where) for gram, where in seen.items() if len(where) > 1)
    found.sort(key=lambda item: (-len(item[0]), -len(item[1]), item[1][0]))       # longest first: long repeats carry the Kasiski signal
    rows = []
    for gram, where in found[:MAX_REPEATS]:
        shown = where[:MAX_POSITIONS]
        spacings = [b - a for a, b in pairwise(shown)]
        rows.append({"letters": gram, "occurrences": len(where), "positions": shown, "spacings": spacings,
                     "spacing_gcd": gcd(*spacings), "positions_truncated": len(where) > MAX_POSITIONS})
    return rows, len(found) > MAX_REPEATS


# ---------------------------------------------------------------- letter counts

def letter_profile(text, alphabet=ENGLISH) -> dict:
    """Letter counts, index of coincidence (exact), Shannon entropy (a 12-digit decimal) and repeated runs of 3 to 5 letters with their spacings."""
    bad = _text_ok(text)
    if bad:
        return bad
    if not _alphabet_ok(alphabet):
        return _fail("bad_alphabet")
    stream = _letters(text, alphabet)
    n = len(stream)
    if n < 2:
        return _fail("too_few_letters")
    counts = [stream.count(c) for c in alphabet]
    repeats, truncated = _repeats(stream)
    return {"ok": True, "letters": n, "characters": len(text), "counts": dict(zip(alphabet, counts)),
            "index_of_coincidence": stats._num(_ic(counts, n)), "index_of_coincidence_formula": "sum of n_i * (n_i - 1) over N * (N - 1)",
            "uniform_index_of_coincidence": stats._num(Fraction(1, len(alphabet))),
            "entropy_bits_per_letter": _entropy(counts, n), "entropy_formula": "H = - sum of (n_i / N) * log2(n_i / N)",
            "maximum_entropy_bits_per_letter": _entropy([1] * len(alphabet), len(alphabet)),
            "repeats": repeats, "repeats_truncated": truncated,
            "assumptions": ["letters are counted after upper-casing; characters outside the alphabet are skipped",
                            "positions count letters of the alphabet only, starting at 1"],
            "notes": ["The entropy is irrational in general: it is computed with 60 digits and rounded to 12 significant digits. The counts are given so it can be computed again.",
                      "A repeated run with spacings that share a factor is the Kasiski signal for a repeating key of that length. Short repeats also happen by chance.",
                      NOTE_READING]}


def _reference(table, version):
    """Letter shares from a pinned reference table: each count over the sum of the counts, so they add up to exactly 1."""
    rows = [reference_tables.lookup(table, version, letter) for letter in ENGLISH]
    if not all(r["ok"] for r in rows):
        return None, None
    values = [forensics.parse_number(r["exact"]) for r in rows]
    if any(v is None or v <= 0 for v in values):
        return None, None
    total = sum(values)
    return [v / total for v in values], rows[0]["table"]


def _chi_per_letter(observed, expected):
    """Sum of (observed share - expected share) squared over expected share: the chi-squared statistic divided by the number of letters."""
    return sum((o - e) ** 2 / e for o, e in zip(observed, expected))


def _threshold(raw):
    v = forensics.parse_number(raw)
    return v if v is not None and 0 < v < 1 else None


def classify(text, table, version, min_letters=MIN_LETTERS, language_ic_floor=DEFAULT_LANGUAGE_IC_FLOOR,
             random_ic_ceiling=DEFAULT_RANDOM_IC_CEILING, max_distance=DEFAULT_MAX_DISTANCE) -> dict:
    """Which classical reading the letter counts are consistent with, compared with a pinned reference table, with the evidence and thresholds.

    The index of coincidence near the language's value means one fixed alphabet; near 1/26 means many alphabets or random letters. With one
    alphabet, shares that match the reference letter by letter fit plain text or a transposition; shares that match only once both are
    sorted fit a simple substitution."""
    bad = _text_ok(text)
    if bad:
        return bad
    shares, metadata = _reference(table, version)
    if shares is None:
        return _fail("bad_reference_table")
    floor, ceiling = _threshold(language_ic_floor), _threshold(random_ic_ceiling)
    distance = forensics.parse_number(max_distance)
    if floor is None or ceiling is None or ceiling >= floor or distance is None or distance <= 0:
        return _fail("bad_threshold")
    need = forensics.parse_number(min_letters)
    if need is None or need.denominator != 1 or not 2 <= need <= MAX_TEXT:
        return _fail("bad_min_letters")
    stream = _letters(text, ENGLISH)
    n = len(stream)
    if n < need:
        return _fail("too_few_letters", letters=n, needed=int(need))
    counts = [stream.count(c) for c in ENGLISH]
    observed = [Fraction(c, n) for c in counts]
    ic = _ic(counts, n)
    in_order = _chi_per_letter(observed, shares)
    sorted_pairs = _chi_per_letter(sorted(observed), sorted(shares))
    if ic >= floor:
        reading = "plain_or_transposition" if in_order <= distance else "simple_substitution" if sorted_pairs <= distance else "none_of_these"
    elif ic <= ceiling:
        reading = "polyalphabetic_or_random"
    else:
        reading = "between_thresholds"
    return {"ok": True, "consistent_with": reading, "reading": "Under these assumptions the letter counts are " + READINGS[reading] + ".",
            "evidence": {"letters": n, "counts": dict(zip(ENGLISH, counts)), "index_of_coincidence": stats._num(ic),
                         "reference_index_of_coincidence": stats._num(sum(p * p for p in shares)),
                         "uniform_index_of_coincidence": stats._num(Fraction(1, 26)),
                         "distance_letter_by_letter": stats._num(in_order), "distance_sorted": stats._num(sorted_pairs),
                         "chance_distance": stats._num(Fraction(25, n))},
            "thresholds": {"min_letters": int(need), "language_ic_floor": stats._num(floor), "random_ic_ceiling": stats._num(ceiling),
                           "max_distance": stats._num(distance)},
            "reference": metadata,
            "assumptions": ["the text is in the language of the reference table, written with the letters A to Z",
                            "the reference shares are the table's counts divided by their sum",
                            "a distance is the chi-squared statistic divided by the number of letters: the sum of (observed share - reference share) squared over the reference share"],
            "notes": [NOTE_THRESHOLDS,
                      "Chance alone gives a distance of about 25 / letters (the degrees of freedom over the number of letters), shown as chance_distance. When it is near max_distance the reading is weak.",
                      "Short texts and unusual texts (lists, names, other languages) can fit a reading by chance or fail to fit any.", NOTE_READING]}


# ---------------------------------------------------------------- classical ciphers with a supplied key

def _shift_letter(ch, step):
    if "A" <= ch <= "Z":
        return chr((ord(ch) - 65 + step) % 26 + 65)
    if "a" <= ch <= "z":
        return chr((ord(ch) - 97 + step) % 26 + 97)
    return ch


def _key_ok(key):
    return isinstance(key, str) and 1 <= len(key) <= MAX_KEY and all(c in _ASCII_LETTERS for c in key)


def caesar(text, shift, direction="encode") -> dict:
    """Caesar cipher with a supplied shift of 0 to 25: each letter A to Z moves forward (encode) or back (decode); case is kept, other characters pass through."""
    bad = _text_ok(text)
    if bad:
        return bad
    step = forensics.parse_number(shift)
    if step is None or step.denominator != 1 or not 0 <= step <= 25:
        return _fail("bad_shift")
    if direction not in DIRECTIONS:
        return _fail("bad_direction")
    sign = 1 if direction == "encode" else -1
    return {"ok": True, "text": "".join(_shift_letter(ch, sign * int(step)) for ch in text), "shift": int(step), "direction": direction,
            "assumptions": ["the alphabet is A to Z; other characters are left as they are"]}


def caesar_shifts(text, table, version) -> dict:
    """Ranks all 26 Caesar shifts by the chi-squared statistic of the decoded letter counts against a pinned reference table (smallest first)."""
    bad = _text_ok(text)
    if bad:
        return bad
    shares, metadata = _reference(table, version)
    if shares is None:
        return _fail("bad_reference_table")
    stream = _letters(text, ENGLISH)
    n = len(stream)
    if n < 1:
        return _fail("too_few_letters")
    counts = [stream.count(c) for c in ENGLISH]
    rows = []
    for shift in range(26):
        decoded = counts[shift:] + counts[:shift]          # letter i of the decoded text came from letter i + shift of the text
        chi = sum((Fraction(c) - n * p) ** 2 / (n * p) for c, p in zip(decoded, shares))
        rows.append((chi, shift))
    rows.sort()
    return {"ok": True, "letters": n, "ranking": [{"shift": s, "chi_square": stats._num(chi)} for chi, s in rows], "reference": metadata,
            "assumptions": ["the plain text is in the language of the reference table", "a shift decodes by moving each letter back"],
            "notes": ["Only the 26 Caesar shifts are tried. The smallest statistic is the shift whose letter counts are closest to the reference; on a short text it can be the wrong one.",
                      NOTE_READING]}


def vigenere(text, key, direction="encode") -> dict:
    """Vigenere cipher with a supplied key of letters: letter k of the key shifts each letter by its place in the alphabet (A = 0); other characters pass through and do not use up the key."""
    bad = _text_ok(text)
    if bad:
        return bad
    if not _key_ok(key):
        return _fail("bad_key")
    if direction not in DIRECTIONS:
        return _fail("bad_direction")
    sign = 1 if direction == "encode" else -1
    steps = [ord(c.upper()) - 65 for c in key]
    out, used = [], 0
    for ch in text:
        if ("A" <= ch <= "Z") or ("a" <= ch <= "z"):
            out.append(_shift_letter(ch, sign * steps[used % len(steps)]))
            used += 1
        else:
            out.append(ch)
    return {"ok": True, "text": "".join(out), "key_length": len(key), "direction": direction,
            "assumptions": ["the alphabet is A to Z; other characters are left as they are and do not use up the key"]}


def columnar_transposition(text, key, direction="encode") -> dict:
    """Columnar transposition with a supplied keyword: the text is written in rows under the key, then the columns are read in the alphabetical
    order of the key letters (equal letters from left to right). The last row may be short; nothing is added. Every character counts."""
    bad = _text_ok(text)
    if bad:
        return bad
    if not _key_ok(key):
        return _fail("bad_key")
    if direction not in DIRECTIONS:
        return _fail("bad_direction")
    width = len(key)
    order = sorted(range(width), key=lambda i: (key[i].upper(), i))
    if direction == "encode":
        result = "".join(text[col::width] for col in order)
    else:
        rows, extra = divmod(len(text), width)
        columns, start = {}, 0
        for col in order:
            size = rows + (1 if col < extra else 0)
            columns[col] = text[start:start + size]
            start += size
        result = "".join(columns[col][row] for row in range(rows + 1) for col in range(width) if row < len(columns[col]))
    return {"ok": True, "text": result, "column_order": [i + 1 for i in order], "direction": direction,
            "assumptions": ["the last row is left short (no padding)", "every character, spaces included, is moved"]}


# ---------------------------------------------------------------- encodings and check digits

def _base64_reason(text):
    if len(text) % 4:
        return "length_not_a_multiple_of_4"
    body = text.rstrip("=")
    if len(text) - len(body) > 2 or "=" in body:
        return "bad_padding"
    if any(c not in _BASE64 for c in body):
        return "character_outside_alphabet"
    return None


def check_encoding(text, encoding) -> dict:
    """Whether text is valid standard base64 (RFC 4648 section 4, padded, no spaces) or hex (RFC 4648 section 8, either case, no spaces), and what it decodes to."""
    bad = _text_ok(text)
    if bad:
        return bad
    if encoding not in ENCODINGS:
        return _fail("bad_encoding")
    if encoding == "base64":
        reason = _base64_reason(text)
        decode = base64.b64decode
    else:
        reason = "odd_length" if len(text) % 2 else "character_outside_alphabet" if any(c not in _HEX for c in text) else None
        decode = bytes.fromhex
    raw = None
    if reason is None:
        try:
            raw = decode(text, validate=True) if encoding == "base64" else decode(text)
        except (binascii.Error, ValueError):
            reason = "does_not_decode"
    try:
        decoded_text = raw.decode("utf-8") if raw is not None else None
    except UnicodeDecodeError:
        decoded_text = None
    return {"ok": True, "encoding": encoding, "valid": reason is None, "reason": reason, "decoded_bytes": len(raw) if raw is not None else None,
            "decoded_text": decoded_text, "decodes_as_utf8": decoded_text is not None,
            "notes": ["Text can be valid in more than one encoding (hex digits are also base64 characters). Being valid does not show that the text was meant as this encoding."]}


def _digits_ok(text, length):
    return len(text) == length and all(c in _DIGITS for c in text)


def _luhn(digits):
    if not 2 <= len(digits) <= MAX_DIGITS or not all(c in _DIGITS for c in digits):
        return None
    total = 0
    for i, c in enumerate(reversed(digits[:-1])):
        d = int(c) * (2 if i % 2 == 0 else 1)
        total += d - 9 if d > 9 else d
    return digits, digits[-1], str((10 - total % 10) % 10), total


def _isbn10(digits):
    if len(digits) != 10 or not _digits_ok(digits[:9], 9) or digits[9] not in _DIGITS + "Xx":
        return None
    total = sum((10 - i) * int(c) for i, c in enumerate(digits[:9]))
    rest = (11 - total % 11) % 11
    return digits, digits[9].upper(), "X" if rest == 10 else str(rest), total


def _isbn13(digits):
    if not _digits_ok(digits, 13):
        return None
    total = sum((1 if i % 2 == 0 else 3) * int(c) for i, c in enumerate(digits[:12]))
    return digits, digits[-1], str((10 - total % 10) % 10), total


def _issn(digits):
    """ISSN, mod 11: weights 8 down to 2 on the first 7 digits; a check value of 10 is written X."""
    if len(digits) != 8 or not _digits_ok(digits[:7], 7) or digits[7] not in _DIGITS + "Xx":
        return None
    total = sum((8 - i) * int(c) for i, c in enumerate(digits[:7]))
    rest = (11 - total % 11) % 11
    return digits, digits[7].upper(), "X" if rest == 10 else str(rest), total


_VIN_VALUES = dict(zip("ABCDEFGHJKLMNPRSTUVWXYZ", (1, 2, 3, 4, 5, 6, 7, 8, 1, 2, 3, 4, 5, 7, 9, 2, 3, 4, 5, 6, 7, 8, 9)))
_VIN_VALUES.update((d, int(d)) for d in _DIGITS)
_VIN_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)


def _vin(text):
    """VIN check digit in position 9 (US 49 CFR 565.15): letters become values, each position has a weight, and the sum mod 11 is the check digit (10 is X)."""
    if len(text) != 17 or not all(c in _ASCII_LETTERS + _DIGITS for c in text):
        return None
    text = text.upper()
    if not all(c in _VIN_VALUES for c in text):
        return None
    total = sum(_VIN_VALUES[c] * w for c, w in zip(text, _VIN_WEIGHTS))
    rest = total % 11
    return text, text[8], "X" if rest == 10 else str(rest), total


def _gs1(digits, length):
    """GS1 mod 10: from the right, the digit next to the check digit has weight 3, then 1, 3, 1 and so on."""
    if not _digits_ok(digits, length):
        return None
    total = sum((3 if (length - 2 - i) % 2 == 0 else 1) * int(c) for i, c in enumerate(digits[:-1]))
    return digits, digits[-1], str((10 - total % 10) % 10), total


def _iban(text):
    """ISO 13616 IBAN, ISO 7064 MOD 97-10: the country code and 00 move behind the rest, letters become 10 to 35, and the usual check digits are 98 minus the remainder mod 97."""
    if not all(c in _ASCII_LETTERS + _DIGITS for c in text):
        return None
    text = text.upper()
    if not 5 <= len(text) <= 4 + MAX_IBAN_BBAN or not all(c in ENGLISH for c in text[:2]) or not _digits_ok(text[2:4], 2):
        return None
    moved = text[4:] + text[:2] + "00"
    rest = int("".join(str(ENGLISH.index(c) + 10) if c in ENGLISH else c for c in moved)) % 97
    return text, text[2:4], f"{98 - rest:02d}", rest


_SCHEME_CHECKS = {"luhn": _luhn, "isbn10": _isbn10, "isbn13": _isbn13, "iban": _iban,
                  "ean13": lambda d: _gs1(d, 13), "upca": lambda d: _gs1(d, 12), "issn": _issn, "vin": _vin}
NOTE_GS1 = "A valid GS1 check digit does not show that the company prefix was licensed by GS1 or that the number is on any product."
NOTE_CHECK_DIGIT = "A check digit catches most single typing errors. Passing it does not show that the number was issued, is in use or belongs to anyone."
_SCHEME_NOTES = {
    "iban": ["Only the ISO 7064 MOD 97-10 rule and the general shape (2 letters, 2 digits, then 1 to 30 letters or digits) are checked. The length for each country and whether the country code is in use are not checked.",
             "Valid means the whole rearranged number leaves remainder 1 when divided by 97. The expected check digits are the pair from 02 to 98 that the usual method makes (98 minus the remainder with 00); 00, 01 and 99 can also leave remainder 1, and the standard is silent on whether they may be used, so they are reported as valid.",
             "For iban, weighted_sum_without_check_digit is the remainder mod 97 of the rearranged number with the check digits set to 00."],
    "ean13": [NOTE_GS1],
    "upca": [NOTE_GS1],
    "vin": ["The position 9 check digit is the North American rule (US 49 CFR 565.15). Vehicles made for other markets need not use it, so a VIN from elsewhere can fail it and still be the number on a real vehicle.",
            "A valid check digit does not show that the VIN was assigned, which vehicle carries it or who owns it."],
    "issn": ["A valid ISSN check digit does not show that the ISSN was assigned or which publication it belongs to."],
}


def check_digit(value, scheme) -> dict:
    """Checks the check digit of a number: `luhn` (payment cards and other identifiers), `isbn10`, `isbn13`, `iban`, `ean13`, `upca`, `issn` or `vin`. Spaces and hyphens are removed first."""
    if not isinstance(value, str) or len(value) > MAX_DIGITS * 2:
        return _fail("bad_value")
    if not isinstance(scheme, str) or scheme not in SCHEMES:
        return _fail("bad_scheme")
    parts = _SCHEME_CHECKS[scheme](value.replace(" ", "").replace("-", ""))
    if parts is None:
        return _fail("bad_value")
    digits, given, expected, total = parts
    valid = (total + int(given)) % 97 == 1 if scheme == "iban" else given == expected
    return {"ok": True, "scheme": scheme, "digits": digits, "valid": valid, "check_digit_given": given, "check_digit_expected": expected,
            "weighted_sum_without_check_digit": total,
            "notes": [NOTE_CHECK_DIGIT, *_SCHEME_NOTES.get(scheme, [])]}


def _data_bytes(data):
    """The bytes to check: bytes as given, text as UTF-8. None when the data cannot be used."""
    if isinstance(data, (bytes, bytearray)):
        return bytes(data)
    if isinstance(data, str):
        try:
            return data.encode("utf-8")
        except UnicodeEncodeError:
            return None
    return None


def checksum(data, kind, expected=None) -> dict:
    """CRC-32 (zlib.crc32, CRC-32/ISO-HDLC) of bytes, or of text as UTF-8, as 8 lower-case hex digits, compared with an expected value if one is given."""
    if isinstance(data, (str, bytes, bytearray)) and len(data) > MAX_BYTES:
        return _fail("too_big")
    raw = _data_bytes(data)
    if raw is None:
        return _fail("bad_data")
    if len(raw) > MAX_BYTES:
        return _fail("too_big")
    if not isinstance(kind, str) or kind not in KINDS:
        return _fail("bad_kind")
    if expected is not None and not (isinstance(expected, str) and len(expected) == 8 and all(c in _HEX for c in expected)):
        return _fail("bad_expected")
    value = format(zlib.crc32(raw), "08x")
    want = expected.lower() if expected is not None else None
    return {"ok": True, "kind": kind, "bytes": len(raw), "value": value, "expected": want, "matches": None if want is None else value == want,
            "notes": ["CRC-32 catches accidental changes such as a flipped bit or a short burst of errors. It is not a cryptographic hash: anyone can make different data with the same CRC-32.",
                      "A matching value does not show that the data is genuine, unchanged on purpose or from any source. The evidence ledger records sha256 for the chain of custody."]}
