"""A controller that stops video generation when consent is withdrawn (issue 2093, point 4 of issue 2092). Standard library only.

The controller runs a generator on one daemon thread and hands each frame to a sink. withdraw() is the withdrawal signal. It:

1. sets the stop event, so a cooperative generator stops at its next check;
2. closes the delivery gate under the same lock that every delivery holds, so once withdraw() has closed the gate no frame
   reaches the sink, ever; a frame the generator finishes later is dropped and counted;
3. waits up to stop_bound seconds of real time for the generator thread to end, and returns a StopResult that says clean (it
   ended in time) or forced (it did not; the gate stays closed, but the thread is left running because Python cannot kill one).

If the generator or the sink raises, the gate closes and the thread ends (fail closed); the error type is kept for the result.
start() after a withdrawal is refused. A second withdraw() returns the first result. withdraw() must be called from another
thread than the generator's: called from the generator or the sink, it closes the gate and then raises RuntimeError.

Timing is simulated with the fake generator in fake_generator.py on one machine; nothing here was run with a real model.
"""

import math
import threading
import time

from .fake_generator import MAX_PRODUCTION_SECONDS
from .stop_result import CLEAN, FORCED, StopResult

MAX_STOP_BOUND = MAX_PRODUCTION_SECONDS


class WithdrawalController:
    def __init__(self, generator, sink, *, stop_bound, clock=time.monotonic):
        if not callable(getattr(generator, "produce", None)):
            raise TypeError("generator must have a produce(number, stop) method")
        if not callable(sink):
            raise TypeError("sink must be callable")
        if isinstance(stop_bound, bool) or not isinstance(stop_bound, (int, float)) or not math.isfinite(stop_bound):
            raise ValueError("stop_bound must be a finite number of seconds")
        if not 0 < stop_bound <= MAX_STOP_BOUND:
            raise ValueError(f"stop_bound must be more than 0 and at most {MAX_STOP_BOUND} seconds")
        self._generator = generator
        self._sink = sink
        self.stop_bound = float(stop_bound)
        self._clock = clock
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._exited = threading.Event()
        self._result_ready = threading.Event()
        self._thread = None
        self._gate_open = True
        self._withdrawn_at = None
        self._gate_closed_at = None
        self._exited_at = None
        self._delivered = 0
        self._dropped = 0
        self._last_delivered_at = None
        self._last_emitted_at = None
        self._error = None
        self._result = None
        self._result_claimed = False

    @property
    def is_withdrawn(self):
        with self._lock:
            return self._withdrawn_at is not None

    @property
    def frames_delivered(self):
        with self._lock:
            return self._delivered

    @property
    def frames_dropped_after_withdrawal(self):
        """Frames finished after the withdrawal and dropped. Unlike the StopResult, this keeps counting after a forced stop."""
        with self._lock:
            return self._dropped

    def join(self, timeout=None):
        """Wait for the generator thread to end. Returns True if it has ended or never started."""
        if self._thread is None:
            return True
        return self._exited.wait(timeout)

    def start(self):
        with self._lock:
            if self._withdrawn_at is not None:
                raise RuntimeError("consent was withdrawn; generation cannot start")
            if self._thread is not None:
                raise RuntimeError("already started")
            self._thread = threading.Thread(target=self._run, name="ragleap-video-generator", daemon=True)
            self._thread.start()

    def _deliver(self, frame):
        """Deliver one frame under the lock. Returns False when the gate is closed and the frame was dropped."""
        emitted = self._clock()
        with self._lock:
            self._last_emitted_at = emitted
            if not self._gate_open:
                if self._withdrawn_at is not None:
                    self._dropped += 1
                return False
            self._sink(frame)
            self._delivered += 1
            self._last_delivered_at = self._clock()
            return True

    def _run(self):
        number = 0
        try:
            while not self._stop.is_set():
                frame = self._generator.produce(number, self._stop)
                if frame is None or not self._deliver(frame):
                    break
                number += 1
        except Exception as exc:  # noqa: BLE001 (any failure must close the gate; the type is kept for the result)
            with self._lock:
                self._gate_open = False
                self._error = type(exc).__name__
        finally:
            with self._lock:
                self._exited_at = self._clock()
            self._exited.set()

    def _close_gate(self, withdrawn_at):
        """Close the gate and keep the first withdrawal time. The caller holds the lock or is the generator thread."""
        self._gate_open = False
        if self._withdrawn_at is None:
            self._withdrawn_at = withdrawn_at
            self._gate_closed_at = max(withdrawn_at, self._clock())

    def withdraw(self):
        """The withdrawal signal. Closes the gate, waits up to stop_bound for the generator to end, returns a StopResult."""
        withdrawn_at = self._clock()
        self._stop.set()
        if self._thread is not None and threading.current_thread() is self._thread:
            # The worker holds the lock while it is in the sink, and it is the only thread that delivers, so no lock is needed.
            self._close_gate(withdrawn_at)
            raise RuntimeError("withdraw() was called from the generator thread; the gate is closed, call it from another thread")
        with self._lock:
            self._close_gate(withdrawn_at)
            first = not self._result_claimed
            self._result_claimed = True
            thread = self._thread
            deadline = self._withdrawn_at + self.stop_bound
        if not first:
            self._result_ready.wait()
            return self._result
        if thread is not None:
            self._exited.wait(max(0.0, deadline - self._clock()))
        self._result = self._snapshot(deadline, thread is None)
        self._result_ready.set()
        return self._result

    def _snapshot(self, deadline, never_started):
        """Clean only if the thread ended by the deadline, judged by its own exit time, not by when the wait returned."""
        with self._lock:
            in_time = never_started or (self._exited_at is not None and self._exited_at <= deadline)
            if never_started:
                stopped_at = self._gate_closed_at
            elif in_time:
                stopped_at = max(self._exited_at, self._gate_closed_at)
            else:
                stopped_at = max(self._clock(), self._gate_closed_at)
            return StopResult(
                outcome=CLEAN if in_time else FORCED,
                withdrawn_at=self._withdrawn_at,
                gate_closed_at=self._gate_closed_at,
                stopped_at=stopped_at,
                stop_bound=self.stop_bound,
                frames_delivered=self._delivered,
                frames_dropped_after_withdrawal=self._dropped,
                last_frame_delivered_at=self._last_delivered_at,
                last_frame_emitted_at=self._last_emitted_at,
                settings=getattr(self._generator, "settings", None),
                error=self._error,
            )
