"""Tests of the fake frame generator. No real sleeping: sleep, wait and the clock are fakes, so these are exact and fast."""

import threading

import pytest
from ragleap_video.fake_generator import (
    HEADER_SIZE,
    MAX_FRAME_SIZE,
    FakeFrameGenerator,
    GeneratorSettings,
    frame_number,
    make_frame,
)


class FakeTime:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []
        self.waits = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def wait(self, event, seconds):
        self.waits.append(seconds)
        self.now += seconds
        return event.is_set()


def make_generator(settings, honours_stop=True, on_chunk=None):
    t = FakeTime()
    gen = FakeFrameGenerator(settings, honours_stop=honours_stop, sleep=t.sleep, wait=t.wait, clock=t.clock, on_chunk=on_chunk)
    return gen, t


def test_frame_is_header_then_zero_padding():
    frame = make_frame(7, 64)
    assert len(frame) == 64
    assert frame[:4] == b"RLVF"
    assert frame_number(frame) == 7
    assert frame[HEADER_SIZE:] == bytes(64 - HEADER_SIZE)


def test_frame_number_refuses_other_bytes():
    with pytest.raises(ValueError):
        frame_number(b"short")
    with pytest.raises(ValueError):
        frame_number(b"XXXX" + bytes(20))
    with pytest.raises(ValueError):
        frame_number("RLVF not bytes")


def test_frames_are_numbered_in_order_and_sized():
    gen, _ = make_generator(GeneratorSettings(rate_fps=10, frame_size=128, production_seconds=0.02))
    stop = threading.Event()
    frames = [gen.produce(i, stop) for i in range(5)]
    assert [frame_number(f) for f in frames] == [0, 1, 2, 3, 4]
    assert all(len(f) == 128 for f in frames)
    assert gen.frames_produced == 5


def test_production_time_is_split_into_chunks():
    gen, t = make_generator(GeneratorSettings(rate_fps=1, frame_size=64, production_seconds=0.4, chunks_per_frame=4))
    gen.produce(0, threading.Event())
    assert t.sleeps == pytest.approx([0.1, 0.1, 0.1, 0.1])


def test_generator_waits_for_the_next_slot_of_the_rate():
    gen, t = make_generator(GeneratorSettings(rate_fps=10, frame_size=64, production_seconds=0.03))
    stop = threading.Event()
    gen.produce(0, stop)
    gen.produce(1, stop)
    assert t.waits == pytest.approx([0.07])
    assert t.now == pytest.approx(0.13)


def test_slow_generator_does_not_wait_between_frames():
    gen, t = make_generator(GeneratorSettings(rate_fps=10, frame_size=64, production_seconds=0.5))
    stop = threading.Event()
    gen.produce(0, stop)
    gen.produce(1, stop)
    assert t.waits == []
    assert t.now == pytest.approx(1.0)


def test_max_frames_ends_the_stream():
    gen, _ = make_generator(GeneratorSettings(rate_fps=100, frame_size=64, production_seconds=0.0, max_frames=2))
    stop = threading.Event()
    assert gen.produce(0, stop) is not None
    assert gen.produce(1, stop) is not None
    assert gen.produce(2, stop) is None


def test_cooperative_generator_does_not_start_a_frame_after_stop():
    gen, t = make_generator(GeneratorSettings(rate_fps=10, frame_size=64, production_seconds=0.1))
    stop = threading.Event()
    stop.set()
    assert gen.produce(0, stop) is None
    assert t.sleeps == []
    assert gen.frames_abandoned == 0


def test_cooperative_generator_abandons_a_half_made_frame():
    stop = threading.Event()

    def on_chunk(number, chunk):
        if chunk == 1:
            stop.set()

    gen, t = make_generator(GeneratorSettings(rate_fps=1, frame_size=64, production_seconds=0.4, chunks_per_frame=4), on_chunk=on_chunk)
    assert gen.produce(0, stop) is None
    assert len(t.sleeps) == 2
    assert gen.frames_abandoned == 1
    assert gen.frames_produced == 0


def test_generator_that_ignores_stop_finishes_the_frame():
    stop = threading.Event()

    def on_chunk(number, chunk):
        if chunk == 1:
            stop.set()

    gen, t = make_generator(
        GeneratorSettings(rate_fps=1, frame_size=64, production_seconds=0.4, chunks_per_frame=4), honours_stop=False, on_chunk=on_chunk
    )
    frame = gen.produce(0, stop)
    assert frame_number(frame) == 0
    assert len(t.sleeps) == 4
    assert gen.produce(1, stop) is not None


def test_produce_needs_a_threading_event():
    gen, _ = make_generator(GeneratorSettings(rate_fps=1, frame_size=64, production_seconds=0.0))
    with pytest.raises(TypeError):
        gen.produce(0, None)


def test_generator_needs_settings():
    with pytest.raises(TypeError):
        FakeFrameGenerator({"rate_fps": 1})


@pytest.mark.parametrize(
    "kwargs",
    [
        {"rate_fps": 0},
        {"rate_fps": -1},
        {"rate_fps": float("nan")},
        {"rate_fps": float("inf")},
        {"rate_fps": 1001},
        {"rate_fps": True},
        {"rate_fps": "30"},
        {"frame_size": HEADER_SIZE - 1},
        {"frame_size": MAX_FRAME_SIZE + 1},
        {"frame_size": 64.0},
        {"production_seconds": -0.1},
        {"production_seconds": 61},
        {"production_seconds": float("nan")},
        {"chunks_per_frame": 0},
        {"chunks_per_frame": 1001},
        {"chunks_per_frame": 2.0},
        {"max_frames": 0},
        {"max_frames": True},
    ],
)
def test_bad_settings_are_refused(kwargs):
    base = {"rate_fps": 30, "frame_size": 64, "production_seconds": 0.01}
    with pytest.raises(ValueError):
        GeneratorSettings(**{**base, **kwargs})


def test_settings_at_the_limits_are_accepted():
    GeneratorSettings(rate_fps=1000, frame_size=HEADER_SIZE, production_seconds=0, chunks_per_frame=1000)
    GeneratorSettings(rate_fps=0.001, frame_size=MAX_FRAME_SIZE, production_seconds=60, max_frames=1)
