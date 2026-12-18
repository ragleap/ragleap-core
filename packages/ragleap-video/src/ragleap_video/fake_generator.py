"""A fake frame generator for testing withdrawal during generation (issue 2093). Standard library only.

It produces numbered dummy frames: plain bytes with a short header and zero padding. There is no image, no face, no model and no
network. Each frame takes a stated simulated production time, split into equal chunks; a cooperative generator checks the stop
signal between chunks, so a withdrawal can land while a frame is half produced. A chunk itself cannot be interrupted, the way a
step of a real model could not be. Between frames the generator waits for the next slot of the stated rate; that wait ends early
when the stop signal is set. A generator built with honours_stop=False ignores the signal, to test the forced path.

Frame layout: the 4 bytes b"RLVF", the frame number as an unsigned 64-bit big-endian integer, then zero bytes up to frame_size.
Timing comes from time.sleep and threading.Event.wait on one machine; it is simulated, not measured on any real system.
"""

import math
import struct
import threading
import time
from dataclasses import dataclass

MAGIC = b"RLVF"
HEADER = struct.Struct(">4sQ")
HEADER_SIZE = HEADER.size
MAX_FRAME_SIZE = 8 * 1024 * 1024
MAX_RATE_FPS = 1000.0
MAX_PRODUCTION_SECONDS = 60.0
MAX_CHUNKS = 1000


def _check_number(name, value, low, high, low_inclusive):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number")
    if value > high or value < low or (value == low and not low_inclusive):
        bound = "at least" if low_inclusive else "more than"
        raise ValueError(f"{name} must be {bound} {low} and at most {high}")


def _check_int(name, value, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")


@dataclass(frozen=True)
class GeneratorSettings:
    """What the fake generator does: frames per second, bytes per frame, simulated production time per frame and its chunks."""

    rate_fps: float
    frame_size: int
    production_seconds: float
    chunks_per_frame: int = 1
    max_frames: int | None = None

    def __post_init__(self):
        _check_number("rate_fps", self.rate_fps, 0.0, MAX_RATE_FPS, low_inclusive=False)
        _check_int("frame_size", self.frame_size, HEADER_SIZE, MAX_FRAME_SIZE)
        _check_number("production_seconds", self.production_seconds, 0.0, MAX_PRODUCTION_SECONDS, low_inclusive=True)
        _check_int("chunks_per_frame", self.chunks_per_frame, 1, MAX_CHUNKS)
        if self.max_frames is not None:
            _check_int("max_frames", self.max_frames, 1, 2**63 - 1)

    @property
    def frame_interval(self):
        return 1.0 / self.rate_fps

    @property
    def chunk_seconds(self):
        return self.production_seconds / self.chunks_per_frame


def make_frame(number, frame_size):
    """A dummy frame: header with the frame number, then zero bytes up to frame_size."""
    _check_int("frame_size", frame_size, HEADER_SIZE, MAX_FRAME_SIZE)
    return HEADER.pack(MAGIC, number) + bytes(frame_size - HEADER_SIZE)


def frame_number(frame):
    """The frame number in a frame from make_frame. Raises ValueError for anything else."""
    if not isinstance(frame, (bytes, bytearray)) or len(frame) < HEADER_SIZE:
        raise ValueError("not a fake frame: too short")
    magic, number = HEADER.unpack_from(frame)
    if magic != MAGIC:
        raise ValueError("not a fake frame: wrong magic")
    return number


class FakeFrameGenerator:
    """Produces numbered dummy frames at a stated rate. produce() returns a frame, or None when it stopped or ran out of frames.

    sleep and wait are injectable: sleep(seconds) runs one chunk, wait(event, seconds) waits for the next frame slot. on_chunk,
    if given, is called as on_chunk(frame_number, chunk_index) after each chunk, so a test can send a withdrawal at an exact point.
    """

    def __init__(self, settings, *, honours_stop=True, sleep=time.sleep, wait=None, clock=time.monotonic, on_chunk=None):
        if not isinstance(settings, GeneratorSettings):
            raise TypeError("settings must be a GeneratorSettings")
        self.settings = settings
        self.honours_stop = bool(honours_stop)
        self._sleep = sleep
        self._wait = wait if wait is not None else (lambda event, seconds: event.wait(seconds))
        self._clock = clock
        self._on_chunk = on_chunk
        self._next_slot = None
        self.frames_produced = 0
        self.frames_abandoned = 0

    def _stop_requested(self, stop):
        return self.honours_stop and stop.is_set()

    def _wait_for_slot(self, stop):
        if self._next_slot is None:
            return
        remaining = self._next_slot - self._clock()
        if remaining <= 0:
            return
        if self.honours_stop:
            self._wait(stop, remaining)
        else:
            self._sleep(remaining)

    def produce(self, number, stop):
        """Produce frame `number`. `stop` is a threading.Event; a cooperative generator checks it before and between chunks."""
        if not isinstance(stop, threading.Event):
            raise TypeError("stop must be a threading.Event")
        limit = self.settings.max_frames
        if limit is not None and self.frames_produced >= limit:
            return None
        self._wait_for_slot(stop)
        if self._stop_requested(stop):
            return None
        started = self._clock()
        for chunk in range(self.settings.chunks_per_frame):
            if chunk and self._stop_requested(stop):
                self.frames_abandoned += 1
                return None
            self._sleep(self.settings.chunk_seconds)
            if self._on_chunk is not None:
                self._on_chunk(number, chunk)
        self._next_slot = started + self.settings.frame_interval
        self.frames_produced += 1
        return make_frame(number, self.settings.frame_size)
