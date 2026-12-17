"""Synthetic checks for opt-in unit-bearing interval arithmetic."""
import unittest
from fractions import Fraction
from itertools import product

from core.court.dimensions import combine_dimensioned_intervals
from core.court.forensics import MAX_BITS, convert


def interval(low, high, unit, source="synthetic:p1"):
    return dict(low=low, high=high, unit=unit, source=source)


class TestDimensionedIntervals(unittest.TestCase):
    def test_mixed_units_use_larger_input_unit_in_either_order(self):
        cm = interval("2.0", 2, "cm", " specimen A, p. 2 ")
        m = interval(30, 30, "m", "specimen B, line 4")
        for first, second in ((cm, m), (m, cm)):
            with self.subTest(first=first):
                result = combine_dimensioned_intervals(first, second, "+")
                self.assertTrue(result["ok"])
                self.assertEqual((result["dimension"], result["unit"]), ("length", "m"))
                self.assertEqual((result["low"], result["high"]), ("1501/50", "1501/50"))
                self.assertEqual(result["inputs"], [
                    {**item, "low": str(Fraction(item["low"])), "high": str(Fraction(item["high"]))}
                    for item in (first, second)
                ])

    def test_closed_bounds_match_all_pairs_of_interior_and_endpoint_values(self):
        cm = interval(-225, 475, "cm")
        m = interval("-9/4", "5/3", "m")
        cm_points = [Fraction(-9, 4), Fraction(0), Fraction(19, 4)]
        m_points = [Fraction(-9, 4), Fraction(0), Fraction(5, 3)]
        for operation, reverse in product("+-", (False, True)):
            a, b = (m_points, cm_points) if reverse else (cm_points, m_points)
            values = [x + y if operation == "+" else x - y for x, y in product(a, b)]
            first, second = (m, cm) if reverse else (cm, m)
            result = combine_dimensioned_intervals(first, second, operation)
            self.assertEqual((result["low"], result["high"]), (str(min(values)), str(max(values))))

    def test_exact_factors_for_other_dimensions_and_nonterminating_output(self):
        cases = [
            (interval(1, 1, "lb"), interval(1, 1, "kg"), "mass", "kg", "145359237/100000000"),
            (interval(60, 120, "s"), interval(1, 2, "min"), "time", "min", "2"),
            (interval("1/3", "1/3", "mm"), interval(0, 0, "ft"), "length", "ft", "5/4572"),
            (interval(0, 0, "day"), interval("1", "1", "h"), "time", "day", "1/24"),
        ]
        for a, b, dimension, unit, low in cases:
            with self.subTest(unit=unit):
                result = combine_dimensioned_intervals(a, b, "+")
                self.assertEqual((result["dimension"], result["unit"], result["low"]), (dimension, unit, low))

    def test_rejects_mismatch_unknown_compound_or_untrusted_unit_labels(self):
        base = interval(1, 2, "m")
        for label in ("kg", "s", "unknown", "m/s", "mph", "M", " m", "ｍ", "K", "m\n", "", None, ["m"]):
            with self.subTest(label=label):
                error = "dimension_mismatch" if label in ("kg", "s") else "unknown_unit"
                self.assertEqual(
                    combine_dimensioned_intervals(base, interval(1, 2, label), "+"),
                    {"ok": False, "error": error},
                )
        for operation in ("*", "/", None, ["+"]):
            self.assertEqual(combine_dimensioned_intervals(base, base, operation)["error"], "unknown_operation")

    def test_rejects_invalid_or_oversized_bounds_and_missing_locators(self):
        base = interval(0, 1, "m")
        for invalid in (None, True, 0.5, "½", "1_000", "١", "1e0", ".", "1/0", "2/3/4", "0" * 401):
            with self.subTest(invalid=invalid):
                self.assertEqual(combine_dimensioned_intervals(interval(invalid, 2, "m"), base, "+")["error"],
                                 "bad_bounds")
        self.assertEqual(combine_dimensioned_intervals(interval(3, 2, "m"), base, "+")["error"], "bad_bounds")
        bound = 1 << (MAX_BITS // 4)
        self.assertEqual(combine_dimensioned_intervals(interval(bound, bound, "m"), base, "+")["error"],
                         "bounds_too_large")
        for locator in ("", " \t", "x" * 501, None):
            self.assertEqual(combine_dimensioned_intervals(interval(0, 1, "m", locator), base, "+")["error"],
                             "bad_source")
        self.assertEqual(combine_dimensioned_intervals(None, base, "+")["error"], "bad_interval")

    def test_valid_ascii_bound_forms_and_equal_units(self):
        result = combine_dimensioned_intervals(interval(" -.5 ", "+1.", "m"),
                                               interval(Fraction(1, 3), "+2/3", "m"), "+")
        self.assertEqual((result["low"], result["high"], result["unit"]), ("-1/6", "5/3", "m"))

    def test_existing_scalar_conversion_contract(self):
        self.assertEqual(convert(2, "cm", "m"), {"ok": True, "kind": "length", "exact": "1/50", "decimal": "0.02"})
