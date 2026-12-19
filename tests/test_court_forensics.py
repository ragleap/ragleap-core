"""AI court C2: the forensic checkers are exact, refuse hostile input, and say what they found."""
import inspect
import random
import statistics
import time
from fractions import Fraction

import pytest

from core.court import forensics as f


def calc(expr):
    r = f.calculate(expr)
    return r["exact"] if r["ok"] else r["error"]


# ---------------------------------------------------------------- calculate

@pytest.mark.parametrize("expr,exact", [
    ("1/3 + 1/6", "1/2"), ("0.1 + 0.2", "3/10"), ("2**10 - abs(-24)", "1000"), ("-(3 - 5) * 4", "8"), ("2 + 3 * 4", "14"),
    ("(2 + 3) * 4", "20"), ("7 / 2", "7/2"), ("10 ** -2", "1/100"), ("max(1, 2, 3) * min(4, 5)", "12"), ("1e3 + 1", "1001"),
    ("0.5 ** 3", "1/8"), ("--5", "5"), ("+7", "7"), ("12345678901234567890 * 98765432109876543210", str(12345678901234567890 * 98765432109876543210)),
    ("abs(-1/3)", "1/3"), ("3 * (1/3)", "1"), ("0 ** 0", "1"), ("(1/3) ** 3", "1/27"),
])
def test_exact_results(expr, exact):
    assert calc(expr) == exact


def test_decimals_are_exact_not_float():
    assert f.calculate("0.1 + 0.2")["decimal"] == "0.3"
    assert f.calculate("1/3")["decimal"] == "0.333333333333"
    assert f.calculate("1/3", places=3)["decimal"] == "0.333"
    assert f.calculate("2/3", places=3)["decimal"] == "0.667"
    assert f.calculate("-1/8", places=2)["decimal"] == "-0.12"          # half to even
    assert f.calculate("5/2", places=0)["decimal"] == "2"
    assert f.calculate("1/3", places=99)["decimal"] == "0." + "3" * 30   # places are capped


@pytest.mark.parametrize("expr,code", [
    ("", "empty"), ("   ", "empty"), ("1/0", "division_by_zero"), ("0 ** -1", "division_by_zero"), ("1 +", "not_an_expression"),
    ("2 ** 0.5", "exponent_not_allowed"), ("2 ** 65", "exponent_not_allowed"), ("9 ** 9 ** 9", "exponent_not_allowed"),
    ("x + 1", "syntax_not_allowed"), ("1 < 2", "syntax_not_allowed"), ("[1, 2]", "syntax_not_allowed"), ("'a' + 'b'", "not_a_number"),
    ("True + 1", "not_a_number"), ("1 if 1 else 2", "syntax_not_allowed"), ("lambda: 1", "syntax_not_allowed"),
    ("(1).real", "syntax_not_allowed"), ("5 % 3", "operator_not_allowed"), ("5 // 3", "operator_not_allowed"), ("~5", "operator_not_allowed"),
    ("sqrt(4)", "function_not_allowed"), ("abs()", "function_not_allowed"), ("abs(1, 2)", "function_not_allowed"),
    ("max(a=1)", "function_not_allowed"), ("1e999", "not_a_number"), ("1 2", "not_an_expression"), ("(1,)", "syntax_not_allowed"),
    ("10 ** 64 ** 2", "exponent_not_allowed"), ("1j", "not_a_number"),
])
def test_bad_input_gives_a_code_and_never_raises(expr, code):
    r = f.calculate(expr)
    assert r == {"ok": False, "error": code}


def test_the_text_is_never_run():
    for text in ("__imp" + "ort__('os').getcwd()", "ev" + "al('1')", "ex" + "ec('x=1')", "open('/etc/passwd')", "(lambda: 1)()",
                 "().__class__.__bases__", "print(1)", "globals()"):
        assert f.calculate(text)["ok"] is False, text


