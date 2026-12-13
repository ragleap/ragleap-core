"""Folder ingest failure warnings re-warn at intervals with a count (#1869), like audit/sso/users (#1755).

Unit tests: the schema check, the staging request and grant processing are faked, the clock is mocked
via time.monotonic, same approach as tests/test_users_warnings.py. No database or runner is touched.
"""
import logging
import sys
import time
import types

import core
from core import folder_ingest as fi

SECRET = "runner exploded carrying /home/owner/private-docs and token material"   # must never reach a warning line
POINTS = ("schema", "stage", "grant", "cycle")


def _reset(monkeypatch):
    monkeypatch.setenv("FOLDER_INGEST_ENABLED", "true")
    monkeypatch.setenv("SANDBOX_TOKEN", "tok")
    # main keeps a `_warned` set; the shared-helper shape replaces it with a FailureWarnings instance.
    if hasattr(fi, "_warned"):
        monkeypatch.setattr(fi, "_warned", set())
    if hasattr(fi, "_warnings"):
        for point in POINTS:
            fi._warnings.clear(point)
    fi._status.update(last_run=None, runner=None, schema_ready=None, grants=[])


def _fake_clock(monkeypatch, start=1000.0):
    now = [start]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    return now


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records
            if r.name == "core.folder_ingest" and r.levelno == logging.WARNING]


def _stage_modules(monkeypatch, post):
    """request_stage imports requests and core.file_access locally; replace both with fakes."""
    requests = types.ModuleType("requests")
    requests.post = post
    file_access = types.ModuleType("core.file_access")
    file_access._base = lambda: "http://runner"
    file_access._headers = lambda: {}
    monkeypatch.setitem(sys.modules, "requests", requests)
    monkeypatch.setitem(sys.modules, "core.file_access", file_access)
    monkeypatch.setattr(core, "file_access", file_access, raising=False)


def _broken_stage(monkeypatch):
    def post(*a, **k):
        raise RuntimeError(SECRET)

    _stage_modules(monkeypatch, post)


def _broken_grant(monkeypatch):
    monkeypatch.setattr(fi, "_schema_ready", lambda: True)
    monkeypatch.setattr(fi, "list_manifest_grants", lambda: ["docs"])

    def boom(grant, budget):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(fi, "_process_grant", boom)


def test_schema_warning_repeats_after_the_interval_with_the_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.folder_ingest")
    _reset(monkeypatch)
    now = _fake_clock(monkeypatch)
    monkeypatch.setattr(fi, "_schema_ready", lambda: False)
    assert fi.run_cycle(stage=False)["schema_ready"] is False   # first cycle: warns at once, never raises
    assert fi.run_cycle(stage=False)["schema_ready"] is False   # inside the interval: silent
    now[0] += 3601                                              # past the 3600s interval
    assert fi.run_cycle(stage=False)["schema_ready"] is False   # re-warns with the count
    first, second = _warnings(caplog)
    assert "db/schema.sql has not been applied" in first
    assert "since the last warning" not in first
    assert "2 failures since the last warning" in second


def test_schema_episode_ends_when_the_schema_is_ready(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.folder_ingest")
    _reset(monkeypatch)
    _fake_clock(monkeypatch)
    monkeypatch.setattr(fi, "_schema_ready", lambda: False)
    assert fi.run_cycle(stage=False)["schema_ready"] is False   # warns
    monkeypatch.setattr(fi, "_schema_ready", lambda: True)
    monkeypatch.setattr(fi, "list_manifest_grants", lambda: [])
    assert fi.run_cycle(stage=False)["schema_ready"] is True    # the schema is applied: episode ends
    monkeypatch.setattr(fi, "_schema_ready", lambda: False)
    assert fi.run_cycle(stage=False)["schema_ready"] is False   # missing again: warns at once, as a first warning
    first, second = _warnings(caplog)
    assert "since the last warning" not in second


def test_stage_warning_repeats_after_the_interval_with_the_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.folder_ingest")
    _reset(monkeypatch)
    now = _fake_clock(monkeypatch)
    _broken_stage(monkeypatch)
    assert fi.request_stage() is None        # first failure: warns, never raises
    assert fi.request_stage() is None        # inside the interval: silent
    now[0] += 3601                           # past the 3600s interval
    assert fi.request_stage() is None        # re-warns with the count
    first, second = _warnings(caplog)
    assert "RuntimeError" in first and SECRET not in first
    assert "since the last warning" not in first
    assert "2 failures since the last warning" in second and SECRET not in second


def test_stage_episode_ends_when_the_runner_answers(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.folder_ingest")
    _reset(monkeypatch)
    _fake_clock(monkeypatch)
    _broken_stage(monkeypatch)
    assert fi.request_stage() is None        # warns
    assert fi.request_stage() is None        # inside the interval: silent

    class _Resp:
        status_code = 200

        def json(self):
            return {"ok": True}

    _stage_modules(monkeypatch, lambda *a, **k: _Resp())
    assert fi.request_stage() == {"ok": True}   # the runner answered: episode ends, no warning
    _broken_stage(monkeypatch)
    assert fi.request_stage() is None           # fails again: warns at once, as a first warning
    first, second = _warnings(caplog)
    assert "since the last warning" not in second


def test_grant_warning_repeats_after_the_interval_with_the_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.folder_ingest")
    _reset(monkeypatch)
    now = _fake_clock(monkeypatch)
    _broken_grant(monkeypatch)
    result = fi.run_cycle(stage=False)       # first failure: warns, never raises
    assert result["grants"] == [{"grant": "docs", "state": "error"}]
    fi.run_cycle(stage=False)                # inside the interval: silent
    now[0] += 3601                           # past the 3600s interval
    fi.run_cycle(stage=False)                # re-warns with the count
    first, second = _warnings(caplog)
    assert "grant docs failed" in first and "RuntimeError" in first and SECRET not in first
    assert "since the last warning" not in first
    assert "2 failures since the last warning" in second and SECRET not in second


def test_grant_episode_ends_when_a_cycle_processes_cleanly(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.folder_ingest")
    _reset(monkeypatch)
    _fake_clock(monkeypatch)
    _broken_grant(monkeypatch)
    fi.run_cycle(stage=False)                # warns
    fi.run_cycle(stage=False)                # inside the interval: silent
    monkeypatch.setattr(fi, "_process_grant", lambda grant, budget: {"grant": grant, "state": "ok"})
    fi.run_cycle(stage=False)                # every grant processed: episode ends, no warning
    _broken_grant(monkeypatch)
    fi.run_cycle(stage=False)                # fails again: warns at once, as a first warning
    first, second = _warnings(caplog)
    assert "since the last warning" not in second


def test_cycle_warning_repeats_after_the_interval_with_the_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.folder_ingest")
    _reset(monkeypatch)
    now = _fake_clock(monkeypatch)

    def boom():
        raise RuntimeError(SECRET)

    monkeypatch.setattr(fi, "_schema_ready", boom)
    assert fi.run_cycle(stage=False) == {"enabled": True, "error": "cycle failed"}   # warns, never raises
    fi.run_cycle(stage=False)                # inside the interval: silent
    now[0] += 3601                           # past the 3600s interval
    fi.run_cycle(stage=False)                # re-warns with the count
    first, second = _warnings(caplog)
    assert "cycle failed" in first and "RuntimeError" in first and SECRET not in first
    assert "since the last warning" not in first
    assert "2 failures since the last warning" in second and SECRET not in second
