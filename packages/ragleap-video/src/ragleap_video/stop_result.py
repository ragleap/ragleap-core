"""The record of one stop after a consent withdrawal (issue 2093). Standard library only.

All times come from the controller's clock (time.monotonic by default) and are in seconds on that clock. The clock starts at
withdrawn_at, the moment the withdrawal reached the controller. gate_closed_at is when the delivery gate closed; it is later than
withdrawn_at only by the time a sink call already in progress took to return. stop_seconds runs from withdrawn_at to stopped_at:

- clean: the generator stopped by itself within the bound, and stopped_at is when it did.
- forced: the generator was still running when the bound ran out. stopped_at is when the controller gave up waiting. The delivery
  gate was closed at the withdrawal, so no frame reached the sink after it, but Python cannot kill a thread: the generator may
  still be computing, and frames it finishes later are dropped. frames_dropped_after_withdrawal is a count at stopped_at.

last_frame_emitted_at is when the generator last finished a frame, delivered or dropped. last_frame_delivered_at is when the sink
last returned. A sink may call withdraw() itself: that closes the gate during the current sink call, so its successful return can
be later than gate_closed_at. No new delivery starts after the gate closes; a completed delivery timestamp must be no later than
stopped_at.
"""

import math
from dataclasses import dataclass

CLEAN = "clean"
FORCED = "forced"
OUTCOMES = (CLEAN, FORCED)


def _finite_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


@dataclass(frozen=True)
class StopResult:
    outcome: str
    withdrawn_at: float
    gate_closed_at: float
    stopped_at: float
    stop_bound: float
    frames_delivered: int
    frames_dropped_after_withdrawal: int
    last_frame_delivered_at: float | None = None
    last_frame_emitted_at: float | None = None
    settings: object = None
    error: str | None = None

    def __post_init__(self):
        if self.outcome not in OUTCOMES:
            raise ValueError(f"outcome must be one of {OUTCOMES}")
        if not _finite_number(self.stop_bound) or self.stop_bound <= 0:
            raise ValueError("stop_bound must be a finite positive number")
        for name in ("withdrawn_at", "gate_closed_at", "stopped_at"):
            if not _finite_number(getattr(self, name)):
                raise ValueError(f"{name} must be finite")
        if not self.withdrawn_at <= self.gate_closed_at <= self.stopped_at:
            raise ValueError("times must be in order: withdrawn_at, gate_closed_at, stopped_at")
        for name in ("last_frame_delivered_at", "last_frame_emitted_at"):
            value = getattr(self, name)
            if value is not None and not _finite_number(value):
                raise ValueError(f"{name} must be finite or None")
        if self.last_frame_delivered_at is not None and self.last_frame_delivered_at > self.stopped_at:
            raise ValueError("last_frame_delivered_at cannot be after stopped_at")
        if self.last_frame_emitted_at is not None and self.last_frame_emitted_at > self.stopped_at:
            raise ValueError("last_frame_emitted_at cannot be after stopped_at")
        for name in ("frames_delivered", "frames_dropped_after_withdrawal"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")

    @property
    def stop_seconds(self):
        """Seconds from the withdrawal to the stop (clean) or to the end of the bound (forced)."""
        return self.stopped_at - self.withdrawn_at

    @property
    def emitted_after_withdrawal_seconds(self):
        """Seconds from the withdrawal to the last frame the generator finished, or 0.0 if it finished none after the withdrawal."""
        if self.last_frame_emitted_at is None or self.last_frame_emitted_at <= self.withdrawn_at:
            return 0.0
        return self.last_frame_emitted_at - self.withdrawn_at

    @property
    def is_clean(self):
        return self.outcome == CLEAN
