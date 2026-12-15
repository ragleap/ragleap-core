"""Known-answer synthetic checks for draft court-pack arithmetic."""

import unittest

from core.court.pack_arithmetic import compare_counts, compare_recorded_items, reconcile_minor_units


class CountTest(unittest.TestCase):
    def test_known_counts(self):
        out = compare_counts(2, 10, 1, 10)
        self.assertTrue(out["ok"])
        self.assertEqual(out["group_a"]["proportion"], "1/5")
        self.assertEqual(out["proportion_difference"], "1/10")
        self.assertEqual(out["proportion_ratio"], "2")
        self.assertEqual(out["odds_ratio"], "9/4")

    def test_no_baseline_event(self):
        out = compare_counts(1, 4, 0, 4)
        self.assertIsNone(out["proportion_ratio"])
        self.assertIsNone(out["odds_ratio"])

    def test_no_baseline_non_event(self):
        out = compare_counts(1, 4, 4, 4)
        self.assertEqual(out["proportion_ratio"], "1/4")
        self.assertIsNone(out["odds_ratio"])

    def test_negative_difference(self):
        self.assertEqual(compare_counts(1, 10, 2, 10)["proportion_difference"], "-1/10")

    def test_refuses_bad_counts(self):
        for inputs, error in [
            ((1, 0, 1, 3), "empty_group"),
            ((2, 1, 1, 3), "events_exceed_total"),
            ((True, 4, 1, 3), "invalid_count"),
            ((-1, 4, 1, 3), "invalid_count"),
            ((1, 10**16, 1, 3), "invalid_count"),
        ]:
            with self.subTest(inputs=inputs):
                self.assertEqual(compare_counts(*inputs), {"ok": False, "error": error})


class TotalsTest(unittest.TestCase):
    def test_signed_sum_and_true_difference(self):
        out = reconcile_minor_units([120, -30, 12], 105, "USD")
        self.assertEqual(out["entry_count"], 3)
        self.assertEqual(out["observed_minor_units"], 102)
        self.assertEqual(out["difference_minor_units"], -3)
        self.assertIn("not evidence of fraud", out["limitation"])

    def test_exact_integer_and_order_independence(self):
        self.assertEqual(
            reconcile_minor_units([10**15, 1, -(10**15)], 1, "INR"),
            reconcile_minor_units([-(10**15), 10**15, 1], 1, "INR"),
        )
        self.assertEqual(reconcile_minor_units([1, -1], 0, "INR")["difference_minor_units"], 0)

    def test_rejects_wrong_types_and_size(self):
        for entries, expected, unit, error in [
            ([], 0, "USD", "invalid_entries"),
            ([0] * 2001, 0, "USD", "invalid_entries"),
            ([True], 1, "USD", "invalid_amount"),
            ([1.1], 1, "USD", "invalid_amount"),
            ([1], 10**16, "USD", "invalid_amount"),
            ([1], 1, "usd", "invalid_unit"),
            ([1], 1, "ÅBC", "invalid_unit"),
        ]:
            with self.subTest(error=error):
                self.assertEqual(
                    reconcile_minor_units(entries, expected, unit), {"ok": False, "error": error}
                )


class RecordMatchingTest(unittest.TestCase):
    def test_matched_unpaired_and_stable_order(self):
        left = [
            {"record_id": "d", "minor_units": 0},
            {"record_id": "b", "minor_units": 150},
            {"record_id": "a", "minor_units": 2},
        ]
        right = [
            {"record_id": "c", "minor_units": 2},
            {"record_id": "b", "minor_units": 100},
            {"record_id": "a", "minor_units": 2},
        ]
        out = compare_recorded_items(left, right, "USD")
        assert out == compare_recorded_items(left[::-1], right[::-1], "USD")
        assert out["matched_count"] == 2
        assert out["unpaired_left"] == ["d"]
        assert out["unpaired_right"] == ["c"]
        assert out["differences"] == [{"record_id": "b", "left_minus_right_minor_units": 50}]

    def test_duplicates_rejected_not_silently_overwritten(self):
        row = {"record_id": "a", "minor_units": 2}
        assert compare_recorded_items([row, row], [], "USD") == {
            "ok": False, "error": "duplicate_record_id",
        }

    def test_bad_record_shapes_fail_closed(self):
        for row in [
            {"record_id": " a", "minor_units": 2},
            {"record_id": "a", "minor_units": True},
            {"record_id": "a", "minor_units": 2, "unknown": 0},
        ]:
            assert compare_recorded_items([row], [], "USD") == {
                "ok": False, "error": "invalid_record",
            }
