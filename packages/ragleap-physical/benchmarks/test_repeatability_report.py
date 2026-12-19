"""The cross-run summary reports differences without overstating repeatability."""
import json

import pytest

from repeatability_report import load_reports, render_table


def report(*, runner, fingerprint, model="a" * 64, steps=100, exact=True):
    return {
        "runner": runner,
        "platform": "platform-" + runner,
        "processor": "processor-" + runner,
        "machine": "x86_64",
        "python": "3.13.0",
        "mujoco": "4.1.0",
        "model_sha256": model,
        "seed": 7,
        "steps": steps,
        "sha256": [fingerprint * 64],
        "exact_within_environment": exact,
    }


def test_table_marks_a_different_platform_fingerprint_without_failing():
    first, second = report(runner="linux", fingerprint="a"), report(runner="windows", fingerprint="b")

    table = render_table([first, second])

    assert "baseline" in table
    assert "differs from baseline" in table
    assert "b" * 64 in table
    assert "not treated as failures" in table


def test_table_does_not_compare_different_model_or_inputs():
    first = report(runner="linux", fingerprint="a")
    second = report(runner="macos", fingerprint="b", steps=99)

    table = render_table([first, second])

    assert table.count("| baseline |") == 2
    assert "Comparisons are grouped by normalized model, inputs, Python version and MuJoCo version." in table


def test_table_reports_non_repeatability_within_one_runner():
    unstable = report(runner="linux", fingerprint="a", exact=False)

    assert "not repeatable within runner" in render_table([unstable])


def test_loader_rejects_a_report_without_required_fingerprint_fields(tmp_path):
    (tmp_path / "repeatability-linux.json").write_text(
        json.dumps({"python": "3.13.0", "sha256": ["a" * 64]}),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="missing fields"):
        load_reports(tmp_path)


def test_loader_rejects_malformed_fingerprints(tmp_path):
    invalid = report(runner="linux", fingerprint="a")
    invalid["sha256"] = ["not-a-fingerprint"]
    (tmp_path / "repeatability-linux.json").write_text(json.dumps(invalid), encoding="utf-8")

    with pytest.raises(ValueError, match="invalid SHA-256"):
        load_reports(tmp_path)