def test_hostile_size_is_refused_quickly():
    t0 = time.time()
    assert f.calculate("1+" * 150 + "1") == {"ok": False, "error": "too_complex"}
    assert f.calculate("1" * 501) == {"ok": False, "error": "too_long"}
    assert f.calculate("(" * 240 + "1" + ")" * 240)["ok"] is False
    assert f.calculate("9" * 400 + " * " + "9" * 90)["ok"] is True
    assert f.calculate("((10**64)**64)**64") == {"ok": False, "error": "too_big"}
    assert f.calculate("(10**64)**64")["ok"] is True
    assert f.calculate("9" * 401) == {"ok": False, "error": "not_a_number"}
    assert f.calculate(None) == {"ok": False, "error": "empty"} and f.calculate(123) == {"ok": False, "error": "empty"}
    assert time.time() - t0 < 5


def test_the_evaluator_matches_python_fractions_on_random_expressions():
    rnd = random.Random(7)
    for _ in range(300):
        a, b, c = (Fraction(rnd.randint(-50, 50), rnd.randint(1, 9)) for _ in range(3))
        text = "(%s) * (%s) - (%s) / 7" % (a, b, c) if c else "(%s) * (%s)" % (a, b)
        want = a * b - c / 7 if c else a * b
        got = f.calculate(text)
        assert got["ok"] and f.parse_number(got["exact"]) == want, text


# ---------------------------------------------------------------- equations

def test_equations_exact_and_with_tolerance():
    assert f.check_equation("0.1 + 0.2", "0.3") == {"ok": True, "left": "0.3", "right": "0.3", "difference": "0", "exact": True}
    r = f.check_equation("100", "101")
    assert r["ok"] is False and r["difference"] == "1" and r["exact"] is False
    assert f.check_equation("100", "101", "0.01")["ok"] is True            # 1 is 0.99 % of 101
    assert f.check_equation("100", "102", "0.01")["ok"] is False
    assert f.check_equation("-100", "-101", "0.01")["ok"] is True
    assert f.check_equation("1", "2", "-1") == {"ok": False, "error": "bad_tolerance"}
    assert f.check_equation("1", "2", "abc") == {"ok": False, "error": "bad_tolerance"}
    assert f.check_equation("1/0", "1") == {"ok": False, "error": "cannot_calculate", "detail": "division_by_zero"}
    assert f.check_equation("1", "x") == {"ok": False, "error": "cannot_calculate", "detail": "syntax_not_allowed"}


# ---------------------------------------------------------------- units

@pytest.mark.parametrize("value,a,b,exact", [
    ("1", "mi", "km", "1.609344"), ("1", "nmi", "km", "1.852"), ("1", "lb", "kg", "0.45359237"), ("1", "ft", "in", "12"),
    ("1", "h", "s", "3600"), ("90", "km/h", "m/s", "25"), ("1", "kn", "km/h", "1.852"), ("2.5", "kg", "g", "2500"),
    ("1", "yd", "ft", "3"), ("1", "day", "min", "1440"), ("16", "oz", "lb", "1"), ("60", "mph", "km/h", "96.56064"),
])
def test_conversions_are_exact(value, a, b, exact):
    r = f.convert(value, a, b)
    assert r["ok"] and f.parse_number(r["decimal"]) == f.parse_number(exact)


def test_conversion_errors_and_exact_fractions():
    assert f.convert("1", "kg", "m") == {"ok": False, "error": "dimension_mismatch"}
    assert f.convert("1", "furlong", "m") == {"ok": False, "error": "unknown_unit"}
    assert f.convert("1", "m", "parsec") == {"ok": False, "error": "unknown_unit"}
    assert f.convert("abc", "m", "km") == {"ok": False, "error": "not_a_number"}
    assert f.convert("1", "m", "km")["exact"] == "1/1000"
    assert f.convert("26.2", "mi", "km", places=2)["decimal"] == "42.16"
    assert f.convert("-5", "km", "m")["decimal"] == "-5000"
    assert set(f.UNIT_NAMES) >= {"m", "km", "mi", "kg", "lb", "s", "h", "mph", "kn"}


