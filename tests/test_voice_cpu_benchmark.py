import unittest

from benchmarks.voice.cpu_speech_benchmark import aggregate_rows, validate_report


class AggregateRowsTests(unittest.TestCase):
    def test_pooled_rtf_is_duration_weighted(self):
        result = aggregate_rows(
            [
                {"inference_seconds": 10, "audio_seconds": 2},
                {"inference_seconds": 3, "audio_seconds": 6},
            ]
        )
        self.assertEqual(result["pooled_rtf"], 1.625)
        self.assertEqual(result["pooled_rtf_excluding_first_clip"], 0.5)

    def test_rejects_empty_audio_and_non_finite_times(self):
        with self.assertRaisesRegex(ValueError, "audio_seconds"):
            aggregate_rows([{"inference_seconds": 1, "audio_seconds": 0}])
        with self.assertRaisesRegex(ValueError, "finite"):
            aggregate_rows([{"inference_seconds": float("nan"), "audio_seconds": 1}])

    def test_rejects_empty_result_set(self):
        with self.assertRaisesRegex(ValueError, "at least one"):
            aggregate_rows([])


class ReportValidationTests(unittest.TestCase):
    def _report(self, engine="whisper"):
        result = {
            "clips": [
                {"inference_seconds": 1.0, "audio_seconds": 2.0},
                {"inference_seconds": 2.0, "audio_seconds": 3.0},
            ]
        }
        result["summary"] = aggregate_rows(result["clips"])
        if engine == "kokoro":
            result["time_to_first_audio_seconds"] = 2.5
        return {
            "schema_version": 1,
            "engine": engine,
            "status": "completed",
            "hardware": {},
            "software": {},
            "dataset": {},
            "model": {},
            "results": result,
        }

    def test_accepts_completed_cpu_engine_reports(self):
        validate_report(self._report("whisper"))
        validate_report(self._report("kokoro"))

    def test_kokoro_requires_time_to_first_audio(self):
        report = self._report("kokoro")
        report["results"]["time_to_first_audio_seconds"] = None
        with self.assertRaisesRegex(ValueError, "time to first audio"):
            validate_report(report)


if __name__ == "__main__":
    unittest.main()
