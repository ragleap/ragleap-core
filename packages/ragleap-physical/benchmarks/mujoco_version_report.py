"""Compare repeatability reports from pinned MuJoCo releases."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

_CONTEXT = ("python", "seed", "steps", "runs")


def load_reports(directory: Path) -> list[dict[str, Any]]:
    """Load reports and ensure the installed version matches the matrix entry."""
    reports = []
    for path in sorted(directory.glob("mujoco-version-*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        required = (
            "python", "mujoco", "platform", "seed", "steps", "runs",
            "sha256", "exact_within_environment",
        )
        missing = [key for key in required if key not in report]
        if missing:
            raise ValueError(f"{path.name} is missing fields: {', '.join(missing)}")
        expected_version = path.stem.removeprefix("mujoco-version-")
        if report["mujoco"] != expected_version:
            raise ValueError(
                f"{path.name} expected MuJoCo {expected_version}, got {report['mujoco']}"
            )
        hashes = report["sha256"]
        if not isinstance(hashes, list) or len(hashes) != report["runs"] or not all(
            isinstance(value, str)
            and len(value) == 64
            and all(character in "0123456789abcdef" for character in value.lower())
            for value in hashes
        ):
            raise ValueError(f"{path.name} has invalid SHA-256 fingerprints")
        report["runner"] = expected_version
        reports.append(report)
    return reports


def _platform_family(report: dict[str, Any]) -> str:
    return str(report["platform"]).split("-", 1)[0]


def _cell(value: Any) -> str:
    return str(value).replace("|", "\\|").replace("\n", " ")


def render_table(reports: list[dict[str, Any]]) -> str:
    """Render version fingerprints; compare only matching Python and inputs."""
    if not reports:
        return "No MuJoCo version reports were produced."

    baseline = reports[0]
    lines = [
        "### MuJoCo version drift",
        "",
        "Hashes describe the sampled trajectory only. Comparisons require the same Python, platform family, seed, step count and run count.",
        "",
        "| MuJoCo | Python | Platform | Runs | Repeatable within version | SHA-256 fingerprint | Comparison |",
        "|---|---|---|---:|---|---|---|",
    ]
    for index, report in enumerate(reports):
        same_context = (
            all(report[key] == baseline[key] for key in _CONTEXT)
            and _platform_family(report) == _platform_family(baseline)
        )
        if not report["exact_within_environment"]:
            comparison = "not repeatable within version"
        elif index == 0:
            comparison = "baseline"
        elif not same_context:
            comparison = "not comparable"
        elif report["sha256"][0] == baseline["sha256"][0]:
            comparison = "matches baseline"
        else:
            comparison = "differs from baseline"
        lines.append(
            "| " + " | ".join(
                _cell(value) for value in (
                    report["mujoco"], report["python"], report["platform"],
                    report["runs"], report["exact_within_environment"],
                    report["sha256"][0], comparison,
                )
            ) + " |"
        )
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