# ---------------------------------------------------------------- statistics

def test_describe_a_known_data_set():
    r = f.describe([2, 4, 4, 4, 5, 5, 7, 9])
    assert r["count"] == 8 and r["sum"] == "40" and r["mean"] == "5" and r["median"] == "4.5" and r["min"] == "2" and r["max"] == "9"
    assert r["variance_population"] == "4" and r["stdev_population"] == "2"
    assert r["variance_sample"] == "4.571428571429" and r["stdev_sample"] == "2.138089935299"


def test_describe_odd_single_and_text_numbers():
    assert f.describe([3, 1, 2])["median"] == "2"
    one = f.describe(["0.5"])
    assert one["variance_sample"] is None and one["stdev_sample"] is None and one["variance_population"] == "0" and one["stdev_population"] == "0"
    assert f.describe(["1/3", "2/3"])["mean"] == "0.5"


def test_describe_agrees_with_the_standard_library_on_random_data():
    rnd = random.Random(3)
    for _ in range(40):
        data = [rnd.randint(-1000, 1000) / 8 for _ in range(rnd.randint(2, 40))]
        r = f.describe([str(Fraction(x)) for x in data], places=9)
        assert abs(float(r["mean"]) - statistics.fmean(data)) < 1e-8
        assert abs(float(r["median"]) - statistics.median(data)) < 1e-8
        assert abs(float(r["stdev_sample"]) - statistics.stdev(data)) < 1e-6
        assert abs(float(r["stdev_population"]) - statistics.pstdev(data)) < 1e-6


def test_describe_refuses_bad_input():
    for bad in (None, [], "123", [1, "x"], [1, None], [True, 2], [1, float("nan")]):
        r = f.describe(bad)
        assert r["ok"] is False, bad
    assert f.describe([1] * (f.MAX_VALUES + 1)) == {"ok": False, "error": "too_many_values"}
    assert f.describe([1] * f.MAX_VALUES)["ok"] is True


# ---------------------------------------------------------------- timelines

def ev(i, s, e=None, a=None):
    d = {"id": i, "start": s}
    if e:
        d["end"] = e
    if a:
        d["actor"] = a
    return d


def codes(r):
    return sorted(x["code"] for x in r["findings"])


def test_a_clean_timeline_has_no_findings():
    r = f.check_timeline([ev("a", "2020-01-01T10:00", "2020-01-01T11:00", "x"), ev("b", "2020-01-01T11:00", "2020-01-01T12:00", "x"),
                          ev("c", "2020-01-01T10:30", "2020-01-01T11:30", "y")], [{"first": "a", "then": "b"}])
    assert r == {"ok": True, "findings": [], "checked": 3}


def test_overlap_of_one_actor_is_found_touching_is_not():
    r = f.check_timeline([ev("a", "2020-01-01T10:00", "2020-01-01T12:00", "x"), ev("b", "2020-01-01T11:00", "2020-01-01T13:00", "x")])
    assert r["ok"] is False and r["findings"] == [{"code": "overlap", "actor": "x", "ids": ["a", "b"]}]
    r = f.check_timeline([ev("a", "2020-01-01T10:00", "2020-01-01T12:00", "x"), ev("b", "2020-01-01T09:00", "2020-01-01T13:00", "x"),
                          ev("c", "2020-01-01T12:30", "2020-01-01T13:30", "x")])
    assert codes(r) == ["overlap", "overlap"]                                   # b overlaps a, and b still covers c
    assert f.check_timeline([ev("a", "2020-01-01T10:00", "2020-01-01T12:00", "x"), ev("b", "2020-01-01T10:30", "2020-01-01T11:00", "y")])["ok"]


