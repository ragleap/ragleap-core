"""Known-answer tests for core/court/dates_text.py.

Published (each page fetched on 2026-12-20):
- W3C Internationalization, "Date formats" (https://www.w3.org/International/questions/qa-date-format, latest edit 2016-01-22): "The format
  MM/DD/YY is unique to the United States ... Most of Europe uses DD/MM/YY. Japan uses YY/MM/DD. The separators may be slashes, dashes or
  periods." It asks how a reader should take the date 03/04/02 and says "ISO 8601 specifies a format of YYYY-MM-DD. 2003-04-02 is clearer
  than 03/04/02." The page states only the year-first reading 2003-04-02; the other two readings (2002-04-03 and 2002-03-04) and the pivot
  that turns 02 and 03 into 2002 and 2003 are the test's own work.
- RFC 3339, section 5.7 (https://www.rfc-editor.org/rfc/rfc3339.txt): the maximum day number for each month, 28 for February in a normal
  year and 29 in a leap year; Appendix C: a leap year is one where year % 4 == 0 && (year % 100 != 0 || year % 400 == 0).
- Python documentation, difflib (https://docs.python.org/3/library/difflib.html): ratio() is "2.0*M / T" where T is the total number of
  elements in both sequences and M the number of matches; the get_opcodes() example for a = "qabxcd" and b = "abycdf" gives delete
  a[0:1], equal a[1:3], replace a[3:4] with b[2:3], equal a[4:6] and insert b[5:6]; the Differ example compares four lines of the Zen of
  Python with four edited lines and marks the first line kept and the other three removed and replaced. The tests here run the same
  letters as words separated by spaces, and the Differ lines line by line; the exact fractions and character positions are the test's own
  work.
Tests marked "synthetic" use invented inputs with answers worked by hand.
"""
import difflib
import inspect
import random
from datetime import date
from decimal import Decimal
from fractions import Fraction

from core.court import dates_text as T

DASH = "\u2013"     # an en dash, which is not a separator


def conv(orders=("dmy", "mdy", "ymd"), source="no order stated in the document", pivot=None):
    return {"orders": list(orders), "source": source, "pivot": pivot}


# ---------------------------------------------------------------- normalize_date: published

def test_w3c_example_has_three_readings_with_a_pivot():
    out = T.normalize_date("03/04/02", conv(source="W3C qa-date-format: US MM/DD/YY, Europe DD/MM/YY, Japan YY/MM/DD", pivot=1950))
    assert out["ok"] is True and out["form"] == "numeric"
    assert out["readings"] == [{"order": "ymd", "date": "2003-04-02"}, {"order": "dmy", "date": "2002-04-03"},
                               {"order": "mdy", "date": "2002-03-04"}]
    assert out["count"] == 3 and out["ambiguous"] is True
    assert {"code": "ambiguous_date", "count": 3} in out["signals"] and {"code": "two_digit_year", "pivot": 1950} in out["signals"]
    assert "2003-04-02" in out["dates"]


def test_w3c_example_without_a_pivot_has_no_reading():
    out = T.normalize_date("03/04/02", conv())
    assert out["ok"] is False and out["error"] == "no_valid_reading"
    assert [d["reason"] for d in out["dropped"]] == ["two_digit_year_needs_pivot"] * 3


def test_w3c_example_with_the_japanese_order_stated_has_one_reading():
    out = T.normalize_date("03/04/02", conv(orders=["ymd"], source="document from Japan, W3C: Japan uses YY/MM/DD", pivot=1950))
    assert out["dates"] == ["2003-04-02"] and out["ambiguous"] is False and out["orders_not_tried"] == ["dmy", "mdy"]


def test_w3c_separators_slash_dash_and_period_read_the_same():
    for sep in ("/", "-", "."):
        out = T.normalize_date(f"03{sep}04{sep}02", conv(pivot=1950))
        assert out["dates"] == ["2003-04-02", "2002-04-03", "2002-03-04"], sep


def test_w3c_iso_form_is_read_as_year_month_day_whatever_the_orders():
    out = T.normalize_date("2003-04-02", conv(orders=["mdy"]))
    assert out["form"] == "iso_8601" and out["readings"] == [{"order": "ymd", "date": "2003-04-02"}] and out["orders_not_tried"] == []


