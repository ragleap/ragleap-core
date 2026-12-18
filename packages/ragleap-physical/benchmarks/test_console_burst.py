"""Tests for benchmarks/console_burst.py: the statistics, the configurations, the set-up and restoring of the console server, and a small burst.
The benchmark itself is not a pass or fail on timing; these tests check that it measures what it says it measures. Loopback only. The bounds are wide."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

from ragleap_physical import console

spec = importlib.util.spec_from_file_location("console_burst", Path(__file__).with_name("console_burst.py"))
burst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(burst)

CLS = console._ConsoleServer


def snapshot():
    return CLS.__dict__.get("request_queue_size", "absent"), CLS.__dict__["process_request"]


def test_summary_gives_min_median_and_max_for_odd_even_and_single_lists():
    assert burst.summary([3.0, 1.0, 2.0]) == {"min": 1.0, "median": 2.0, "max": 3.0, "n": 3}
    assert burst.summary([4, 1, 3, 2]) == {"min": 1, "median": 2.5, "max": 4, "n": 4}
    assert burst.summary([5.0]) == {"min": 5.0, "median": 5.0, "max": 5.0, "n": 1}


def test_summary_refuses_what_it_cannot_summarise():
    for bad in ([], (), "abc", None, 5, [1.0, float("nan")], [float("inf")], [True], ["1"], [None]):
        with pytest.raises(ValueError):
            burst.summary(bad)


def test_the_three_configurations_have_these_queue_sizes_and_helpers():
    assert set(burst.CONFIGS) == {"inline", "queue5", "queue128", "queue512"}
    assert (burst.config("inline")["queue"], burst.config("inline")["helpers"]) == (5, False)
    assert (burst.config("queue5")["queue"], burst.config("queue5")["helpers"]) == (5, True)
    assert (burst.config("queue128")["queue"], burst.config("queue128")["helpers"]) == (128, True)
    assert (burst.config("queue512")["queue"], burst.config("queue512")["helpers"]) == (512, True)
    for bad in ("", "queue", "QUEUE128", None, 5):
        with pytest.raises(ValueError):
            burst.config(bad)


def test_the_configuration_returned_is_a_copy():
    burst.config("queue128")["queue"] = 1
    assert burst.config("queue128")["queue"] == 128


def test_apply_config_sets_the_queue_for_the_block_and_restores_everything():
    before = snapshot()
    with burst.apply_config("queue128"):
        assert CLS.request_queue_size == 128
        server = console.make_console(burst._bridge(), {os.urandom(12).hex(): "person:alice"})
        try:
            assert server.request_queue_size == 128
        finally:
            server.server_close()
    with burst.apply_config("queue5"):
        assert CLS.request_queue_size == 5
    assert snapshot() == before


def test_apply_config_restores_everything_after_an_error():
    before = snapshot()
    with pytest.raises(RuntimeError):
        with burst.apply_config("inline"):
            raise RuntimeError("an error inside the block")
    assert snapshot() == before


def test_the_inline_configuration_replaces_the_busy_path_and_the_others_keep_it():
    before = snapshot()[1]
    with burst.apply_config("inline"):
        assert CLS.process_request is not before
    r = burst.run_once("inline", flood=10, timeout=10.0)
    assert r["lingered_calls"] == 0 and r["refused_unlingered"] == 0, "the inline configuration started helpers"
    assert snapshot()[1] is before


def test_a_small_burst_on_the_helper_configuration_opens_every_connection_and_lingers():
    before = (console.MAX_CONNECTIONS, console.READ_TIMEOUT_S)
    r = burst.run_once("queue128", flood=20, timeout=10.0)
    assert r["opened"] == 20 and r["refused_busy"] >= 20
    assert r["lingered_calls"] >= 1, "no refused connection was lingered"
    assert 0.0 < r["seconds"] < 10.0 and r["refusal_ms"] > 0.0
    assert (console.MAX_CONNECTIONS, console.READ_TIMEOUT_S) == before


def test_run_once_and_measure_refuse_bad_arguments():
    for flood in (0, -1, 2001, True, "5", 5.0, None):
        with pytest.raises(ValueError):
            burst.run_once("queue128", flood=flood)
    for timeout in (0.5, 121, True, "10", None):
        with pytest.raises(ValueError):
            burst.run_once("queue128", flood=5, timeout=timeout)
    with pytest.raises(ValueError):
        burst.run_once("nope", flood=5)
    for repeats in (0, 101, True, "2", 1.5):
        with pytest.raises(ValueError):
            burst.measure(["queue128"], repeats=repeats, flood=5)


def test_measure_repeats_the_burst_and_summarises_it():
    out = burst.measure(["queue128"], repeats=2, flood=10, timeout=10.0)
    r = out["queue128"]
    assert len(r["runs"]) == 2 and r["seconds"]["n"] == 2 and r["refusal_ms"]["n"] == 2
    assert r["all_opened"] == 2 and r["queue"] == 128 and r["helpers"] is True
    assert r["seconds"]["min"] <= r["seconds"]["median"] <= r["seconds"]["max"]


def test_the_command_line_prints_a_table_and_writes_json(capsys, tmp_path):
    path = tmp_path / "burst.json"
    assert burst.main(["--repeats", "1", "--flood", "10", "--timeout", "10", "--configs", "queue128", "--json", str(path)]) == 0
    text = capsys.readouterr().out
    assert "queue128" in text and "1 of 1" in text and "10 connections" in text
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["flood"] == 10 and data["repeats"] == 1 and data["results"]["queue128"]["queue"] == 128


def test_the_command_line_refuses_an_unknown_configuration():
    with pytest.raises(SystemExit):
        burst.main(["--configs", "nope"])


def test_the_cost_per_refusal_is_the_time_added_divided_by_the_refusals_added():
    assert burst.per_refusal_ms(0.1, 0.5, 5, 25) == pytest.approx(20.0)
    assert burst.per_refusal_ms(1.0, 1.0, 3, 3) == 0.0  # no refusal: no division by zero
    assert burst.per_refusal_ms(0.0, 0.002, 0, 4) == pytest.approx(0.5)


def test_the_flood_script_times_a_short_burst_with_a_clock_that_ticks_finely():
    """On Windows time.monotonic() ticks about every 15 ms, so a burst of 20 connections read as 0.0 seconds. The flood script runs here with a fake coarse
    monotonic clock (it never moves) and a fine perf_counter, and with no network: it must report a positive time."""
    import contextlib
    import io
    import json
    import sys
    import types

    class Sock:
        def sendall(self, data):
            return None

    state = [0.0]

    def perf():
        state[0] += 0.0005
        return state[0]

    fake_time = types.SimpleNamespace(monotonic=lambda: 100.0, perf_counter=perf, sleep=lambda s: None)
    fake_socket = types.SimpleNamespace(create_connection=lambda address, timeout=None: Sock())
    saved = {k: sys.modules.get(k) for k in ("time", "socket")}
    old_argv = sys.argv
    out = io.StringIO()
    sys.modules["time"], sys.modules["socket"] = fake_time, fake_socket
    sys.argv = ["flood", "1234", "20", "10.0"]
    try:
        with contextlib.redirect_stdout(out):
            exec(compile(burst._FLOOD, "<flood>", "exec"), {"__name__": "__main__"})
    finally:
        sys.argv = old_argv
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
    info = json.loads(out.getvalue().strip().splitlines()[-1])
    assert info["opened"] == 20 and 0.0 < info["seconds"] < 1.0, info
