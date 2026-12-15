import unittest
from fractions import Fraction

from core.court.intervals import combine_intervals


def interval(low, high, source="ledger:E1"):
    return {"low": low, "high": high, "source": source}


class IntervalTests(unittest.TestCase):
    def test_operations_enclose_endpoints(self):
        for operator, expected in [
            ("+", ("0", "8")), ("-", ("-7", "1")),
            ("*", ("-10", "15")), ("/", ("-1", "3/2")),
        ]:
            with self.subTest(operator=operator):
                result = combine_intervals(
                    interval(-2, 3), interval(2, 5, "ledger:E2"), operator
                )
                self.assertTrue(result["ok"])
                self.assertEqual((result["low"], result["high"]), expected)
                self.assertEqual(result["inputs"][1]["source"], "ledger:E2")
                self.assertTrue(result["assumptions"])

    def test_exact_fraction_and_negative_divisor(self):
        result = combine_intervals(interval("1/3", "1/3"), interval(-2, -1), "/")
        self.assertEqual((result["low"], result["high"]), ("-1/3", "-1/6"))

    def test_invalid_inputs(self):
        for left, right, operator, code in [
            (None, interval(1, 2), "+", "bad_interval"),
            (interval(1, 2, " "), interval(1, 2), "+", "bad_source"),
            (interval(2, 1), interval(1, 2), "+", "bad_bounds"),
            (interval(1.2, 2), interval(1, 2), "+", "bad_bounds"),
            (interval(1, 2), interval(-1, 0), "/", "divisor_contains_zero"),
            (interval(1, 2), interval(0, 1), "/", "divisor_contains_zero"),
            (interval(1, 2), interval(1, 2), [], "unknown_operation"),
            (interval(0, Fraction(2**6000)), interval(1, 2), "+", "bounds_too_large"),
        ]:
            with self.subTest(code=code):
                self.assertEqual(
                    combine_intervals(left, right, operator),
                    {"ok": False, "error": code},
                )

    def test_published_numeric_example(self):
        # Neumaier, Interval Methods for Systems of Equations, Cambridge UP, section 1.2.
        source = "https://beckassets.blob.core.windows.net/product/readingsample/387361/9780521331968_excerpt_001.pdf#page=8"
        result = combine_intervals(interval(1, 2, source), interval(3, 4, source), "+")
        self.assertEqual((result["low"], result["high"]), ("4", "6"))
        result = combine_intervals(interval(1, 2, source), interval(-1, 2, source), "/")
        self.assertEqual(result, {"ok": False, "error": "divisor_contains_zero"})