def test_rfc3339_month_lengths_and_leap_years():
    assert T.normalize_date("2000-02-29", conv())["dates"] == ["2000-02-29"]       # divisible by 400
    assert T.normalize_date("2004-02-29", conv())["dates"] == ["2004-02-29"]       # divisible by 4
    for text in ("1900-02-29", "2100-02-29", "2003-02-29"):                         # by 100 not 400, and a normal year
        out = T.normalize_date(text, conv())
        assert out["error"] == "no_valid_reading" and out["dropped"][0]["reason"] == "day_out_of_range", text
        assert out["dropped"][0]["days_in_month"] == 28
    lengths = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    for month, last in enumerate(lengths, start=1):
        assert T.normalize_date(f"2003-{month:02d}-{last:02d}", conv())["ok"] is True, month
        assert T.normalize_date(f"2003-{month:02d}-{last + 1:02d}", conv())["ok"] is False, month


# ---------------------------------------------------------------- normalize_date: synthetic

def test_both_day_first_and_month_first_readings_unless_the_order_is_stated():   # synthetic
    out = T.normalize_date("03/04/2020", conv(orders=["dmy", "mdy"]))
    assert out["readings"] == [{"order": "dmy", "date": "2020-04-03"}, {"order": "mdy", "date": "2020-03-04"}] and out["count"] == 2
    assert out["summary"] == "Under these stated conventions the text gives 2 readings: 2020-04-03 (dmy), 2020-03-04 (mdy)."
    one = T.normalize_date("03/04/2020", conv(orders=["dmy"], source="document dated in the UK"))
    assert one["dates"] == ["2020-04-03"] and one["signals"] == [] and one["conventions"]["source"] == "document dated in the UK"


def test_impossible_readings_are_dropped_with_a_reason():   # synthetic
    out = T.normalize_date("13/04/2020", conv(orders=["dmy", "mdy"]))
    assert out["dates"] == ["2020-04-13"] and out["ambiguous"] is False
    assert out["dropped"] == [{"order": "mdy", "reason": "month_out_of_range", "month": "13"}]
    feb = T.normalize_date("02/30/2021", conv(orders=["dmy", "mdy"]))
    assert feb["error"] == "no_valid_reading"
    assert feb["dropped"] == [{"order": "dmy", "reason": "month_out_of_range", "month": "30"},
                              {"order": "mdy", "reason": "day_out_of_range", "day": "30", "days_in_month": 28, "year": 2021, "month": 2}]


def test_the_same_day_in_two_orders_is_one_reading():   # synthetic
    out = T.normalize_date("04/04/2020", conv(orders=["dmy", "mdy"]))
    assert out["count"] == 1 and out["ambiguous"] is False and len(out["readings"]) == 2 and out["signals"] == []
    assert out["summary"] == "Under these stated conventions the text gives 1 reading: 2020-04-04 (dmy), 2020-04-04 (mdy)."


def test_two_digit_years_use_the_pivot_window():   # synthetic
    assert T.normalize_date("1/2/49", conv(orders=["dmy"], pivot=1950))["dates"] == ["2049-02-01"]
    assert T.normalize_date("1/2/50", conv(orders=["dmy"], pivot=1950))["dates"] == ["1950-02-01"]
    assert T.normalize_date("1/2/99", conv(orders=["dmy"], pivot=1900))["dates"] == ["1999-02-01"]
    assert T.normalize_date("1/2/00", conv(orders=["dmy"], pivot=9900))["dates"] == ["9900-02-01"]


def test_year_part_rules():   # synthetic
    assert T.normalize_date("1/2/3", conv(orders=["dmy"]))["dropped"] == [{"order": "dmy", "reason": "year_digits", "year": "3"}]
    assert T.normalize_date("1/2/0000", conv(orders=["dmy"]))["dropped"][0]["reason"] == "year_out_of_range"
    assert T.normalize_date("0001-01-01", conv())["dates"] == ["0001-01-01"]
    assert T.normalize_date("9999-12-31", conv())["dates"] == ["9999-12-31"]
    out = T.normalize_date("2020/04/03", conv())
    assert out["dates"] == ["2020-04-03"] and [d["reason"] for d in out["dropped"]] == ["two_digit_year_needs_pivot"] * 2


