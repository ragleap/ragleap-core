"""Opt-in, bounded asynchronous delivery of already-finished trace records."""

from __future__ import annotations

from collections import deque
import math
import threading
from typing import Any


def _timeout(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("timeout must be a finite non-negative number")
    if not 0 <= value <= threading.TIMEOUT_MAX or not math.isfinite(value):
        raise ValueError("timeout must be a finite non-negative number within threading.TIMEOUT_MAX")
    return float(value)


class BackgroundExporter:
    """Wrap an exporter with one worker and a bounded pending queue.

    `overflow` is "drop_newest" (default) or "drop_oldest". Pending capacity
    excludes the one in-flight export. Only the worker calls the underlying
    export method and optional close method. Do not use the delegate elsewhere.
    """

    def __init__(
        self, exporter: Any, *, capacity: int = 256, overflow: str = "drop_newest"
    ) -> None:
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            raise ValueError("capacity must be a positive integer")
        if overflow not in ("drop_newest", "drop_oldest"):
            raise ValueError("overflow must be drop_newest or drop_oldest")
        if not callable(getattr(exporter, "export", None)):
            raise TypeError("exporter must have a callable export method")
        self._exporter = exporter
        self._capacity = capacity
        self._overflow = overflow
        self._condition = threading.Condition()
        self._queue: deque[tuple[int, dict[str, Any]]] = deque()
        self._ticket = 0
        self._inflight: int | None = None
        self._closing = False
        self._exported = 0
        self._failed = 0
        self._overflow_dropped = 0
        self._closed_dropped = 0
        self._close_failures = 0
        self._worker = threading.Thread(
            target=self._run, name="ragleap-trace-export", daemon=True
        )
        self._worker.start()

    @property
    def stats(self) -> dict[str, int]:
        """A consistent snapshot of counts, not individual record contents."""
        with self._condition:
            return {
                "exported": self._exported,
                "failed": self._failed,
                "overflow_dropped": self._overflow_dropped,
                "closed_dropped": self._closed_dropped,
                "close_failures": self._close_failures,
                "pending": len(self._queue),
                "in_flight": int(self._inflight is not None),
                "dropped": self._failed + self._overflow_dropped + self._closed_dropped,
            }

    @property
    def dropped(self) -> int:
        return self.stats["dropped"]

    @property
    def worker_alive(self) -> bool:
        return self._worker.is_alive()

    def export(self, span: dict[str, Any]) -> None:
        """Enqueue a finished span without waiting for queue space or I/O."""
        with self._condition:
            if self._closing:
                self._closed_dropped += 1
                return
            if len(self._queue) == self._capacity and self._overflow == "drop_newest":
                self._overflow_dropped += 1
                return
            # The Tracer's record is flat except for its attributes dictionary.
            # Copy both before a later synchronous exporter can mutate them.
            record = dict(span)
            if isinstance(record.get("attributes"), dict):
                record["attributes"] = dict(record["attributes"])
            if len(self._queue) == self._capacity:
                self._queue.popleft()
                self._overflow_dropped += 1
            self._ticket += 1
            self._queue.append((self._ticket, record))
            self._condition.notify_all()

    def _run(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._queue or self._closing)
                if not self._queue:
                    break
                self._inflight, record = self._queue.popleft()
            succeeded = False
            try:
                self._exporter.export(record)
                succeeded = True
            except BaseException:
                # The delegate runs only on this worker. A delegate-raised
                # exception must not strand the queue or leak its message.
                pass
            finally:
                with self._condition:
                    if succeeded:
                        self._exported += 1
                    else:
                        self._failed += 1
                    self._inflight = None
                    self._condition.notify_all()
                del record
        try:
            close = getattr(self._exporter, "close", None)
            if callable(close):
                close()
        except BaseException:
            with self._condition:
                self._close_failures += 1

    def flush(self, timeout: float = 5.0) -> bool:
        """Wait for records admitted before this call to settle (true), or time out.

        Settled means exported, failed or dropped; check counters for delivery.
        Flush does not invoke a delegate flush method or wait for later records.
        """
        timeout = _timeout(timeout)
        with self._condition:
            cutoff = self._ticket

            def settled() -> bool:
                return (
                    (self._inflight is None or self._inflight > cutoff)
                    and (not self._queue or self._queue[0][0] > cutoff)
                )

            if threading.current_thread() is self._worker:
                return settled()
            return self._condition.wait_for(settled, timeout=timeout)

    def close(self, timeout: float = 5.0) -> bool:
        """Stop admission and wait for worker shutdown, including delegate close.

        False means the worker is still alive. It continues draining in the
        background; close may be retried. Python cannot interrupt arbitrary
        blocked delegate code. Even a successful close is not a delivery
        guarantee: consult the counters.
        """
        timeout = _timeout(timeout)
        with self._condition:
            self._closing = True
            self._condition.notify_all()
        if threading.current_thread() is self._worker:
            return False
        self._worker.join(timeout)
        return not self._worker.is_alive()
