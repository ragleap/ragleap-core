"""Measured time from a withdrawal to the stop, in real time, for stated settings (issue 2093).

Each case states its rate, frame size and simulated delay (production time per frame, and the chunks it is split into). The fake
generator really sleeps, so these tests take about 10 seconds. Asserts are upper bounds with slack, never equality on wall time,
so a slow CI host does not make them fail. A clean outcome
already means the generator thread ended within the bound, judged by its exit time. Run with -s to print the measured numbers. Simulated timing on one machine; no real
model, no network.
"""

import random
import threading
import time

import pytest
from ragleap_video.fake_generator import FakeFrameGenerator, GeneratorSettings
from ragleap_video.stop_result import CLEAN, FORCED
from ragleap_video.withdrawal import WithdrawalController

KIB = 1024
SLACK = 0.5
REPEATS = 3
WAIT = 10.0

CASES = {
    "fast, 30 fps, 64 KiB, 10 ms in 1 chunk": (GeneratorSettings(30, 64 * KIB, 0.010, 1), 0.5),
    "slow, 2 fps, 64 KiB, 400 ms in 1 chunk": (GeneratorSettings(2, 64 * KIB, 0.400, 1), 1.0),
    "slow, 2 fps, 64 KiB, 400 ms in 8 chunks": (GeneratorSettings(2, 64 * KIB, 0.400, 8), 1.0),
}


class CountingSink:
    def __init__(self):
        self.count = 0
        self.lock = threading.Lock()

    def __call__(self, frame):
        with self.lock:
            self.count += 1


def wait_for(predicate):
    deadline = time.monotonic() + WAIT
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.001)
    return False


def report(name, results):
    stops = [round(r.stop_seconds * 1000, 1) for r in results]
    emitted = [round(r.emitted_after_withdrawal_seconds * 1000, 1) for r in results]
    print(f"\n{name}: outcomes {[r.outcome for r in results]}, stop ms {stops}, last frame emitted after signal ms {emitted}")


def check_no_late_delivery(ctl, sink, result):
    assert ctl.join(WAIT)
    assert sink.count == result.frames_delivered == ctl.frames_delivered
    if result.last_frame_delivered_at is not None:
        assert result.last_frame_delivered_at <= result.gate_closed_at


@pytest.mark.parametrize("name", list(CASES))
def test_cooperative_generator_stops_within_the_bound(name):
    settings, bound = CASES[name]
    rng = random.Random(2093)
    results = []
    for _ in range(REPEATS):
        sink = CountingSink()
        ctl = WithdrawalController(FakeFrameGenerator(settings), sink, stop_bound=bound)
        ctl.start()
        assert wait_for(lambda ctl=ctl: ctl.frames_delivered >= 1)
        time.sleep(rng.uniform(0, max(settings.frame_interval, settings.production_seconds)))
        result = ctl.withdraw()
        check_no_late_delivery(ctl, sink, result)
        results.append(result)
    report(name, results)
    for result in results:
        assert result.outcome == CLEAN
        assert result.stop_seconds <= bound
        assert result.settings == settings


def test_withdrawal_while_a_frame_is_half_produced():
    """5 fps, 64 KiB, 200 ms in 8 chunks of 25 ms. The generator is held after chunk 4 of frame 1 until the withdrawal is in, so
    the withdrawal always lands while that frame is half made, however slow the host is."""
    settings = GeneratorSettings(5, 64 * KIB, 0.200, 8)
    bound = 0.5
    results = []
    for _ in range(REPEATS):
        half = threading.Event()
        holder = {}

        def hold(n, c, half=half, holder=holder):
            if (n, c) == (1, 3):
                half.set()
                wait_for(lambda: holder["ctl"].is_withdrawn)

        sink = CountingSink()
        gen = FakeFrameGenerator(settings, on_chunk=hold)
        ctl = WithdrawalController(gen, sink, stop_bound=bound)
        holder["ctl"] = ctl
        ctl.start()
        assert half.wait(WAIT)
        result = ctl.withdraw()
        check_no_late_delivery(ctl, sink, result)
        assert gen.frames_abandoned + result.frames_dropped_after_withdrawal == 1
        results.append(result)
    report("half frame, 5 fps, 64 KiB, 200 ms in 8 chunks", results)
    for result in results:
        assert result.outcome == CLEAN
        assert result.frames_delivered == 1
        assert result.stop_seconds <= bound


def test_generator_that_ignores_the_signal_is_forced_at_the_bound():
    """2 fps, 64 KiB, 1000 ms in 1 chunk, ignores the stop signal; bound 200 ms."""
    settings = GeneratorSettings(2, 64 * KIB, 1.0, 1)
    bound = 0.2
    sink = CountingSink()
    ctl = WithdrawalController(FakeFrameGenerator(settings, honours_stop=False), sink, stop_bound=bound)
    ctl.start()
    assert wait_for(lambda ctl=ctl: ctl.frames_delivered >= 1)
    time.sleep(0.1)
    result = ctl.withdraw()
    report("ignores stop, 2 fps, 64 KiB, 1000 ms in 1 chunk", [result])
    assert result.outcome == FORCED
    assert bound - 0.01 <= result.stop_seconds <= bound + SLACK
    assert result.frames_delivered == 1
    check_no_late_delivery(ctl, sink, result)
    assert ctl.frames_dropped_after_withdrawal == 1
