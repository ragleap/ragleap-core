"""Benchmark contract tests (simulation only)."""
import importlib.util
from pathlib import Path
import pytest

pytest.importorskip('mujoco')
spec = importlib.util.spec_from_file_location('b002_repeatability', Path(__file__).with_name('repeatability.py'))
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


def test_repeated_trajectory_exact():
    report = benchmark.measure(seed=7, steps=30, runs=3)
    assert report['exact_within_environment'] is True
    assert len(set(report['sha256'])) == 1
    assert report['model_sha256']
    assert report['machine']
    assert report['processor']


def test_trajectory_changes_with_steps():
    assert benchmark.fingerprint(benchmark.trajectory(7, 30)) != benchmark.fingerprint(benchmark.trajectory(7, 31))


def test_model_fingerprint_normalizes_line_endings(tmp_path):
    unix = tmp_path / 'unix.xml'
    windows = tmp_path / 'windows.xml'
    unix.write_bytes(b'<model>\n  <body/>\n</model>\n')
    windows.write_bytes(b'<model>\r\n  <body/>\r\n</model>\r\n')

    assert benchmark.model_fingerprint(unix) == benchmark.model_fingerprint(windows)


def test_bounded_runs():
    with pytest.raises(ValueError):
        benchmark.measure(steps=0)
    with pytest.raises(ValueError):
        benchmark.measure(runs=1)