def test_month_names_with_and_without_ordinals():   # synthetic
    for text in ("3 April 2020", "3rd April 2020", "April 3, 2020", "April 3rd, 2020", "apr 3 2020", "3 APR. 2020", "3-Apr-2020",
                 "  3 April 2020  "):
        out = T.normalize_date(text, conv(orders=["mdy"]))
        assert out["form"] == "month_name" and out["dates"] == ["2020-04-03"] and out["ambiguous"] is False, text
    assert T.normalize_date("Sept 1 2020", conv())["dates"] == ["2020-09-01"]
    for text, iso in (("1st May 2020", "2020-05-01"), ("2nd May 2020", "2020-05-02"), ("11th May 2020", "2020-05-11"),
                      ("12th May 2020", "2020-05-12"), ("13th May 2020", "2020-05-13"), ("21st May 2020", "2020-05-21"),
                      ("22nd May 2020", "2020-05-22"), ("23rd May 2020", "2020-05-23"), ("31st May 2020", "2020-05-31")):
        assert T.normalize_date(text, conv())["dates"] == [iso], text


def test_month_name_errors():   # synthetic
    out = T.normalize_date("3th April 2020", conv())
    assert out["error"] == "no_valid_reading" and out["dropped"] == [{"order": "dmy", "reason": "ordinal_suffix_mismatch", "day": "3th"}]
    assert T.normalize_date("31 April 2020", conv())["dropped"][0]["reason"] == "day_out_of_range"
    assert T.normalize_date("3 April 20", conv())["dropped"][0]["reason"] == "two_digit_year_needs_pivot"
    assert T.normalize_date("3 April 20", conv(pivot=1950))["dates"] == ["2020-04-03"]
    assert T.normalize_date("123rd April 2020", conv())["dropped"][0]["reason"] == "day_digits"


def test_forms_that_are_not_read_are_refused():   # synthetic
    for text in ("2020", "2020-04", "20200403", "3 Avril 2020", "3 April", "April 2020", "Friday 3 April 2020", "3. April 2020",
                 "03/04-2020", "03 04 2020", "03/04/20201", f"2020{DASH}04{DASH}03", "٣/٤/٢٠٢٠",
                 "０３/04/2020", "3 ſept 2020", "3rdx April 2020", "3 April 2020 AD", "03//2020", "1/2/3/4"):
        assert T.normalize_date(text, conv(pivot=1950)) == {"ok": False, "error": "unknown_form"}, text


def test_conventions_are_echoed_and_checked():   # synthetic
    out = T.normalize_date("03/04/2020", conv(orders=("mdy",), source="US document"))
    assert out["conventions"] == {"orders": ["mdy"], "source": "US document", "pivot": None}
    base = conv()
    assert T.normalize_date("x", base) == {"ok": False, "error": "unknown_form"}
    assert T.normalize_date("1/2/2020", {**base, "orders": []}) == {"ok": False, "error": "bad_conventions", "field": "orders"}
    assert T.normalize_date("1/2/2020", {**base, "orders": ["dmy", "dmy"]})["field"] == "orders"
    assert T.normalize_date("1/2/2020", {**base, "pivot": 0})["field"] == "pivot"
    assert T.normalize_date("1/2/2020", {**base, "pivot": 9901})["field"] == "pivot"
    assert T.normalize_date("1/2/2020", {**base, "pivot": True})["field"] == "pivot"
    assert T.normalize_date("1/2/2020", {**base, "extra": 1})["field"] == "unknown"
    assert T.normalize_date("1/2/2020", {k: v for k, v in base.items() if k != "pivot"})["field"] == "pivot"


# ---------------------------------------------------------------- compare_texts: published

ZEN_A = ("  1. Beautiful is better than ugly.\n  2. Explicit is better than implicit.\n  3. Simple is better than complex.\n"
         "  4. Complex is better than complicated.\n")