def test_other_findings():
    assert codes(f.check_timeline([ev("a", "2020-01-02", "2020-01-01")])) == ["end_before_start"]
    assert codes(f.check_timeline([ev("a", "2020-01-01"), ev("a", "2020-01-02")])) == ["duplicate_id"]
    assert codes(f.check_timeline([ev("a", "not a time")])) == ["bad_time"]
    assert codes(f.check_timeline([ev("a", "2020-01-01", "nonsense")])) == ["bad_time"]
    assert codes(f.check_timeline([ev("a", "2020-01-01T10:00Z"), ev("b", "2020-01-01T10:00")])) == ["mixed_timezones"]
    assert f.check_timeline([ev("a", "2020-01-01T10:00Z", "2020-01-01T11:00Z", "x"), ev("b", "2020-01-01T11:00:00+00:00")])["ok"] is True


def test_constraints():
    events = [ev("a", "2020-01-01T10:00", "2020-01-01T11:00"), ev("b", "2020-01-01T11:30")]
    assert f.check_timeline(events, [{"first": "a", "then": "b", "min_gap_seconds": 1800}])["ok"] is True
    r = f.check_timeline(events, [{"first": "a", "then": "b", "min_gap_seconds": 3600}])
    assert r["findings"] == [{"code": "order_violation", "first": "a", "then": "b", "gap_seconds": 1800.0, "needed": 3600}]
    r = f.check_timeline(events, [{"first": "b", "then": "a"}])                     # b happens after a, so "b then a" is violated
    assert codes(r) == ["order_violation"] and r["findings"][0]["gap_seconds"] == -5400.0
    assert codes(f.check_timeline(events, [{"first": "a", "then": "zzz"}])) == ["unknown_event"]
    assert codes(f.check_timeline(events, ["a before b"])) == ["unknown_event"]
    assert codes(f.check_timeline(events, [{"first": "a", "then": "b", "min_gap_seconds": "x"}])) == ["bad_constraint"]


def test_timeline_refuses_bad_shapes():
    for bad in (None, [], "x"):
        assert f.check_timeline(bad)["ok"] is False
    assert f.check_timeline([{"start": "2020-01-01"}]) == {"ok": False, "error": "bad_event"}
    assert f.check_timeline(["a"]) == {"ok": False, "error": "bad_event"}
    assert f.check_timeline([ev("a", "2020-01-01")] * (f.MAX_EVENTS + 1)) == {"ok": False, "error": "too_many_events"}


# ---------------------------------------------------------------- quotes

DOC = "Intro line.\nThe  Witness said:\u00a0\u201cI saw the red car\u2014at noon\u201d and left. The end."


def test_a_quote_is_found_despite_case_space_quotes_and_dashes():
    for q in ('"i saw the RED car-at noon"', "I saw the red car\u2014at noon", "the witness said: \u201ci saw", "\u2018THE WITNESS said:\u2019"):
        r = f.find_quote(q, DOC)
        assert r["found"] is True, q
    r = f.find_quote("I saw the red car", DOC)
    assert DOC[r["start"]:r["end"]] == "I saw the red car"


def test_a_changed_word_is_not_found_but_a_near_sentence_is_shown():
    r = f.find_quote("I saw the blue car at noon and left", DOC)
    assert r["found"] is False
    r = f.find_quote("the witness said i saw the red car at noon and went", "Notes. The witness said I saw the red car at noon and left. More.")
    assert r["found"] is False and r["near"]["ratio"] >= 0.9 and "witness said" in r["near"]["text"]
    assert "near" not in f.find_quote("a completely different sentence here", DOC)


