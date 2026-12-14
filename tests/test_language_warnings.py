"""Language model-download failure warnings re-warn at intervals with a count (#1914),
like audit/sso/users/folder_ingest (#1755, #1869).

Unit tests: the library detect() call is faked and the clock is mocked via
time.monotonic, same approach as tests/test_folder_ingest_warnings.py. No model
download is attempted.
"""
import logging
import time

from core import language

POISONED_TEXT = "poisoned-download-url-with-token"


def _reset(monkeypatch):
    monkeypatch.setattr(language, "LANGUAGE_MODEL", "auto")
    # main keeps a `_warned_download` flag; the shared-helper shape replaces it
    # with a FailureWarnings instance keyed by the fixed point name "download".
    if hasattr(language, "_warned_download"):
        monkeypatch.setattr(language, "_warned_download", False)
    if hasattr(language, "_warnings"):
        language._warnings.clear("download")


def _fake_clock(monkeypatch, start=1000.0):
    now = [start]
    monkeypatch.setattr(time, "monotonic", lambda: now[0])
    return now


def _warnings(caplog):
    return [r.getMessage() for r in caplog.records
            if r.name == "core.language" and r.levelno == logging.WARNING]


def _broken(monkeypatch):
    def fail(*a, **k):
        raise RuntimeError(POISONED_TEXT)

    monkeypatch.setattr(language, "detect", fail)


def test_download_warning_repeats_after_the_interval_with_the_count(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.language")
    _reset(monkeypatch)
    now = _fake_clock(monkeypatch)
    _broken(monkeypatch)
    detector = language.language_detector
    assert detector._fasttext_detect("x") == (language.DEFAULT_LANGUAGE, 0.0)  # first: warns at once
    assert detector._fasttext_detect("y") == (language.DEFAULT_LANGUAGE, 0.0)  # inside interval: silent
    now[0] += 301                                                               # past the 300s interval
    assert detector._fasttext_detect("z") == (language.DEFAULT_LANGUAGE, 0.0)  # re-warns with the count
    first, second = _warnings(caplog)
    assert "Language detection model unavailable" in first
    assert "failures since the last warning" not in first
    assert "2 failures since the last warning" in second


def test_success_ends_the_episode_so_the_next_failure_warns_at_once(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.language")
    _reset(monkeypatch)
    _fake_clock(monkeypatch)
    detector = language.language_detector
    _broken(monkeypatch)
    detector._fasttext_detect("x")
    monkeypatch.setattr(language, "detect", lambda *a, **k: [{"lang": "en", "score": 0.9}])
    assert detector._fasttext_detect("hello there") == ("en", 0.9)
    _broken(monkeypatch)
    detector._fasttext_detect("y")   # same interval, but a new episode: warns as a first warning
    first, second = _warnings(caplog)
    assert "failures since the last warning" not in first
    assert "failures since the last warning" not in second


def test_warning_names_the_exception_type_never_its_text(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger="core.language")
    _reset(monkeypatch)
    _fake_clock(monkeypatch)
    _broken(monkeypatch)
    language.language_detector._fasttext_detect("x")
    (line,) = _warnings(caplog)
    assert POISONED_TEXT not in line
    assert "RuntimeError" in line
    assert "LANGUAGE_DETECTION_MODEL=lite" in line