ZEN_B = ("  1. Beautiful is better than ugly.\n  3.   Simple is better than complex.\n  4. Complicated is better than complex.\n"
         "  5. Flat is better than nested.\n")


def test_python_docs_opcode_example_word_by_word():
    out = T.compare_texts("q a b x c d", "a b y c d f", "words")
    assert [(c["op"], c["a_tokens"], c["b_tokens"]) for c in out["changes"]] == [
        ("deleted", [0, 1], [0, 0]), ("changed", [3, 4], [2, 3]), ("inserted", [6, 6], [5, 6])]
    assert [(c["a_text"], c["b_text"]) for c in out["changes"]] == [("q", ""), ("x", "y"), ("", "f")]
    assert out["changes"][0]["a_chars"] == [0, 1] and out["changes"][0]["b_chars"] == [0, 0]
    assert out["changes"][2]["a_chars"] == [11, 11] and out["changes"][2]["b_chars"] == [10, 11]
    assert out["matched_tokens"] == 4 and out["ratio"] == {"exact": "2/3", "decimal": "0.666666666667"}
    assert out["counts"] == {"inserted": 1, "deleted": 1, "changed": 1}


def test_python_docs_differ_inputs_line_by_line():   # derived from published inputs
    out = T.compare_texts(ZEN_A, ZEN_B, "lines")
    assert (out["a_tokens"], out["b_tokens"], out["matched_tokens"]) == (4, 4, 1)
    assert [(c["op"], c["a_tokens"], c["b_tokens"]) for c in out["changes"]] == [("changed", [1, 4], [1, 4])]
    change = out["changes"][0]
    assert change["a_text"] == "  2. Explicit is better than implicit.\n  3. Simple is better than complex.\n  4. Complex is better than complicated."
    assert change["b_text"].endswith("  5. Flat is better than nested.")
    assert out["ratio"]["exact"] == "1/4"
    assert out["summary"] == "Compared by lines, 1 of 4 tokens in a and 4 in b match; the ratio 2 x 1 / 8 is 1/4."


def test_ratio_is_difflibs_ratio_kept_exact():
    cases = [("q a b x c d", "a b y c d f", "words"), (ZEN_A, ZEN_B, "lines"), ("a b c", "", "words"), ("one two two", "two one", "words")]
    for a, b, unit in cases:
        out = T.compare_texts(a, b, unit)
        words = (lambda t: t.split()) if unit == "words" else (lambda t: t.split("\n")[:-1] if t.endswith("\n") else t.split("\n"))
        expected = difflib.SequenceMatcher(None, words(a), words(b), autojunk=False).ratio()
        assert float(Fraction(out["ratio"]["exact"])) == expected, (a, b)


# ---------------------------------------------------------------- compare_texts: synthetic

def test_identical_and_empty_texts():   # synthetic
    same = T.compare_texts("a b\nc", "a b\nc", "lines")
    assert same["identical"] is True and same["changes"] == [] and same["ratio"]["exact"] == "1"
    empty = T.compare_texts("", "", "words")
    assert empty["ratio"]["exact"] == "1" and empty["summary"] == "Compared by words, both texts have no tokens; the ratio is 1."
    one = T.compare_texts("", "x", "words")
    assert one["ratio"]["exact"] == "0" and one["changes"] == [{"op": "inserted", "a_tokens": [0, 0], "b_tokens": [0, 1],
                                                                 "a_chars": [0, 0], "b_chars": [0, 1], "a_text": "", "b_text": "x"}]


def test_white_space_between_words_does_not_count_but_is_not_identical():   # synthetic
    out = T.compare_texts("a  b\tc", "a b c", "words")
    assert out["ratio"]["exact"] == "1" and out["changes"] == [] and out["identical"] is False


def test_lines_keep_carriage_returns_and_ignore_a_final_line_feed():   # synthetic
    assert T.compare_texts("a\nb\n", "a\nb", "lines")["ratio"]["exact"] == "1"
    out = T.compare_texts("a\r\nb", "a\nb", "lines")
    assert out["ratio"]["exact"] == "1/2" and out["changes"][0]["a_text"] == "a\r"
    assert T.compare_texts("a\u2028b", "a\nb", "lines")["a_tokens"] == 1
    assert T.compare_texts("\n\n", "", "lines")["a_tokens"] == 2


