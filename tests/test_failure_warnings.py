"""Interval-throttled failure warnings: warn once, remind with a count, end the episode on success."""
import threading
import time

from core.failure_warnings import FailureWarnings, repeat_note


def _fake_clock(monkeypatch, start=1000.0):
    now = [start]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    return now


def test_first_failure_warns_and_the_interval_silences_the_rest(monkeypatch):
    now = _fake_clock(monkeypatch)
    warnings = FailureWarnings(interval_seconds=60.0)
    assert warnings.failure("db") == (True, 1, False)
    now[0] += 30
    assert warnings.failure("db") == (False, 0, False)
    now[0] += 29
    assert warnings.failure("db") == (False, 0, False)


def test_rewarns_after_the_interval_with_the_count_since_the_last_warning(monkeypatch):
    now = _fake_clock(monkeypatch)
    warnings = FailureWarnings(interval_seconds=60.0)
    assert warnings.failure("db") == (True, 1, False)
    now[0] += 10
    warnings.failure("db")
    warnings.failure("db")
    now[0] += 50                                   # exactly one interval after the first warning
    assert warnings.failure("db") == (True, 3, True)


def test_clear_ends_the_episode_so_the_next_failure_warns_as_a_first(monkeypatch):
    _fake_clock(monkeypatch)
    warnings = FailureWarnings(interval_seconds=60.0)
    assert warnings.failure("db") == (True, 1, False)
    warnings.clear("db")
    assert warnings.failure("db") == (True, 1, False)


def test_points_are_independent(monkeypatch):
    _fake_clock(monkeypatch)
    warnings = FailureWarnings(interval_seconds=60.0)
    assert warnings.failure("db") == (True, 1, False)
    assert warnings.failure("config") == (True, 1, False)
    warnings.clear("db")
    assert warnings.failure("config") == (False, 0, False)


def test_repeat_note_wording():
    assert repeat_note(1, False) == ""
    assert repeat_note(1, True) == " (1 failure since the last warning)"
    assert repeat_note(3, True) == " (3 failures since the last warning)"


def test_concurrent_failures_warn_once_and_lose_no_count(monkeypatch):
    now = _fake_clock(monkeypatch)
    warnings = FailureWarnings(interval_seconds=60.0)
    warned = []

    def hammer():
        for _ in range(50):
            warn, _count, _repeat = warnings.failure("db")
            if warn:
                warned.append(1)

    threads = [threading.Thread(target=hammer) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(warned) == 1                        # 400 failures inside one interval: one warning
    now[0] += 61
    assert warnings.failure("db") == (True, 400, True)
