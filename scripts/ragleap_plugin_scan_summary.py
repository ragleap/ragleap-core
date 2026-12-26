"""Project the HOL scanner's JSON report onto safe job-summary metadata.

Do not render scanner messages, remediation, evidence or matched source text:
those fields may contain secrets or untrusted markup from the scanned tree.
The scanner step, not this display helper, determines the scan verdict.
"""
import json
import os
from pathlib import Path
import re
import sys

RULE_ID = re.compile(r"[A-Za-z0-9._:/-]{1,128}")
REPO_PATH = re.compile(r"[A-Za-z0-9._/ -]{1,512}")
SEVERITIES = {"critical", "high", "medium", "low", "info"}
# Keep the GitHub Actions per-step summary below its 1 MiB size limit.
MAX_ROWS = 1000


def _rule(value):
    if isinstance(value, str) and RULE_ID.fullmatch(value):
        return f"`{value}`"
    return "withheld"


def _location(finding):
    path = finding.get("filePath")
    if not path:
        return "not reported"
    if (not isinstance(path, str) or not REPO_PATH.fullmatch(path)
            or path.startswith("/") or ".." in path.split("/")):
        return "withheld"
    line = finding.get("lineNumber")
    if type(line) is int and 0 < line <= 1_000_000_000:
        return f"`{path}:{line}`"
    return f"`{path}`"


def render(report):
    """Display only the documented scan-result.v1 finding identity fields."""
    lines = ["", "## HOL AI Plugin Scanner — finding locations", ""]
    if (not isinstance(report, dict) or report.get("schema_version") != "scan-result.v1"
            or not isinstance(report.get("findings"), list)):
        lines.append("Structured scan report unavailable or invalid; check the scanner step for its failure status.")
        return "\n".join(lines) + "\n"

    score = report.get("score")
    if type(score) is int and 0 <= score <= 100:
        lines.append(f"- Score: {score}/100")
    findings = report["findings"]
    lines.append(f"- Findings: {len(findings)}")
    lines.extend(["", "The scan gate is unchanged. Source text and finding descriptions are intentionally omitted.", ""])
    if not findings:
        lines.append("No findings reported.")
    else:
        lines.extend(["| Rule ID | Severity | Repository file and line |", "| --- | --- | --- |"])
        for finding in findings[:MAX_ROWS]:
            if not isinstance(finding, dict):
                lines.append("| withheld | withheld | withheld |")
                continue
            severity = finding.get("severity")
            if not isinstance(severity, str) or severity not in SEVERITIES:
                severity = "withheld"
            lines.append(f"| {_rule(finding.get('ruleId'))} | {severity} | {_location(finding)} |")
        if len(findings) > MAX_ROWS:
            lines.extend(["", f"{len(findings) - MAX_ROWS} additional findings omitted to fit the job summary."])
    return "\n".join(lines) + "\n"


def main(argv=None):
    """Append a redacted report even when the scanner has already failed."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or not os.environ.get("GITHUB_STEP_SUMMARY"):
        print("Expected a scanner report path and GITHUB_STEP_SUMMARY.", file=sys.stderr)
        return 1
    try:
        report = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        # Do not print parser exceptions: they can include raw report content.
        report = None
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
        summary.write(render(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