def test_unicode_forms_count_but_are_flagged():   # synthetic
    out = T.compare_texts("caf\u00e9", "cafe\u0301", "words")
    assert out["ratio"]["exact"] == "0" and out["identical"] is False and out["identical_after_nfc"] is True
    assert T.compare_texts("\ud800 x", "\ud800 y", "words")["ratio"]["exact"] == "1/2"


def test_ratio_can_change_when_the_texts_are_swapped():   # synthetic, documented in the notes
    a, b = "a b c c b", "b c a a b"
    assert T.compare_texts(a, b, "words")["ratio"]["exact"] == "2/5"
    assert T.compare_texts(b, a, "words")["ratio"]["exact"] == "3/5"
    assert "swapping the two texts" in T.compare_texts(a, b, "words")["notes"][0]


def test_compare_limits():   # synthetic
    assert T.compare_texts("x" * T.MAX_TEXT, "", "lines")["ok"] is True
    assert T.compare_texts("x" * (T.MAX_TEXT + 1), "", "lines") == {"ok": False, "error": "too_big", "field": "a"}
    assert T.compare_texts("", "x" * (T.MAX_TEXT + 1), "lines") == {"ok": False, "error": "too_big", "field": "b"}
    many = "x " * (T.MAX_TOKENS + 1)
    assert T.compare_texts("y", many, "words") == {"ok": False, "error": "too_big", "field": "b"}
    assert T.compare_texts(many, many, "words") == {"ok": False, "error": "too_big", "field": "a"}
    assert T.compare_texts("x " * T.MAX_TOKENS, "x " * T.MAX_TOKENS, "words")["ratio"]["exact"] == "1"   # equal lists skip difflib


def test_work_limit_just_under_and_just_over():   # synthetic
    # a is n copies of x, b is n copies of "x y": 3n steps through a plus n * n pairs, n + 1 levels
    under, over = 367, 368
    assert (3 * under + under * under) * (under + 1) <= T.MAX_WORK < (3 * over + over * over) * (over + 1)
    assert T.compare_texts("x " * under, "x y " * under, "words")["ok"] is True
    assert T.compare_texts("x " * over, "x y " * over, "words") == {"ok": False, "error": "too_big",
                                                                     "work": (3 * over + over * over) * (over + 1)}


def test_work_limit_counts_the_steps_through_a():   # synthetic
    # k tokens of a match once each, the other 20000 - k never match: k pairs, k + 1 levels, each stepping through all of a
    def texts(k):
        return (" ".join([f"m{i}" for i in range(k)] + [f"u{i}" for i in range(T.MAX_TOKENS - k)]), " ".join(f"m{i} x" for i in range(k)))
    under, over = 821, 822
    assert (3 * T.MAX_TOKENS + under) * (under + 1) <= T.MAX_WORK < (3 * T.MAX_TOKENS + over) * (over + 1)
    assert T.compare_texts(*texts(under), "words")["ok"] is True
    assert T.compare_texts(*texts(over), "words") == {"ok": False, "error": "too_big", "work": (3 * T.MAX_TOKENS + over) * (over + 1)}
    assert T.compare_texts("x", "y", "sentences") == {"ok": False, "error": "bad_unit"}


# ---------------------------------------------------------------- number_consistency: synthetic

EN = {"decimal": "point", "source": "English source text"}
DE = {"decimal": "comma", "source": "German translation"}


def test_numbers_match_across_decimal_marks():   # synthetic
    out = T.number_consistency("Revenue 1,234.5 EUR, up 12% from 1,100 in 2019.",
                               "Umsatz 1.234,5 EUR, plus 12 % gegen\u00fcber 1.000 im Jahr 2019.", EN, DE)
    assert (out["a_numbers"], out["b_numbers"], out["distinct_values"], out["matched_values"]) == (4, 4, 5, 3)
    assert out["differences"] == [{"value": "1100", "a_count": 1, "b_count": 0, "a_positions": [33], "b_positions": []},
                                  {"value": "1000", "a_count": 0, "b_count": 1, "a_positions": [], "b_positions": [40]}]
    assert out["signals"] == [{"code": "number_mismatch", "count": 2}]
    assert out["summary"] == "Under these stated decimal marks, 2 of 5 distinct numbers appear a different number of times in the two texts."
    assert out["marks"] == {"a": EN, "b": DE}


