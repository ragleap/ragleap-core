"""User lookup failure warnings re-warn at intervals with a count (#1755), like audit (#1729) and SSO.

Unit tests: the database is faked, the clock is mocked via time.monotonic, same approach as
tests/test_sso_warnings.py. No database is touched.
"""
import logging
import time

from core import users

SECRET = "db exploded carrying chat-987654321 and key material"   # must never reach a warning line
KEY = "rlk_testkeyforthewarningtests"
SENDER = "chat-987654321"


def _reset_warning_state(monkeypatch):
    # main keeps a `_warned` set; the shared-helper shape replaces it with a FailureWarnings instance.
    if hasattr(users, "_warned"):
        monkeypatch.setattr(users, "_warned", set())
    if hasattr(users, "_warnings"):
        for point in ("lookup", "owner", "chat"):
            users._warnings.clear(point)
    users._cache.clear()
    users._owner_cache[0] = 0.0


def _fake_clock(monkeypatch, start=1000.0):
    now = [start]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    return now


def _user_warnings(caplog):
    return [r.getMessage() for r in caplog.records
            if r.name == "core.users" and r.levelno == logging.WARNING]


def _broken_lookup(monkeypatch):
    def boom(key_hash):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(users, "_lookup", boom)


def _broken_db(monkeypatch):
    def boom():
        raise RuntimeError(SECRET)

    monkeypatch.setattr(users, "_connect", boom)


class _Cur:
    def __init__(self, row):
        self._row = row

    def execute(self, *a, **k): pass
    def fetchone(self): return self._row
    def close(self): pass


class _Conn:
    def __init__(self, row):
        self._row = row

    def cursor(self): return _Cur(self._row)
    def commit(self): pass
    def close(self): pass


def test_lookup_warning_repeats_after_the_interval_with_the_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.users")
    _reset_warning_state(monkeypatch)
    now = _fake_clock(monkeypatch)
    _broken_lookup(monkeypatch)
    assert users.resolve(KEY) is None              # first failure: warns, never raises
    assert users.resolve(KEY) is None              # inside the interval: silent
    now[0] += 301                                  # past the 300s interval
    assert users.resolve(KEY) is None              # re-warns with the count
    first, second = _user_warnings(caplog)
    assert "RuntimeError" in first and SECRET not in first and "rlk_" not in first
    assert "since the last warning" not in first
    assert "2 failures since the last warning" in second and SECRET not in second


def test_lookup_episode_ends_when_a_lookup_completes(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.users")
    _reset_warning_state(monkeypatch)
    _fake_clock(monkeypatch)
    _broken_lookup(monkeypatch)
    assert users.resolve(KEY) is None              # warns
    monkeypatch.setattr(users, "_lookup", lambda key_hash: None)   # the database answered: no such key
    assert users.resolve(KEY) is None              # lookup completed: episode ends, no warning
    _broken_lookup(monkeypatch)
    assert users.resolve(KEY) is None              # fails again: warns at once, as a first warning
    first, second = _user_warnings(caplog)
    assert "since the last warning" not in second


def test_owner_warning_repeats_after_the_interval_with_the_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.users")
    _reset_warning_state(monkeypatch)
    now = _fake_clock(monkeypatch)
    _broken_db(monkeypatch)
    assert users.has_live_owner() is False         # first failure: warns, never raises
    now[0] += 100                                  # past the 30s answer cache, inside the warning interval
    assert users.has_live_owner() is False         # counted, silent
    now[0] += 250                                  # past the 300s interval since the warning
    assert users.has_live_owner() is False         # re-warns with the count
    first, second = _user_warnings(caplog)
    assert "RuntimeError" in first and SECRET not in first
    assert "since the last warning" not in first
    assert "2 failures since the last warning" in second and SECRET not in second


def test_owner_episode_ends_when_the_check_completes(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.users")
    _reset_warning_state(monkeypatch)
    now = _fake_clock(monkeypatch)
    _broken_db(monkeypatch)
    assert users.has_live_owner() is False         # warns
    now[0] += 100
    monkeypatch.setattr(users, "_connect", lambda: _Conn((1,)))
    assert users.has_live_owner() is True          # the check completed: episode ends, no warning
    now[0] += 100
    _broken_db(monkeypatch)
    assert users.has_live_owner() is False         # fails again: warns at once, as a first warning
    first, second = _user_warnings(caplog)
    assert "since the last warning" not in second


def test_chat_lookup_does_not_warn_per_failure_and_rewarns_with_the_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.users")
    _reset_warning_state(monkeypatch)
    now = _fake_clock(monkeypatch)
    monkeypatch.setattr(users, "_norm_sender", lambda channel, sender: sender)
    _broken_db(monkeypatch)
    assert users.resolve_channel("telegram", SENDER) is None    # first failure: warns, never raises
    assert users.resolve_channel("telegram", SENDER) is None    # per-message path: no second warning
    now[0] += 301
    assert users.resolve_channel("telegram", SENDER) is None    # re-warns with the count
    first, second = _user_warnings(caplog)
    assert "RuntimeError" in first and SECRET not in first and SENDER not in first
    assert "since the last warning" not in first
    assert "2 failures since the last warning" in second and SENDER not in second


def test_chat_episode_ends_when_a_lookup_completes(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.users")
    _reset_warning_state(monkeypatch)
    _fake_clock(monkeypatch)
    monkeypatch.setattr(users, "_norm_sender", lambda channel, sender: sender)
    _broken_db(monkeypatch)
    assert users.resolve_channel("telegram", SENDER) is None    # warns
    assert users.resolve_channel("telegram", SENDER) is None    # inside the interval: silent
    monkeypatch.setattr(users, "_connect", lambda: _Conn(None))
    assert users.resolve_channel("telegram", SENDER) is None    # lookup completed (unknown chat): episode ends
    _broken_db(monkeypatch)
    assert users.resolve_channel("telegram", SENDER) is None    # fails again: warns at once, as a first warning
    first, second = _user_warnings(caplog)
    assert "since the last warning" not in second
