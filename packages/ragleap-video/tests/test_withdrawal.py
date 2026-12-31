"""Tests of the withdrawal controller: order of events, the delivery gate, errors and input checks.

The withdrawal is triggered at an exact chunk of an exact frame through the generator's on_chunk hook, which pauses the generator
thread until the controller has closed its gate. So these tests check what happens, not how long it takes; nothing here asserts
on wall time. The timing tests are in test_stop_time.py.
"""

import threading

import pytest
from ragleap_video.fake_generator import (
    FakeFrameGenerator,
    GeneratorSettings,
    frame_number,
)
from ragleap_video.stop_result import CLEAN, FORCED
from ragleap_video.withdrawal import WithdrawalController

WAIT = 5.0
FAST = GeneratorSettings(rate_fps=500, frame_size=256, production_seconds=0.002, chunks_per_frame=4)


class Sink:
    def __init__(self):
        self.lock = threading.Lock()
        self.frames = []

    def __call__(self, frame):
        with self.lock:
            self.frames.append(frame_number(frame))

    def numbers(self):
        with self.lock:
            return list(self.frames)


class PauseAt:
    """on_chunk hook: at (frame, chunk) it tells the test, then holds the generator thread until the controller is withdrawn."""

    def __init__(self, frame, chunk):
        self.at = (frame, chunk)
        self.reached = threading.Event()
        self.controller = None

    def __call__(self, number, chunk):
        if (number, chunk) != self.at:
            return
        self.reached.set()
        for _ in range(int(WAIT / 0.001)):
            if self.controller.is_withdrawn:
                return
            threading.Event().wait(0.001)


def run_until_pause(settings, pause, honours_stop=True, stop_bound=2.0):
    sink = Sink()
    gen = FakeFrameGenerator(settings, honours_stop=honours_stop, on_chunk=pause)
    ctl = WithdrawalController(gen, sink, stop_bound=stop_bound)
    pause.controller = ctl
    ctl.start()
    assert pause.reached.wait(WAIT)
    return ctl, gen, sink


def test_withdrawal_mid_frame_abandons_that_frame():
    pause = PauseAt(frame=2, chunk=1)
    ctl, gen, sink = run_until_pause(FAST, pause)
    result = ctl.withdraw()
    assert result.outcome == CLEAN
    assert sink.numbers() == [0, 1]
    assert result.frames_delivered == 2
    assert result.frames_dropped_after_withdrawal == 0
    assert gen.frames_abandoned == 1


def test_frame_finished_after_withdrawal_is_dropped_and_counted():
    pause = PauseAt(frame=2, chunk=3)
    ctl, gen, sink = run_until_pause(FAST, pause)
    result = ctl.withdraw()
    assert result.outcome == CLEAN
    assert sink.numbers() == [0, 1]
    assert result.frames_dropped_after_withdrawal == 1
    assert gen.frames_produced == 3
    assert result.last_frame_emitted_at >= result.withdrawn_at


def test_generator_that_ignores_stop_still_delivers_nothing_after_withdrawal():
    pause = PauseAt(frame=1, chunk=0)
    ctl, gen, sink = run_until_pause(FAST, pause, honours_stop=False)
    result = ctl.withdraw()
    assert result.outcome == CLEAN
    assert sink.numbers() == [0]
    assert result.frames_dropped_after_withdrawal == 1
    assert gen.frames_abandoned == 0


def test_hung_generator_is_forced_and_its_late_frame_is_dropped():
    release = threading.Event()
    reached = threading.Event()

    def hang(number, chunk):
        if number == 1 and chunk == 0:
            reached.set()
            release.wait(WAIT)

    sink = Sink()
    gen = FakeFrameGenerator(FAST, honours_stop=False, on_chunk=hang)
    ctl = WithdrawalController(gen, sink, stop_bound=0.05)
    ctl.start()
    assert reached.wait(WAIT)
    result = ctl.withdraw()
    assert result.outcome == FORCED
    assert result.frames_delivered == 1
    assert result.frames_dropped_after_withdrawal == 0
    assert not ctl.join(0)
    release.set()
    assert ctl.join(WAIT)
    assert sink.numbers() == [0]
    assert ctl.frames_dropped_after_withdrawal == 1
    assert ctl.frames_delivered == 1


def test_no_frame_is_delivered_after_the_gate_closes():
    sink = Sink()
    ctl = WithdrawalController(FakeFrameGenerator(FAST), sink, stop_bound=2.0)
    ctl.start()
    for _ in range(int(WAIT / 0.001)):
        if ctl.frames_delivered >= 5:
            break
        threading.Event().wait(0.001)
    result = ctl.withdraw()
    assert ctl.join(WAIT)
    threading.Event().wait(0.05)
    assert sink.numbers() == list(range(result.frames_delivered))
    assert result.last_frame_delivered_at <= result.gate_closed_at


def test_withdrawal_before_start_blocks_generation():
    sink = Sink()
    ctl = WithdrawalController(FakeFrameGenerator(FAST), sink, stop_bound=1.0)
    result = ctl.withdraw()
    assert result.outcome == CLEAN
    assert result.frames_delivered == 0
    assert result.last_frame_delivered_at is None
    with pytest.raises(RuntimeError):
        ctl.start()
    assert sink.numbers() == []


