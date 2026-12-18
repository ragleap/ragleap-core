"""The record of one stop after a consent withdrawal (issue 2093). Standard library only.

All times come from the controller's clock (time.monotonic by default) and are in seconds on that clock. The clock starts at
withdrawn_at, the moment the withdrawal reached the controller. stop_seconds runs from there to stopped_at:

- clean: the generator stopped by itself within the bound, and stopped_at is when it did.
- forced: the generator was still running when the bound ran out. stopped_at is when the controller gave up waiting. The delivery
  gate was closed at the withdrawal, so no frame reached the sink after it, but Python cannot kill a thread: the generator may
  still be computing, and frames it finishes later are dropped. frames_dropped_after_withdrawal is a count at stopped_at.

last_frame_emitted_at is when the generator last finished a frame, delivered or dropped. last_frame_delivered_at is when the sink
last returned. A frame finished after the withdrawal is never delivered, so last_frame_delivered_at is never after withdrawn_at.
"""

from dataclasses import dataclass

CLEAN = "clean"
FORCED = "forced"
OUTCOMES = (CLEAN, FORCED)


@dataclass(frozen=True)
class StopResult:
    outcome: str
    withdrawn_at: float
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
        if self.stopped_at < self.withdrawn_at:
            raise ValueError("stopped_at must not be before withdrawn_at")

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