def test_quote_rules():
    assert f.find_quote("short", DOC) == {"ok": False, "error": "quote_too_short"}
    assert f.find_quote("   a b   ", DOC) == {"ok": False, "error": "quote_too_short"}
    assert f.find_quote("anything long enough", "") == {"ok": True, "found": False}
    assert f.find_quote(None, DOC)["error"] == "quote_too_short" and f.find_quote("long enough text", None) == {"ok": True, "found": False}
    assert f.find_quote("x" * 20, "y" * (f.MAX_TEXT + 1)) == {"ok": False, "error": "too_big"}
    assert f.find_quote("x" * 20001, DOC) == {"ok": False, "error": "too_big"}
    assert f.find_quote("the end of it", "A. THE   END OF IT")["found"] is True
    assert f.find_quote("the  end of it", "A. the end of it")["found"] is True
    assert f.find_quote('"the end of it"', "the end of it")["found"] is True
    assert f.find_quote("the end", "A. THE   END") == {"ok": False, "error": "quote_too_short"}


def test_quote_search_is_fast_on_big_documents():
    big = ("lorem ipsum dolor sit amet. " * 150000)[:3_000_000]
    t0 = time.time()
    assert f.find_quote("lorem ipsum dolor sit amet", big)["found"] is True
    assert f.find_quote("lorem ipsum dolor sit amex", big)["found"] in (True, False)
    assert time.time() - t0 < 20


# ---------------------------------------------------------------- numbers

def vals(text):
    return [(float(v), text[s:e]) for v, s, e in f.numbers_in(text)]


def test_numbers_are_read_by_hand():
    assert vals("In 2014, 1,234 people paid 12.5% of -5.") == [(2014.0, "2014"), (1234.0, "1,234"), (12.5, "12.5"), (-5.0, "5")]
    assert vals("1,234,567 and 12,34 and 1,2345") == [(1234567.0, "1,234,567"), (12.0, "12"), (34.0, "34"), (1.0, "1"), (2345.0, "2345")]
    assert vals("a-5 and (-3) and x - 4") == [(5.0, "5"), (-3.0, "3"), (4.0, "4")]
    assert vals("3.14.15") == [(3.14, "3.14"), (15.0, "15")]
    assert vals("ends with 7.") == [(7.0, "7")] and vals("") == [] and f.numbers_in(None) == []


def test_citation_marks_and_names_are_not_figures_but_other_brackets_are():
    assert vals("see [S12] and [S1, S3] and S7 and abc9 and a_1") == []
    assert vals("see [5] and [ 5,000 users ] and [S]") == [(5.0, "5"), (5000.0, "5,000")]
    assert vals("broken [S1, and 4") == [(1.0, "1"), (4.0, "4")] or vals("broken [S1, and 4") == [(4.0, "4")]


def test_check_numbers_finds_a_figure_that_is_not_in_the_evidence():
    ev_texts = ["Sales were 1,200 units in 2020 and 15% higher in 2021.", "The unit price is 3.50."]
    ok = f.check_numbers("In 2020 we sold 1200 units [S1], a 15 percent rise in 2021 at 3.5 each.", ev_texts)
    assert ok == {"ok": True, "checked": 5, "findings": []}
    bad = f.check_numbers("We sold 1,300 units in 2020 at 3.50 each.", ev_texts)
    assert bad["ok"] is False and bad["findings"] == [{"code": "unsupported_number", "text": "1,300", "position": 8}]


def test_computed_values_and_signs_count():
    assert f.check_numbers("Revenue was 4,200.", ["1,200 units at 3.5"], computed=["1200 * 3.5"]) ["ok"] is False   # a formula is not a value
    assert f.check_numbers("Revenue was 4,200.", ["1,200 units at 3.5"], computed=["4200", "x"])["ok"] is True
    assert f.check_numbers("Down -5 points.", ["a gain of 5"])["ok"] is True
    assert f.check_numbers("No figures here.", [])["checked"] == 0


def test_a_figure_hidden_in_brackets_or_names_is_still_checked():
    r = f.check_numbers("It cost [ 9,999 ] dollars.", ["it cost 100"])
    assert r["ok"] is False and r["findings"][0]["text"] == "9,999"