def test_start_twice_is_refused():
    ctl = WithdrawalController(FakeFrameGenerator(FAST), Sink(), stop_bound=1.0)
    ctl.start()
    with pytest.raises(RuntimeError):
        ctl.start()
    ctl.withdraw()


def test_repeated_withdrawals_return_the_first_result():
    ctl = WithdrawalController(FakeFrameGenerator(FAST), Sink(), stop_bound=1.0)
    ctl.start()
    results = []
    threads = [threading.Thread(target=lambda: results.append(ctl.withdraw())) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(WAIT)
    assert len(results) == 4
    assert all(r is results[0] for r in results)
    assert ctl.withdraw() is results[0]


def test_result_echoes_the_settings_and_bound():
    ctl = WithdrawalController(FakeFrameGenerator(FAST), Sink(), stop_bound=0.75)
    ctl.start()
    result = ctl.withdraw()
    assert result.settings == FAST
    assert result.stop_bound == 0.75


def test_generator_that_ends_by_itself_gives_a_clean_result():
    settings = GeneratorSettings(rate_fps=500, frame_size=64, production_seconds=0.0, max_frames=3)
    sink = Sink()
    ctl = WithdrawalController(FakeFrameGenerator(settings), sink, stop_bound=1.0)
    ctl.start()
    assert ctl.join(WAIT)
    result = ctl.withdraw()
    assert result.outcome == CLEAN
    assert sink.numbers() == [0, 1, 2]
    assert result.stop_seconds == pytest.approx(result.gate_closed_at - result.withdrawn_at)


def test_sink_error_closes_the_gate():
    def sink(frame):
        if frame_number(frame) == 1:
            raise RuntimeError("sink failed")

    ctl = WithdrawalController(FakeFrameGenerator(FAST), sink, stop_bound=1.0)
    ctl.start()
    assert ctl.join(WAIT)
    result = ctl.withdraw()
    assert result.error == "RuntimeError"
    assert result.frames_delivered == 1


def test_generator_error_closes_the_gate():
    class Broken:
        settings = None

        def produce(self, number, stop):
            raise OSError("generator failed")

    sink = Sink()
    ctl = WithdrawalController(Broken(), sink, stop_bound=1.0)
    ctl.start()
    assert ctl.join(WAIT)
    result = ctl.withdraw()
    assert result.error == "OSError"
    assert sink.numbers() == []


def test_withdraw_from_the_sink_closes_the_gate_and_raises():
    holder = {}
    raised = []

    def sink(frame):
        try:
            holder["ctl"].withdraw()
        except RuntimeError as exc:
            raised.append(exc)
            raise

    ctl = WithdrawalController(FakeFrameGenerator(FAST), sink, stop_bound=1.0)
    holder["ctl"] = ctl
    ctl.start()
    assert ctl.join(WAIT)
    assert len(raised) == 1
    assert ctl.is_withdrawn
    result = ctl.withdraw()
    assert result.frames_delivered == 0
    assert result.error == "RuntimeError"


def test_sink_that_catches_reentrant_withdraw_returns_a_stable_result():
    holder = {}
    caught = []

    def sink(frame):
        try:
            holder["ctl"].withdraw()
        except RuntimeError as exc:
            caught.append(exc)

    ctl = WithdrawalController(FakeFrameGenerator(FAST), sink, stop_bound=1.0)
    holder["ctl"] = ctl
    ctl.start()
    assert ctl.join(WAIT)

    result = ctl.withdraw()

    assert len(caught) == 1
    assert result.frames_delivered == 1
    assert result.last_frame_delivered_at <= result.stopped_at
    assert ctl.withdraw() is result


@pytest.mark.parametrize("bound", [0, -1, 61, float("nan"), float("inf"), True, "1", None])
def test_bad_stop_bound_is_refused(bound):
    with pytest.raises(ValueError):
        WithdrawalController(FakeFrameGenerator(FAST), Sink(), stop_bound=bound)


def test_generator_and_sink_are_checked():
    with pytest.raises(TypeError):
        WithdrawalController(object(), Sink(), stop_bound=1.0)
    with pytest.raises(TypeError):
        WithdrawalController(FakeFrameGenerator(FAST), "not callable", stop_bound=1.0)


def test_generator_that_ends_after_the_bound_is_forced_even_if_the_wait_saw_it_end():
    now = [0.0]
    pause = PauseAt(frame=1, chunk=0)
    sink = Sink()

    def late_exit(number, chunk):
        pause(number, chunk)
        if (number, chunk) == pause.at:
            now[0] = 5.0

    gen = FakeFrameGenerator(FAST, on_chunk=late_exit)
    ctl = WithdrawalController(gen, sink, stop_bound=1.0, clock=lambda: now[0])
    pause.controller = ctl
    ctl.start()
    assert pause.reached.wait(WAIT)
    result = ctl.withdraw()
    assert result.outcome == FORCED
    assert result.stop_seconds >= result.stop_bound
