"""The scan gate remains strict, and only safe finding metadata reaches the job summary."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/ragleap_plugin_scan_summary.py"
WORKFLOW = ROOT / ".github/workflows/hol-plugin-scanner.yml"
MARKER = "synthetic private marker -- never display this"


class PluginScanSummaryTests(unittest.TestCase):
    def render(self, payload, *, raw=False, missing=False):
        with tempfile.TemporaryDirectory() as temp:
            report = Path(temp) / "report.json"
            summary = Path(temp) / "summary.md"
            if not missing:
                report.write_text(payload if raw else json.dumps(payload), encoding="utf-8")
            summary.write_text("Existing summary\n", encoding="utf-8")
            process = subprocess.run(
                [sys.executable, "-I", str(SCRIPT), str(report)],
                env={**os.environ, "GITHUB_STEP_SUMMARY": str(summary)},
                capture_output=True, text=True, check=False,
            )
            return process, summary.read_text(encoding="utf-8")

    def test_finding_metadata_only_and_all_severities(self):
        findings = [
            {
                "ruleId": "SEC-001", "severity": "high",
                "filePath": ".github/workflows/ci.yml", "lineNumber": 15,
                "title": MARKER, "description": MARKER,
                "remediation": MARKER, "source": MARKER,
                "explanation": {"summary": MARKER},
            },
            {"ruleId": "quality/readme", "severity": "medium", "filePath": "README.md"},
            {"ruleId": "policy-check", "severity": "low"},
            {"ruleId": "additional-check", "severity": "info", "filePath": "docs/resource file.md"},
        ]
        process, summary = self.render({
            "schema_version": "scan-result.v1", "score": 84, "scope": "repository",
            "findings": findings, "packages": [MARKER], "summary": {"message": MARKER},
        })
        self.assertEqual(process.returncode, 0)
        self.assertTrue(summary.startswith("Existing summary\n"))
        for value in ("SEC-001", "high", ".github/workflows/ci.yml", "15",
                      "quality/readme", "medium", "README.md", "policy-check",
                      "low", "additional-check", "info", "docs/resource file.md", "84/100"):
            self.assertIn(value, summary)
        self.assertNotIn(MARKER, summary + process.stdout + process.stderr)

    def test_control_characters_markup_and_external_paths_are_not_rendered(self):
        findings = [
            {"ruleId": "safe-rule", "severity": "high",
             "filePath": p, "lineNumber": True}
            for p in ("/etc/private", "../private", "C:\\private",
                      "bad\n::error::injected", "a|b", "<script>", "`broken", "a/../b")
        ]
        findings.append({"ruleId": "bad\n::error::injected", "severity": MARKER,
                         "filePath": {"malformed": MARKER}, "lineNumber": MARKER})
        process, summary = self.render({"schema_version": "scan-result.v1", "findings": findings})
        self.assertEqual(process.returncode, 0)
        self.assertIn("safe-rule", summary)
        self.assertIn("withheld", summary)
        for value in ("/etc/private", "../private", "C:\\private", "injected",
                      "a|b", "<script>", "`broken", MARKER):
            self.assertNotIn(value, summary + process.stdout + process.stderr)

    def test_zero_findings_is_distinct_from_missing_or_invalid_report(self):
        process, summary = self.render({"schema_version": "scan-result.v1", "findings": []})
        self.assertEqual(process.returncode, 0)
        self.assertIn("No findings", summary)
        for payload, raw, missing in (("", False, True), (MARKER, True, False),
                                      ({"findings": []}, False, False),
                                      ({"schema_version": "scan-result.v1", "findings": MARKER}, False, False)):
            process, summary = self.render(payload, raw=raw, missing=missing)
            self.assertEqual(process.returncode, 0)
            self.assertIn("unavailable", summary)
            self.assertNotIn("No findings", summary)
            self.assertNotIn(MARKER, summary + process.stdout + process.stderr)

    def test_summary_size_is_bounded_and_truncation_disclosed(self):
        findings = [{"ruleId": "rule-x", "severity": "high", "filePath": "a" * 512}
                    for _ in range(1200)]
        process, summary = self.render({"schema_version": "scan-result.v1", "findings": findings})
        self.assertEqual(process.returncode, 0)
        self.assertLess(len(summary.encode("utf-8")), 1024 * 1024)
        self.assertIn("200 additional findings omitted", summary)

    def test_workflow_keeps_existing_scan_gate_and_reports_after_failure(self):
        workflow = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
        self.assertEqual(workflow["permissions"], {"contents": "read"})
        steps = workflow["jobs"]["scan"]["steps"]
        scan = next(step for step in steps if "ai-plugin-scanner-action@" in step.get("uses", ""))
        self.assertEqual(scan["with"]["min_score"], 80)
        self.assertEqual(scan["with"]["fail_on_severity"], "high")
        self.assertFalse(scan.get("continue-on-error", False))
        self.assertEqual(scan["with"]["format"], "json")
        self.assertEqual(scan["with"]["output"], "${{ runner.temp }}/ragleap-plugin-scan.json")
        self.assertIn(scan["with"]["write_step_summary"], (False, "false"))
        self.assertIn(scan["with"]["pr_comment"], ("off", False))
        summary = next(step for step in steps if str(SCRIPT.name) in step.get("run", ""))
        self.assertGreater(steps.index(summary), steps.index(scan))
        self.assertEqual(summary["if"], "${{ !cancelled() && (steps.scan.outcome == 'success' || steps.scan.outcome == 'failure') }}")
        self.assertIn('python3 -I', summary["run"])
        self.assertEqual(summary["env"]["SCAN_REPORT"], scan["with"]["output"])
        self.assertFalse(any("upload-artifact@" in step.get("uses", "") for step in steps))


if __name__ == "__main__":
    unittest.main()