def test_check_numbers_refuses_big_or_bad_input():
    assert f.check_numbers("x" * (f.MAX_ANSWER + 1), []) == {"ok": False, "error": "too_big"}
    assert f.check_numbers("1", "text") == {"ok": False, "error": "too_big"}
    assert f.check_numbers("1", ["y" * (f.MAX_TEXT + 1)]) == {"ok": False, "error": "too_big"}


# ---------------------------------------------------------------- the module itself

def test_the_module_has_no_dangerous_calls_no_regex_and_no_float_results():
    src = inspect.getsource(f)
    for token in ("ev" + "al(", "ex" + "ec(", "compile(", "__import__", "subprocess", "os.system", "socket", "requests", "open(", "import re\n",
                  "re.compile", "re.match", "re.search", "float("):
        assert token not in src, token
    assert "import ast" in src and "from fractions import Fraction" in src


def test_every_result_is_a_plain_dict_with_ok():
    samples = [f.calculate("1"), f.calculate("x"), f.check_equation("1", "1"), f.convert("1", "m", "km"), f.describe([1]),
               f.check_timeline([ev("a", "2020-01-01")]), f.find_quote("long enough text", "x"), f.check_numbers("1", ["1"])]
    for r in samples:
        assert isinstance(r, dict) and isinstance(r["ok"], bool)


def test_scientific_numbers_and_call_limits():
    assert f.parse_number("1e30") == 10 ** 30 and f.parse_number("1e31") is None and f.parse_number("1e-30") == Fraction(1, 10 ** 30)
    assert f.parse_number("2.5E+2") == 250 and f.parse_number("e5") is None and f.parse_number("1e") is None
    assert f.calculate("max(1, key=2)") == {"ok": False, "error": "function_not_allowed"}
    assert f.calculate("max(" + ",".join(["1"] * 20) + ")")["ok"] is True
    assert f.calculate("max(" + ",".join(["1"] * 21) + ")") == {"ok": False, "error": "function_not_allowed"}
    assert f.calculate("1 / (2 - 2)") == {"ok": False, "error": "division_by_zero"} and f.calculate("0 ** -3") == {"ok": False, "error": "division_by_zero"}


def test_an_event_that_ends_before_it_starts_is_not_also_reported_as_an_overlap():
    r = f.check_timeline([ev("a", "2020-01-01T10:00", "2020-01-01T09:00", "x"), ev("b", "2020-01-01T09:00", "2020-01-01T11:00", "x")])
    assert codes(r) == ["end_before_start"]


def test_a_comma_that_is_not_a_thousands_mark_ends_the_number():
    assert vals("12,34") == [(12.0, "12"), (34.0, "34")] and vals("5,67") == [(5.0, "5"), (67.0, "67")]


def test_negative_evidence_supports_the_same_figure_written_without_the_sign():
    assert f.check_numbers("It fell by 5 points.", ["a change of -5 points"])["ok"] is True


def test_boundaries():
    assert f.check_equation("99", "100", "0.01")["ok"] is True            # a difference of exactly 1 % of the larger value is allowed
    assert f.check_equation("98", "100", "0.01")["ok"] is False
    assert f.check_timeline([ev("a", "2020-01-01T10:00", "2020-01-01T10:00")])["ok"] is True      # an event that ends the moment it starts
    assert f.check_timeline([ev("a", "2020-01-01T10:00", "2020-01-01T09:59:59")])["ok"] is False
    assert f.calculate("2 ** 64")["ok"] is True and f.calculate("2 ** -64")["ok"] is True
    assert f.calculate("1+" * 66 + "1") == {"ok": True, "exact": "67", "decimal": "67"}               # 200 syntax nodes are allowed
    assert f.calculate("1+" * 67 + "1") == {"ok": False, "error": "too_complex"}                   # 203 are not
    assert f.convert("1", "m", "m", places=0)["decimal"] == "1"
    assert f.describe([1, 2], places=0)["mean"] == "2"                       # 1.5 rounds half to even


