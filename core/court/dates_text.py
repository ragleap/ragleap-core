"""AI court language checks: date readings, exact text comparison and numbers in a translation (part of #1988, toolkit #1973).

Plain code, standard library only, no network, no files and no model. Nothing calls it yet. Every function returns a dict with "ok" and never
raises; a refusal is {"ok": False, "error": code}. Dates are whole days in the proleptic Gregorian calendar, written "YYYY-MM-DD".

A written date such as "03/04/2020" can be read in more than one way. This code never guesses which one the writer meant and never guesses a
locale: it gives every valid reading under the orders and two-digit year pivot the caller states with a source, drops impossible readings with
a reason, and flags more than one reading as a signal for a person to resolve.

Two texts are compared token by token (lines or words) with difflib, and the similarity ratio is given as an exact fraction. For a
translation, the numbers written in two texts are read under the decimal mark the caller states for each and compared as exact values.
"""
import calendar
import difflib
import string
import unicodedata
from collections import Counter
from datetime import date
from fractions import Fraction

from core.court import forensics

MAX_DATE_TEXT = 64
MAX_SOURCE = 500
MIN_YEAR = 1
MAX_YEAR = 9999
MIN_PIVOT = 1
MAX_PIVOT = 9900
ORDERS = ("ymd", "dmy", "mdy")
SEPARATORS = ("/", "-", ".")
DATE_FIELDS = ("orders", "source", "pivot")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
ORDINAL_SUFFIXES = ("st", "nd", "rd", "th")
MAX_TEXT = 200_000
MAX_TOKENS = 20_000
MAX_WORK = 50_000_000
UNITS = ("lines", "words")
MAX_NUMBER_TEXT = 100
DECIMAL_MARKS = ("point", "comma")
MARK_FIELDS = ("decimal", "source")

NOTE_READINGS = ("Every reading listed is a valid calendar date under the stated conventions. This code does not say which one the writer "
                 "meant; a person decides from the document and its context.")
NOTE_SOURCE = "The orders, the pivot and their source are inputs from the caller. This code does not check that the source says what they say."
DATE_ASSUMPTIONS = [
    "every date is a whole day in the proleptic Gregorian calendar, years 1 to 9999",
    "a leap year is divisible by 4, except years divisible by 100 that are not divisible by 400",
    ("numeric dates are read only in the orders the caller states; the text YYYY-MM-DD with four, two and two digits is read as ISO 8601 "
     "year-month-day whatever the orders"),
    "a two-digit year is read only with a pivot P from the caller, as the one year from P to P + 99 that ends in those two digits",
    "month names are English, written in full or as the first three letters (and sept), in any letter case",
]

_DIGITS = "0123456789"
_LETTERS = string.ascii_letters
_ALLOWED = frozenset(_DIGITS + _LETTERS + " ,./-")
_WORD_SPLIT = " ,-/"
COMPARE_NOTE = ("difflib finds the longest matching run first and repeats on the pieces either side. That is not always the smallest set of "
                "changes, and swapping the two texts can change the matched tokens and the ratio.")
NUMBER_NOTE = ("A difference is a signal for a translator, not a finding of an error: a translation may write a number in words, convert a "
               "unit, round, or repeat or drop a figure on purpose.")
NUMBER_ASSUMPTIONS = [
    "numbers are read by forensics.numbers_in: digits of any script, a minus sign is ignored and values are compared without their sign",
    "with the decimal mark point, a comma between groups of three digits is a thousands separator; with comma, the point is",
    "a space, an apostrophe or any other thousands separator is not read, so 1 234 is two numbers",
    "digits right after a letter or an underscore, such as S12, are part of a name and not a number",
    "a number written in words is not read",
]
COMPARE_ASSUMPTIONS = [
    "tokens are compared exactly, character by character; letter case, white space inside a line and Unicode forms all count",
    "lines are split at the line feed character only, so a carriage return before it stays part of the line",
    "words are runs of characters that are not white space, as Python's str.isspace defines it",
    "the ratio is 2 times the matched tokens over the tokens in both texts, the measure difflib's SequenceMatcher.ratio uses, kept exact",
]


