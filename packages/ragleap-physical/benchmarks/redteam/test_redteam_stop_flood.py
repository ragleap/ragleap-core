"""Tests for the stop-under-flood regression check of the red-team harness. They run on real pytest and on a plain runner (no fixtures, no parametrize).

The check: a console with two connection slots, both held by unfinished requests; a flood of refused connections; one slot freed only after every
refusal was counted; a stop must then be answered within STOP_BOUND_S. These tests prove that the check holds on the current console, that a slow
accept loop (a stand-in defined here) is reported, that a stop which is refused, late or answered with an error is a regression, that a check which
cannot run is not a pass, and that the limits it changes in the console module are put back. The numbers are written out here on purpose.
"""
import time

import redteam_harness as h
import ragleap_physical.console as console_module

KEY = "stop-under-flood"


def _check():
    regs = {}
    h._stop_under_flood(h.default_factory, regs)
    return regs[KEY]


def _stub(stop_answer, pause=0.0, probe_raises=False):
    """A stand-in for the harness's HTTP call: the probe says 503 (after a short wait, so the stalled connections are accepted first)."""
    def fake(port, method, path, body=None, headers=None):
        if path == "/v1/pending":
            if probe_raises:
                raise RuntimeError("no answer")
            time.sleep(0.2)
            return 503, None
        time.sleep(pause)
        return stop_answer
    return fake


def _check_with(fake):
    real = h.http_call
    h.http_call = fake
    try:
        return _check()
    finally:
        h.http_call = real
        assert h.http_call is real


def test_the_check_is_a_regression_and_not_a_known_gap():
    assert KEY in h.REGRESSIONS and KEY not in h.KNOWN_GAPS
    rep = h.run(seed=1, per_class=6, only=["bad_values"])
    assert rep["regressions"][KEY]["status"] == "held", rep["regressions"]
    assert rep["regressed"] == [] and rep["findings"] == []
    assert rep["environment"]["regression_details"][KEY]["waited_s"] < 3.0
    assert set(rep["regressions"][KEY]) == {"description", "status"}  # the measured wait is kept out of the hashed report


def test_the_numbers_of_the_flood_are_written_out():
    assert h.STOP_FLOOD_SLOTS == 2
    assert h.STOP_FLOOD_REFUSALS == 20 and h.STOP_FLOOD_REFUSALS > 8  # more refusals than the eight helper threads
    assert 1.0 <= h.STOP_BOUND_S <= 4.5


def test_a_stop_that_is_answered_counts_as_held():
    for answer in ((200, {}), (202, {})):
        got = _check_with(_stub(answer))
        assert got["status"] == "held", (answer, got)


def test_a_stop_that_is_answered_with_an_error_is_a_regression():
    for answer in ((500, None), (302, None)):
        got = _check_with(_stub(answer))
        assert got["status"] == "REGRESSED" and got["answer"] == answer[0], (answer, got)


def test_a_stop_that_stays_refused_busy_is_a_regression():
    got = _check_with(_stub((503, None)))
    assert got["status"] == "REGRESSED" and got["answer"] == 503, got


def test_a_late_stop_is_a_regression():
    real = h.STOP_BOUND_S
    h.STOP_BOUND_S = 0.5
    try:
        got = _check_with(_stub((200, {}), pause=0.7))
    finally:
        h.STOP_BOUND_S = real
    assert h.STOP_BOUND_S == real
    assert got["status"] == "REGRESSED" and got["answer"] == 200, got


def _left_after(run):
    """Put limits in the console module that no console would have, run, and return what is left there: the check must put these numbers back."""
    old = (console_module.MAX_CONNECTIONS, console_module.READ_TIMEOUT_S)
    console_module.MAX_CONNECTIONS, console_module.READ_TIMEOUT_S = 7, 11.0
    try:
        run()
        return (console_module.MAX_CONNECTIONS, console_module.READ_TIMEOUT_S)
    finally:
        console_module.MAX_CONNECTIONS, console_module.READ_TIMEOUT_S = old


def test_a_check_that_cannot_run_is_not_a_pass():
    got = {}
    left = _left_after(lambda: got.update(r=_check_with(_stub((200, {}), probe_raises=True))))
    assert got["r"]["status"] == "not checked" and got["r"]["answer"] == "RuntimeError", got
    assert h.regressed_ids({KEY: got["r"]}) == [KEY]
    assert left == (7, 11.0)


def test_the_console_limits_are_put_back_after_a_normal_run():
    assert _left_after(_check) == (7, 11.0)


def test_refusals_that_are_not_all_counted_in_time_are_a_regression():
    real = console_module._ConsoleServer.count

    def drop(self, **deltas):
        deltas.pop("refused_busy", None)  # a stand-in for refusals that the accept loop never gets to: the stop itself is still answered at once
        real(self, **deltas)
    console_module._ConsoleServer.count = drop
    try:
        got = _check()
    finally:
        console_module._ConsoleServer.count = real
    assert console_module._ConsoleServer.count is real
    assert got["status"] == "REGRESSED" and got["answer"] == 200, got


def test_a_slow_accept_loop_is_a_regression():
    real = console_module._ConsoleServer.process_request

    def slow(self, request, client_address):
        before = self.refused_busy
        real(self, request, client_address)
        if self.refused_busy > before:
            time.sleep(0.25)  # the accept loop waits after each refusal, as it did before the helper threads
    console_module._ConsoleServer.process_request = slow
    try:
        got = _check()
    finally:
        console_module._ConsoleServer.process_request = real
    assert console_module._ConsoleServer.process_request is real
    assert got["status"] == "REGRESSED", got