def test_huge_int_is_refused_not_raised():
    # Python refuses str() on ints above 4300 digits; parse_number must check size first
    assert f.parse_number(10**5000) is None
    assert f.parse_number(-(10**5000)) is None
    assert f.parse_number(10**399) == 10**399


def test_huge_value_prints_in_scientific_form():
    assert f.decimal_string(Fraction(10**5000 + 7, 3)) == "3.333333333333E+4999"
    assert f.decimal_string(Fraction(-(2**20000)), 3) == "-3.980E+6020"
    assert f.decimal_string(Fraction(1, 3)) == "0.333333333333"


def test_a_run_of_more_than_4300_digits_is_read_exactly_not_raised():
    # int() and Fraction() refuse such a string: the figure is read in chunks
    run = "7" * 5000
    out = f.numbers_in("total " + run + " end")
    assert out == [(Fraction(sum(7 * 10 ** k for k in range(5000))), 6, 5006)]
    assert f.numbers_in("-" + run)[0][0] == -sum(7 * 10 ** k for k in range(5000))
    mixed = "1" * 4500 + "." + "5" * 100
    value = f.numbers_in(mixed)[0][0]
    assert value == Fraction(sum(10 ** k for k in range(4500)) * 10 ** 100 + 5 * (10 ** 100 - 1) // 9, 10 ** 100)
    assert f.numbers_in("1,234,567 and 12.5") == [(Fraction(1234567), 0, 9), (Fraction("12.5"), 14, 18)]


def test_the_longest_readable_run_and_the_first_unreadable_one():
    at_limit = "9" * f.MAX_RUN_DIGITS
    assert f.numbers_in(at_limit)[0][0] == 10 ** f.MAX_RUN_DIGITS - 1
    over = "9" * (f.MAX_RUN_DIGITS + 1)
    assert f.numbers_in(over) == [(None, 0, len(over))]
    assert f.numbers_in("1" * 19990 + "." + "2" * 10)[0][0] is not None                  # the point is not a digit
    assert f.numbers_in("1" * 19990 + "." + "2" * 11) == [(None, 0, 20002)]
    assert f.numbers_in("-" + over)[0][0] is None
    assert f.numbers_in("\u00b2" * 4500)[0][0] == sum(2 * 10 ** k for k in range(4500))        # superscript digits are read the same way
    assert f.numbers_in("\u00b2" * (f.MAX_RUN_DIGITS + 1))[0][0] is None
    assert f.numbers_in("-" + "\u00b2" * (f.MAX_RUN_DIGITS + 1))[0][0] is None and f.numbers_in("-\u00b2")[0][0] == -2
    assert f.numbers_in("x " + "\u0663" * 4400)[0][0] == sum(3 * 10 ** k for k in range(4400))    # Arabic-Indic digits too


def test_check_numbers_never_raises_on_a_huge_run_and_reports_it():
    run = "1" * 5000
    assert f.check_numbers("it is " + run, ["the file says " + run])["ok"] is True          # the same long figure supports itself
    assert f.check_numbers("it is " + run, ["nothing"])["findings"][0]["code"] == "unsupported_number"
    over = "1" * (f.MAX_RUN_DIGITS + 1)
    out = f.check_numbers("it is " + over, ["the file says " + over])
    assert out["ok"] is False and out["checked"] == 1
    assert out["findings"] == [{"code": "unreadable_number", "text": over[:40], "position": 6}]
    assert f.check_numbers("it is 5", ["the file says " + over + " and 5"])["ok"] is True      # an unreadable figure in the evidence supports nothing and breaks nothing


def test_convert_refuses_units_that_are_not_text():
    for odd in ([], {}, None, 5, ["m"], ("m",), {"m": 1}, 2.5):
        assert f.convert("1", odd, "m") == {"ok": False, "error": "unknown_unit"}
        assert f.convert("1", "m", odd) == {"ok": False, "error": "unknown_unit"}
    assert f.convert("1", "km", "m")["exact"] == "1000"
