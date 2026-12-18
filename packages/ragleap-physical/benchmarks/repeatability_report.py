"""Build a conservative comparison table from repeatability JSON reports."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

_CONTEXT = ("seed", "steps", "model_sha256")


def load_reports(directory: Path) -> list[dict[str, Any]]:
    """Load and validate every report in a directory, sorted by filename."""
    reports = []
    for path in sorted(directory.glob("*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        required = (
            "python", "mujoco", "platform", "machine", "processor",
            "model_sha256", "seed", "steps", "sha256", "exact_within_environment",
        )
        missing = [key for key in required if key not in report]
        if missing:
            raise ValueError(f"{path.name} is missing fields: {', '.join(missing)}")
        hashes = report["sha256"]
        if not isinstance(hashes, list) or not hashes or not all(
            isinstance(value, str)
            and len(value) == 64
            and all(character in "0123456789abcdef" for character in value.lower())
            for value in hashes
        ):
            raise ValueError(f"{path.name} has invalid SHA-256 fingerprints")
        report["runner"] = path.stem.removeprefix("repeatability-")
        reports.append(report)
    return reports


def _cell(value: Any) -> str:
    """Escape values for a Markdown table cell."""
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_table(reports: list[dict[str, Any]]) -> str:
    """Render full fingerprints and compare only identical model/input contexts."""
    if not reports:
        return "No repeatability reports were produced by the matrix jobs."

    baseline = reports[0]
    comparable = all(
        all(report[key] == baseline[key] for key in _CONTEXT)
        for report in reports
    )
    baseline_hash = baseline["sha256"][0]
    lines = [
        "### Cross-platform repeatability",
        "",
        "These fingerprints describe the sampled trajectory only. Different hashes are reported, not treated as failures.",
        "",
        "| Runner | Platform | Processor | Machine | Python | MuJoCo | Model SHA-256 | Fingerprint | Comparison |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for index, report in enumerate(reports):
        if not comparable:
            comparison = "not comparable: model or inputs differ"
        elif not report["exact_within_environment"]:
            comparison = "not repeatable within runner"
        elif index == 0:
            comparison = "baseline"
        elif report["sha256"][0] == baseline_hash:
            comparison = "matches baseline"
        else:
            comparison = "differs from baseline"
        lines.append(
            "| " + " | ".join(
                _cell(value) for value in (
                    report["runner"], report["platform"], report["processor"],
                    report["machine"], report["python"], report["mujoco"],
                    report["model_sha256"], report["sha256"][0], comparison,
                )
            ) + " |"
        )
    if not comparable:
        lines.extend(("", "Reports used different seed, step count or model hash; no cross-run conclusion is drawn."))
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    table = render_table(load_reports(args.input))
    print(table)
    if args.output:
        with args.output.open("a", encoding="utf-8") as stream:
            stream.write(table + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