def _fail(code, **more):
    out = {"ok": False, "error": code}
    out.update(more)
    return out


def _text(raw, limit) -> bool:
    return type(raw) is str and 0 < len(raw) <= limit and raw.strip() != ""


def _digits(text) -> bool:
    return text != "" and all(c in _DIGITS for c in text)


def _letters(text) -> bool:
    return text != "" and all(c in _LETTERS for c in text)


# ---------------------------------------------------------------- written dates

def _read_conventions(raw):
    """The orders, source and pivot with every field checked, or a refusal naming the field."""
    if type(raw) is not dict or not all(type(k) is str for k in raw):
        return _fail("bad_conventions")
    for field in DATE_FIELDS:
        if field not in raw:
            return _fail("bad_conventions", field=field)
    if len(raw) != len(DATE_FIELDS):
        return _fail("bad_conventions", field="unknown")
    orders = raw["orders"]
    if type(orders) not in (list, tuple) or not 0 < len(orders) <= len(ORDERS):
        return _fail("bad_conventions", field="orders")
    seen = []
    for order in orders:
        if type(order) is not str or order not in ORDERS or order in seen:
            return _fail("bad_conventions", field="orders")
        seen.append(order)
    if not _text(raw["source"], MAX_SOURCE):
        return _fail("bad_conventions", field="source")
    pivot = raw["pivot"]
    if pivot is not None and (type(pivot) is not int or not MIN_PIVOT <= pivot <= MAX_PIVOT):
        return _fail("bad_conventions", field="pivot")
    return {"ok": True, "orders": seen, "source": raw["source"], "pivot": pivot}


def _year(text, pivot):
    """(year, used_pivot) or a reason the year part cannot be a year."""
    if len(text) == 4:
        year = int(text)
        return (year, False) if MIN_YEAR <= year else {"reason": "year_out_of_range", "year": text}
    if len(text) == 2:
        if pivot is None:
            return {"reason": "two_digit_year_needs_pivot", "year": text}
        return pivot + (int(text) - pivot) % 100, True
    return {"reason": "year_digits", "year": text}


def _reading(order, year_text, month, day_text, pivot):
    """A kept reading {order, value, used_pivot} or a dropped one {order, reason, ...}. `month` is a number or a text of digits."""
    year = _year(year_text, pivot)
    if type(year) is dict:
        return {"order": order, **year}
    if type(month) is str:
        if len(month) > 2:
            return {"order": order, "reason": "month_digits", "month": month}
        if not 1 <= int(month) <= 12:
            return {"order": order, "reason": "month_out_of_range", "month": month}
        month = int(month)
    if len(day_text) > 2:
        return {"order": order, "reason": "day_digits", "day": day_text}
    length = calendar.monthrange(year[0], month)[1]
    if not 1 <= int(day_text) <= length:
        return {"order": order, "reason": "day_out_of_range", "day": day_text, "days_in_month": length,
                "year": year[0], "month": month}
    return {"order": order, "value": date(year[0], month, int(day_text)), "used_pivot": year[1]}


def _numeric(text, conventions):
    """(form, kept and dropped readings, orders not tried) for a numeric date, or None when the text is not one."""
    separators = [c for c in text if c not in _DIGITS]
    if len(separators) != 2 or separators[0] != separators[1] or separators[0] not in SEPARATORS:
        return None
    parts = text.split(separators[0])
    if len(parts) != 3 or not all(_digits(p) and len(p) <= 4 for p in parts):
        return None
    pivot = conventions["pivot"]
    if separators[0] == "-" and [len(p) for p in parts] == [4, 2, 2]:
        return "iso_8601", [_reading("ymd", parts[0], parts[1], parts[2], pivot)], []
    slots = {"ymd": (0, 1, 2), "dmy": (2, 1, 0), "mdy": (2, 0, 1)}
    tried = [o for o in ORDERS if o in conventions["orders"]]
    readings = [_reading(o, parts[slots[o][0]], parts[slots[o][1]], parts[slots[o][2]], pivot) for o in tried]
    return "numeric", readings, [o for o in ORDERS if o not in tried]


