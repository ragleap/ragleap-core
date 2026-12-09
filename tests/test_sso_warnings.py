"""SSO failure warnings re-warn at intervals with a count (#1755), like the audit warnings (#1729).

Unit tests: the OIDC config load and the session database are faked, the clock is mocked via
time.monotonic, same approach as tests/test_audit_log_lines.py. No database is touched.
"""
import logging
import time

from core import oidc, sso

SECRET = "db down hunter2"


def _reset_warning_state(monkeypatch):
    # main keeps a `_warned` set; the shared-helper shape replaces it with a FailureWarnings instance.
    if hasattr(sso, "_warned"):
        monkeypatch.setattr(sso, "_warned", set())
    if hasattr(sso, "_warnings"):
        sso._warnings.clear("config")
        sso._warnings.clear("session")


def _fake_clock(monkeypatch, start=1000.0):
    now = [start]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    return now


def _sso_warnings(caplog):
    return [r.getMessage() for r in caplog.records
            if r.name == "core.sso" and r.levelno == logging.WARNING]


def _broken_config(monkeypatch):
    def boom():
        raise oidc.OidcError("OIDC is partly set up.", "missing: OIDC_CLIENT_SECRET")

    monkeypatch.setattr(oidc, "load_config", boom)


def test_config_warning_repeats_after_the_interval_with_the_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.sso")
    _reset_warning_state(monkeypatch)
    now = _fake_clock(monkeypatch)
    _broken_config(monkeypatch)
    assert sso._config() is None                   # first failure: warns, never raises
    assert sso._config() is None                   # inside the interval: silent
    now[0] += 301                                  # past the 300s interval
    assert sso._config() is None                   # re-warns with the count
    first, second = _sso_warnings(caplog)
    assert "missing: OIDC_CLIENT_SECRET" in first  # operator-facing config text stays, as today
    assert "since the last warning" not in first
    assert "2 failures since the last warning" in second


def test_config_episode_ends_when_the_settings_become_valid(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.sso")
    _reset_warning_state(monkeypatch)
    _fake_clock(monkeypatch)
    _broken_config(monkeypatch)
    assert sso._config() is None                   # warns
    cfg = object()
    monkeypatch.setattr(oidc, "load_config", lambda: cfg)
    assert sso._config() is cfg                    # settings valid: the episode ends
    _broken_config(monkeypatch)
    assert sso._config() is None                   # broken again: warns at once, as a first warning
    first, second = _sso_warnings(caplog)
    assert "since the last warning" not in second


def test_config_not_configured_is_not_a_failure(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.sso")
    _reset_warning_state(monkeypatch)
    _fake_clock(monkeypatch)
    monkeypatch.setattr(oidc, "load_config", lambda: None)   # OIDC not set up at all
    assert sso._config() is None
    assert _sso_warnings(caplog) == []


class _NoSessionCur:
    def execute(self, *a, **k): pass
    def fetchone(self): return None
    def close(self): pass


class _NoSessionConn:
    def cursor(self): return _NoSessionCur()
    def commit(self): pass
    def close(self): pass


def _broken_db(monkeypatch):
    def boom():
        raise RuntimeError(SECRET)

    monkeypatch.setattr(sso, "_connect", boom)


def test_session_warning_repeats_after_the_interval_with_the_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.sso")
    _reset_warning_state(monkeypatch)
    now = _fake_clock(monkeypatch)
    _broken_db(monkeypatch)
    token = "rls_" + "a" * 40
    assert sso.resolve_session(token) is None      # first failure: warns, never raises
    assert sso.resolve_session(token) is None      # inside the interval: silent
    now[0] += 301
    assert sso.resolve_session(token) is None      # re-warns with the count
    first, second = _sso_warnings(caplog)
    assert "RuntimeError" in first and SECRET not in first    # exception type only, never its text
    assert "since the last warning" not in first
    assert "2 failures since the last warning" in second and SECRET not in second


def test_session_episode_ends_when_a_lookup_succeeds(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.sso")
    _reset_warning_state(monkeypatch)
    _fake_clock(monkeypatch)
    token = "rls_" + "a" * 40
    _broken_db(monkeypatch)
    assert sso.resolve_session(token) is None      # warns
    monkeypatch.setattr(sso, "_connect", lambda: _NoSessionConn())
    assert sso.resolve_session(token) is None      # lookup works (no such session): episode ends, no warning
    _broken_db(monkeypatch)
    assert sso.resolve_session(token) is None      # fails again: warns at once, as a first warning
    first, second = _sso_warnings(caplog)
    assert "since the last warning" not in second
