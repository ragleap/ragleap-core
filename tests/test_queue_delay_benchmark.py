"""Offline benchmark tests: timestamp fixtures are not throughput measurements."""

from pathlib import Path
import importlib.util
import json

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "benchmarks" / "queue_delay.py"
SPEC = importlib.util.spec_from_file_location("queue_delay_bench", SCRIPT)
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)


def job(id, status="finished", started="2026-12-31T12:00:02Z", enqueued="2026-12-31T12:00:00Z"):
    return {"id": id, "status": status, "started_at": started, "enqueued_at": enqueued}


def batch(*records, submitted=None):
    return {"submitted_job_ids": submitted if submitted is not None else [r["id"] for r in records],
            "jobs": list(records)}


def test_denominators_and_nearest_rank():
    result = bench.summarize(batch(
        job("a"), job("b", "failed", "2026-12-31T12:00:06Z"),
        job("c", "queued", None), job("d", "started", "2026-12-31T07:00:04-05:00"),
        job("e", "stopped", None), job("f", "canceled", None),
        submitted=["a", "b", "c", "d", "e", "f", "missing"],
    ))
    assert result == {
        "submitted": 7, "observed": 6, "missing": 1, "started": 3,
        "finished": 1, "failed": 1, "unfinished": 2,
        "stopped": 1, "canceled": 1, "queue_delay_seconds": {"p50": 4, "p95": 6},
    }


def test_no_started_jobs_is_null_not_zero():
    result = bench.summarize(batch(job("a", "queued", None), job("b", "scheduled", None)))
    assert result["started"] == 0
    assert result["queue_delay_seconds"] == {"p50": None, "p95": None}


@pytest.mark.parametrize("data", [
    batch(job("a"), job("a")),
    batch(job("a"), job("a"), submitted=["a", "b"]),
    batch(job("a"), submitted=["b"]),
    batch(job("a", "invalid")),
    batch(job("a", "finished", None)),
    batch(job("a", "started", None)),
    batch(job("a", "queued")),
    batch(job("a", started="2026-12-31T11:59:59Z")),
    batch(job("a", started="2026-12-31T12:00:02")),
    batch(job("a", enqueued=None)),
    batch(),
])
def test_invalid_records_fail_closed(data):
    with pytest.raises(ValueError):
        bench.summarize(data)


@pytest.mark.parametrize("record,code", [
    (job("a"), 0),
    (job("a", "failed"), 1),
    (job("a", "queued", None), 1),
    (job("a", "stopped", None), 1),
])
def test_cli_output_and_exit_code(tmp_path, capsys, record, code):
    path = tmp_path / "batch.json"
    path.write_text(json.dumps(batch(record)), encoding="utf-8")
    assert bench.main([str(path), "--revision", "fixture", "--setup", "synthetic fixture"]) == code
    result = json.loads(capsys.readouterr().out)
    assert result["revision"] == "fixture"
    assert result["server_setup"] == "synthetic fixture"
    assert result["submitted"] == 1


def test_missing_record_cli(tmp_path, capsys):
    path = tmp_path / "batch.json"
    path.write_text(json.dumps(batch(submitted=["a"])), encoding="utf-8")
    assert bench.main([str(path), "--revision", "fixture", "--setup", "fixture"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["missing"] == 1
