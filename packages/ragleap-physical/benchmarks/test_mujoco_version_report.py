"""MuJoCo version comparison must reject mismatched inputs and versions."""
import json

import pytest

from mujoco_version_report import load_reports, render_table


def report(version, *, fingerprint, python="3.13.11", platform="Linux-6.8.0", seed=7, steps=100):
    return {
        "python": python,
        "mujoco": version,
        "platform": platform,
        "seed": seed,
        "steps": steps,
        "runs": 3,
        "sha256": [fingerprint * 64] * 3,
        "exact_within_environment": True,
    }


def test_table_reports_version_drift_for_identical_inputs():
    old = report("3.17.0", fingerprint="a")
    new = report("4.2.0", fingerprint="b")

    table = render_table([old, new])

    assert "3.17.0" in table
    assert "4.2.0" in table
    assert "differs from baseline" in table
    assert "b" * 64 in table


def test_table_does_not_compare_different_python_or_inputs():
    first = report("3.17.0", fingerprint="a")
    second = report("4.2.0", fingerprint="b", python="3.12.9")

    table = render_table([first, second])

    assert "not comparable" in table


def test_loader_rejects_a_report_for_the_wrong_version(tmp_path):
    data = report("3.17.0", fingerprint="a")
    (tmp_path / "mujoco-version-4.2.0.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="expected MuJoCo 4.2.0"):
        load_reports(tmp_path)


def test_loader_rejects_invalid_fingerprints(tmp_path):
    data = report("3.17.0", fingerprint="a")
    data["sha256"] = ["invalid"] * 3
    (tmp_path / "mujoco-version-3.17.0.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="invalid SHA-256"):
        load_reports(tmp_path)