def test_the_wrong_mark_reads_different_numbers():   # synthetic
    out = T.number_consistency("1,234.5", "1,234.5", EN, DE)
    assert [d["value"] for d in out["differences"]] == ["1234.5", "1.234", "5"]


def test_counts_matter_and_signs_do_not():   # synthetic
    out = T.number_consistency("7 and 7 and -3", "7 und 3", EN, DE)
    assert out["differences"] == [{"value": "7", "a_count": 2, "b_count": 1, "a_positions": [0, 6], "b_positions": [0]}]
    assert T.number_consistency("same 0.50", "same 0,5", EN, DE)["differences"] == []


def test_names_spaces_and_other_scripts():   # synthetic
    assert T.number_consistency("exhibit S12", "Anlage S13", EN, DE)["distinct_values"] == 0
    assert [d["value"] for d in T.number_consistency("1 234", "1234", EN, EN)["differences"]] == ["1", "234", "1234"]
    assert T.number_consistency("\u0661\u0662", "12", EN, EN)["differences"] == []


def test_long_numbers_are_listed_as_unreadable():   # synthetic
    out = T.number_consistency("9" * (T.MAX_NUMBER_TEXT + 1), "9" * T.MAX_NUMBER_TEXT, EN, EN)
    assert out["unreadable"] == {"a": [{"text": "9" * 40, "position": 0}], "b": []}
    assert out["differences"] == [{"value": "9" * 100, "a_count": 0, "b_count": 1, "a_positions": [], "b_positions": [0]}]
    assert {"code": "unreadable_number", "count": 1} in out["signals"]
    tiny = T.number_consistency("0." + "0" * 90 + "1", "", EN, EN)
    assert tiny["differences"][0]["value"] == "0." + "0" * 90 + "1"


def test_number_refusals():   # synthetic
    assert T.number_consistency(1, "", EN, EN) == {"ok": False, "error": "bad_text", "field": "a"}
    assert T.number_consistency("", "x" * (T.MAX_TEXT + 1), EN, EN) == {"ok": False, "error": "too_big", "field": "b"}
    assert T.number_consistency("", "", EN, {"decimal": "comma"}) == {"ok": False, "error": "bad_marks", "field": "b_marks"}
    assert T.number_consistency("", "", {**EN, "decimal": "dot"}, EN) == {"ok": False, "error": "bad_marks", "field": "a_marks"}


# ---------------------------------------------------------------- never raises

class _BadLen(str):
    def __len__(self):
        raise RuntimeError("boom")


class _Odd:
    def __eq__(self, other):
        raise RuntimeError("boom")

    __hash__ = object.__hash__


BAD = [None, True, False, 0, 1, -1, 1.5, float("nan"), float("inf"), 10 ** 5000, -10 ** 5000, Fraction(1, 3), Decimal("NaN"), "", " ",
       "a b", "\u0662\u0660\u0662\u0666-\u0661\u0662-\u0662\u0660", "2026-02-30", "2026/12/20", "2026-12-20T10:00", "20261220",
       "0000-01-01", "\ud800", "\u017f", "\0" * 3, b"2026-12-20", bytearray(b"x"), {}, {1: 0, "zz": 0}, [[]], [None], ["dmy"], (1, 2),
       {1, 2}, frozenset(), object(), _Odd(), {_Odd(): 1}, "E" * 5000, "9" * 5000, _BadLen("2026-12-20"), date(2026, 12, 20),
       {"orders": [], "source": {}, "pivot": []}, [{"x": 1}]]
DATE_CONV = {"orders": ["dmy", "mdy"], "source": "s", "pivot": None}
VALID = {
    "normalize_date": ("03/04/2020", DATE_CONV),
    "compare_texts": ("a b c", "a c d", "words"),
    "number_consistency": ("1,234.5 and 7", "1.234,5 und 8", {"decimal": "point", "source": "en"}, {"decimal": "comma", "source": "de"}),
}


