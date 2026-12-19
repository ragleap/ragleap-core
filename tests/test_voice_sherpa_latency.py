import unittest

from benchmarks.voice.sherpa_worker_latency import plan_cuts, summarize, validate_report


class PlanCutsTests(unittest.TestCase):
    def test_cuts_are_exact_consecutive_and_cycle_lengths(self):
        cuts = plan_cuts(100, (1, 2), 2, 10)
        self.assertEqual(
            [(c["length_s"], c["index"]) for c in cuts],
            [(1, 0), (2, 0), (1, 1), (2, 1)],
        )
        self.assertEqual(
            [(c["start"], c["end"]) for c in cuts],
            [(0, 10), (10, 30), (30, 40), (40, 60)],
        )

    def test_rejects_too_little_audio(self):
        with self.assertRaisesRegex(ValueError, "not enough audio"):
            plan_cuts(25, (1, 2), 1, 10)


class SummarizeTests(unittest.TestCase):
    def test_median_min_max_per_length(self):
        rows = [{"length_s": 3, "seconds": s} for s in (0.3, 0.1, 0.2)] + [
            {"length_s": 10, "seconds": 1.0}
        ]
        result = summarize(rows)
        self.assertEqual(
            result["3"],
            {
                "n": 3,
                "median_s": 0.2,
                "min_s": 0.1,
                "max_s": 0.3,
                "median_per_audio_second": 0.0667,
            },
        )
        self.assertEqual(result["10"]["median_per_audio_second"], 0.1)

    def test_rejects_empty_and_invalid_times(self):
        with self.assertRaisesRegex(ValueError, "at least one"):
            summarize([])
        with self.assertRaisesRegex(ValueError, "non-negative"):
            summarize([{"length_s": 3, "seconds": float("nan")}])


class ValidateReportTests(unittest.TestCase):
    def _report(self):
        row = {"length_s": 3, "seconds": 0.2, "text_characters": 12}
        return {
            "schema_version": 1,
            "status": "completed",
            "hardware": {},
            "software": {},
            "dataset": {},
            "model": {},
            "load_average": [],
            "results": {"first_call": [row], "warm": [row]},
        }

    def test_accepts_complete_report(self):
        validate_report(self._report())

    def test_rejects_missing_rows_and_empty_decodes(self):
        report = self._report()
        report["results"]["warm"] = []
        with self.assertRaisesRegex(ValueError, "warm rows"):
            validate_report(report)
        report = self._report()
        report["results"]["first_call"] = [
            {"length_s": 3, "seconds": 0.2, "text_characters": 0}
        ]
        with self.assertRaisesRegex(ValueError, "empty decode"):
            validate_report(report)


if __name__ == "__main__":
    unittest.main()