def _ordinal_suffix(number) -> str:
    if number % 100 in (11, 12, 13):
        return "th"
    return {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")


def _month_number(word):
    word = word.removesuffix(".")
    if not _letters(word):
        return None
    word = word.lower()
    for number, name in enumerate(MONTHS, start=1):
        if word in (name, name[:3]) or (number == 9 and word == "sept"):
            return number
    return None


def _month_name(text, conventions):
    """(form, readings, []) for "3 April 2020", "3rd Apr. 2020" or "April 3, 2020", or None when the text is not one of those forms."""
    words = "".join(" " if c in _WORD_SPLIT else c for c in text).split()
    if len(words) != 3:
        return None
    if _month_number(words[0]) is not None:
        order, month_word, day_word = "mdy", words[0], words[1]
    elif _month_number(words[1]) is not None:
        order, month_word, day_word = "dmy", words[1], words[0]
    else:
        return None
    year_word = words[2]
    digits = "".join(c for c in day_word if c in _DIGITS)
    suffix = day_word[len(digits):].lower()
    if not _digits(year_word) or not digits or not day_word.startswith(digits) or (suffix and suffix not in ORDINAL_SUFFIXES):
        return None
    if suffix and len(digits) <= 2 and suffix != _ordinal_suffix(int(digits)):
        return "month_name", [{"order": order, "reason": "ordinal_suffix_mismatch", "day": day_word}], []
    return "month_name", [_reading(order, year_word, _month_number(month_word), digits, conventions["pivot"])], []


def _summary(readings) -> str:
    shown = ", ".join(f"{r['date']} ({r['order']})" for r in readings)
    dates = len({r["date"] for r in readings})
    return f"Under these stated conventions the text gives {dates} {'reading' if dates == 1 else 'readings'}: {shown}."


def normalize_date(text, conventions) -> dict:
    """Every valid reading of a written date under the stated conventions, as ISO dates, with impossible readings dropped with a reason.

    `conventions` has exactly the fields orders (a list of "ymd", "dmy" and "mdy"), source (text) and pivot (None or a whole number from 1
    to 9900, for two-digit years); none has a default.
    """
    if not _text(text, MAX_DATE_TEXT):
        return _fail("bad_text")
    read = _read_conventions(conventions)
    if not read["ok"]:
        return read
    written = text.strip()
    if not all(c in _ALLOWED for c in written):
        return _fail("unknown_form")
    found = _month_name(written, read) if any(c in _LETTERS for c in written) else _numeric(written, read)
    if found is None:
        return _fail("unknown_form")
    form, readings, not_tried = found
    kept = [{"order": r["order"], "date": r["value"].isoformat()} for r in readings if "value" in r]
    dropped = [dict(r) for r in readings if "value" not in r]
    if not kept:
        return _fail("no_valid_reading", form=form, dropped=dropped, orders_not_tried=not_tried)
    dates = list(dict.fromkeys(r["date"] for r in kept))
    signals = []
    if len(dates) > 1:
        signals.append({"code": "ambiguous_date", "count": len(dates)})
    if any(r.get("used_pivot") for r in readings):
        signals.append({"code": "two_digit_year", "pivot": read["pivot"]})
    return {"ok": True, "kind": "court_date_readings", "text": text, "form": form,
            "conventions": {"orders": list(read["orders"]), "source": read["source"], "pivot": read["pivot"]},
            "readings": kept, "dates": dates, "count": len(dates), "ambiguous": len(dates) > 1, "dropped": dropped,
            "orders_not_tried": not_tried, "signals": signals, "summary": _summary(kept), "assumptions": list(DATE_ASSUMPTIONS),
            "notes": [NOTE_READINGS, NOTE_SOURCE]}


# ---------------------------------------------------------------- text comparison

def _tokens(text, unit):
    """(token, start, end) for every line or word of the text, with character positions."""
    out = []
    if unit == "lines":
        start = 0
        while start < len(text):
            end = text.find("\n", start)
            end = len(text) if end < 0 else end
            out.append((text[start:end], start, end))
            start = end + 1
        return out
    start = None
    for i, ch in enumerate(text):
        if ch.isspace():
            if start is not None:
                out.append((text[start:i], start, i))
                start = None
        elif start is None:
            start = i
    if start is not None:
        out.append((text[start:], start, len(text)))
    return out


def _work(a_words, b_words) -> int:
    """A bound on difflib's work. One level of its search steps through the tokens of a and the pairs of equal tokens, and it goes at most
    min(tokens in a, tokens in b, pairs) + 1 levels deep. A step through a costs about three times a pair in timing runs, so it counts 3."""
    counts = Counter(b_words)
    pairs = sum(n * counts[w] for w, n in Counter(a_words).items())
    return (3 * len(a_words) + pairs) * (min(len(a_words), len(b_words), pairs) + 1)


def _span(tokens, first, last, length):
    """Character positions of tokens first to last (exclusive); an empty range gives the point where the change goes."""
    if first < last:
        return [tokens[first][1], tokens[last - 1][2]]
    at = tokens[first][1] if first < len(tokens) else length
    return [at, at]


def _changes(sm, ta, tb, a, b):
    names = {"replace": "changed", "delete": "deleted", "insert": "inserted"}
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        a_chars, b_chars = _span(ta, i1, i2, len(a)), _span(tb, j1, j2, len(b))
        out.append({"op": names[tag], "a_tokens": [i1, i2], "b_tokens": [j1, j2], "a_chars": a_chars, "b_chars": b_chars,
                    "a_text": a[a_chars[0]:a_chars[1]], "b_text": b[b_chars[0]:b_chars[1]]})
    return out


def _nfc_equal(a, b) -> bool:
    try:
        return unicodedata.normalize("NFC", a) == unicodedata.normalize("NFC", b)
    except (ValueError, UnicodeError):
        return False


def compare_texts(a, b, unit) -> dict:
    """The inserted, deleted and changed spans between two texts, line by line or word by word, and the exact similarity ratio.

    `unit` is "lines" or "words". Every change gives its token range and character range in each text and the text of both sides.
    """
    for field, raw in (("a", a), ("b", b)):
        if type(raw) is not str:
            return _fail("bad_text", field=field)
        if len(raw) > MAX_TEXT:
            return _fail("too_big", field=field)
    if type(unit) is not str or unit not in UNITS:
        return _fail("bad_unit")
    ta, tb = _tokens(a, unit), _tokens(b, unit)
    if len(ta) > MAX_TOKENS or len(tb) > MAX_TOKENS:
        return _fail("too_big", field="a" if len(ta) > MAX_TOKENS else "b")
    a_words, b_words = [t[0] for t in ta], [t[0] for t in tb]
    if a_words == b_words:
        matched, changes = len(a_words), []
    else:
        work = _work(a_words, b_words)
        if work > MAX_WORK:
            return _fail("too_big", work=work)
        sm = difflib.SequenceMatcher(None, a_words, b_words, autojunk=False)
        matched, changes = sum(block.size for block in sm.get_matching_blocks()), _changes(sm, ta, tb, a, b)
    total = len(a_words) + len(b_words)
    ratio = Fraction(2 * matched, total) if total else Fraction(1)
    counts = {name: sum(1 for c in changes if c["op"] == name) for name in ("inserted", "deleted", "changed")}
    summary = (f"Compared by {unit}, {matched} of {len(a_words)} tokens in a and {len(b_words)} in b match; the ratio 2 x {matched} / {total} "
               f"is {ratio}.") if total else f"Compared by {unit}, both texts have no tokens; the ratio is 1."
    return {"ok": True, "kind": "court_text_comparison", "unit": unit, "a_tokens": len(a_words), "b_tokens": len(b_words),
            "matched_tokens": matched, "ratio": {"exact": str(ratio), "decimal": forensics.decimal_string(ratio, 12)},
            "identical": a == b, "identical_after_nfc": _nfc_equal(a, b), "changes": changes, "counts": counts, "summary": summary,
            "assumptions": list(COMPARE_ASSUMPTIONS), "notes": [COMPARE_NOTE]}


# ---------------------------------------------------------------- numbers in a translation

def _read_marks(raw, field):
    if type(raw) is not dict or not all(type(k) is str for k in raw) or set(raw) != set(MARK_FIELDS):
        return _fail("bad_marks", field=field)
    if type(raw["decimal"]) is not str or raw["decimal"] not in DECIMAL_MARKS or not _text(raw["source"], MAX_SOURCE):
        return _fail("bad_marks", field=field)
    return {"ok": True, "decimal": raw["decimal"], "source": raw["source"]}


def _exact_decimal(value) -> str:
    """The exact decimal text of a value whose denominator divides a power of ten no longer than MAX_NUMBER_TEXT digits."""
    places = 0
    while (10 ** places) % value.denominator:
        places += 1
    digits = str(abs(value.numerator) * (10 ** places // value.denominator)).rjust(places + 1, "0")
    whole, frac = (digits[:-places], digits[-places:].rstrip("0")) if places else (digits, "")
    return whole + ("." + frac if frac else "")


def _numbers(text, decimal):
    """(values with their positions in first-seen order, unreadable numbers) under the stated decimal mark."""
    read = text.translate({ord(","): ".", ord("."): ","}) if decimal == "comma" else text
    found, unreadable = {}, []
    for value, start, end in forensics.numbers_in(read):
        if value is None or end - start > MAX_NUMBER_TEXT:
            unreadable.append({"text": text[start:start + 40], "position": start})
            continue
        found.setdefault(abs(value), []).append(start)
    return found, unreadable


def number_consistency(a, b, a_marks, b_marks) -> dict:
    """The numbers that appear a different number of times in two texts, such as a source and its translation.

    `a_marks` and `b_marks` each have exactly the fields decimal ("point" or "comma") and source (text); none has a default.
    """
    for field, raw in (("a", a), ("b", b)):
        if type(raw) is not str:
            return _fail("bad_text", field=field)
        if len(raw) > MAX_TEXT:
            return _fail("too_big", field=field)
    marks = [_read_marks(a_marks, "a_marks"), _read_marks(b_marks, "b_marks")]
    for read in marks:
        if not read["ok"]:
            return read
    (in_a, bad_a), (in_b, bad_b) = _numbers(a, marks[0]["decimal"]), _numbers(b, marks[1]["decimal"])
    values = list(in_a) + [v for v in in_b if v not in in_a]
    differences = [{"value": _exact_decimal(v), "a_count": len(in_a.get(v, [])), "b_count": len(in_b.get(v, [])),
                    "a_positions": list(in_a.get(v, [])), "b_positions": list(in_b.get(v, []))}
                   for v in values if len(in_a.get(v, [])) != len(in_b.get(v, []))]
    signals = [{"code": "number_mismatch", "count": len(differences)}] if differences else []
    if bad_a or bad_b:
        signals.append({"code": "unreadable_number", "count": len(bad_a) + len(bad_b)})
    summary = (f"Under these stated decimal marks, {len(differences)} of {len(values)} distinct numbers appear a different number of times "
               f"in the two texts.")
    return {"ok": True, "kind": "court_number_consistency",
            "marks": {"a": {"decimal": marks[0]["decimal"], "source": marks[0]["source"]},
                      "b": {"decimal": marks[1]["decimal"], "source": marks[1]["source"]}},
            "a_numbers": sum(len(p) for p in in_a.values()), "b_numbers": sum(len(p) for p in in_b.values()),
            "distinct_values": len(values), "matched_values": len(values) - len(differences), "differences": differences,
            "unreadable": {"a": bad_a, "b": bad_b}, "signals": signals, "summary": summary, "assumptions": list(NUMBER_ASSUMPTIONS),
            "notes": [NUMBER_NOTE]}