def _valid_in_slot(slot, bad):
    """True when a junk value is a valid input in this slot, so it is skipped."""
    if slot in ("compare_texts.0", "compare_texts.1", "number_consistency.0", "number_consistency.1"):
        return type(bad) is str and len(bad) <= T.MAX_TEXT
    if slot in ("conventions.source", "marks.source"):
        return type(bad) is str and bad.strip() != "" and len(bad) <= T.MAX_SOURCE
    if slot == "conventions.pivot":
        return bad is None or (type(bad) is int and T.MIN_PIVOT <= bad <= T.MAX_PIVOT)
    if slot == "conventions.orders":
        return type(bad) is list and len(bad) == 1 and type(bad[0]) is str and bad[0] == "dmy"
    return False


def _refused(out):
    return type(out) is dict and out["ok"] is False and isinstance(out["error"], str)


def test_public_functions_are_the_ones_fuzzed():
    public = sorted(n for n, f in inspect.getmembers(T, inspect.isfunction) if not n.startswith("_") and f.__module__ == T.__name__)
    assert public == sorted(VALID)


def test_every_bad_value_in_every_argument_position_is_refused():
    for name, args in VALID.items():
        assert getattr(T, name)(*args)["ok"] is True, name
        for position in range(len(args)):
            for bad in BAD:
                if _valid_in_slot(f"{name}.{position}", bad):
                    continue
                trial = list(args)
                trial[position] = bad
                assert _refused(getattr(T, name)(*trial)), (name, position, bad)


def test_every_bad_value_in_every_conventions_field_is_refused():
    text, base = VALID["normalize_date"]
    for field in (*T.DATE_FIELDS, "extra"):
        for bad in BAD:
            if not _valid_in_slot(f"conventions.{field}", bad):
                assert _refused(T.normalize_date(text, {**base, field: bad})), (field, bad)
        if field in base:
            assert _refused(T.normalize_date(text, {k: v for k, v in base.items() if k != field})), (field, "missing")
    for orders in (["dmy", "dmy"], ["DMY"], ["dym"], [1], ["dmy", "mdy", "ymd", "dmy"], "dmy", ("dmy", None)):
        assert _refused(T.normalize_date(text, {**base, "orders": orders})), orders


def test_every_bad_value_in_every_marks_field_is_refused():
    a, b, a_marks, b_marks = VALID["number_consistency"]
    for field in (*T.MARK_FIELDS, "extra"):
        for bad in BAD:
            if not _valid_in_slot(f"marks.{field}", bad):
                assert _refused(T.number_consistency(a, b, {**a_marks, field: bad}, b_marks)), (field, bad)
                assert _refused(T.number_consistency(a, b, a_marks, {**b_marks, field: bad})), (field, bad)
        if field in a_marks:
            assert _refused(T.number_consistency(a, b, {k: v for k, v in a_marks.items() if k != field}, b_marks)), (field, "missing")
    for decimal in ("Point", "dot", ".", ","):
        assert _refused(T.number_consistency(a, b, {**a_marks, "decimal": decimal}, b_marks)), decimal


def test_random_junk_never_raises():
    rng = random.Random(7)
    for name, args in VALID.items():
        pool = BAD + list(args)
        for _ in range(2000):
            out = getattr(T, name)(*[rng.choice(pool) for _ in args])
            assert type(out) is dict and isinstance(out.get("ok"), bool), name


def test_random_date_texts_never_raise():
    rng = random.Random(11)
    alphabet = "0123456789/-.,  stndrhAprilMayjan\u0663\uff10\u017f\ud800"
    for _ in range(5000):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 20)))
        out = T.normalize_date(text, {**DATE_CONV, "orders": ["dmy", "mdy", "ymd"], "pivot": rng.choice([None, 1, 1950, 9900])})
        assert type(out) is dict and isinstance(out.get("ok"), bool), text
        if out["ok"]:
            assert out["count"] == len(out["dates"]) >= 1
