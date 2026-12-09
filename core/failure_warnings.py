"""Warn once when something starts failing, then remind at intervals with a count while it keeps failing.

Several places in core/ must keep working when a dependency is down: the audit write, the SSO config
load and session lookup, the user lookups on the auth path. Warning on every failure would flood the
log during an outage; warning once ever would hide a long outage behind one early line.
FailureWarnings is the middle shape, first used by core/audit.py (#1729): the first failure at a point
warns at once, further failures are counted and re-warned every interval with the count since the
last warning, and a success at that point ends the episode so the next failure warns at once again.

The helper only decides whether to warn and what count to report; the caller writes the line. Warning
lines carry the event name, the exception type and the count — never exception text, request data or
payload values — so a failure cannot leak content into the log. (The one deliberate exception is the
SSO config warning, whose text is operator-facing config detail that never holds secrets; see
core/sso.py.) State is keyed by fixed point names chosen by the caller, so it cannot grow, and a
lock guards it because these paths run on request threads.
"""
import threading
import time

DEFAULT_INTERVAL_SECONDS = 300.0


class FailureWarnings:
    """Interval-throttled failure warnings for one module's failure points."""

    def __init__(self, interval_seconds=DEFAULT_INTERVAL_SECONDS):
        self.interval_seconds = interval_seconds
        self._state = {}   # point -> {"pending": failures since the last warning, "last_warned": monotonic time or None}
        self._lock = threading.Lock()

    def failure(self, point):
        """Count one failure at `point`. Returns (warn, failures_since_last_warning, is_repeat)."""
        now = time.monotonic()
        with self._lock:
            state = self._state.setdefault(point, {"pending": 0, "last_warned": None})
            state["pending"] += 1
            if state["last_warned"] is None or now - state["last_warned"] >= self.interval_seconds:
                count = state["pending"]
                is_repeat = state["last_warned"] is not None
                state["pending"] = 0
                state["last_warned"] = now
                return True, count, is_repeat
        return False, 0, False

    def clear(self, point):
        """A success at `point` ends the episode: the next failure warns at once, as a first warning."""
        with self._lock:
            self._state.pop(point, None)


def repeat_note(count, is_repeat):
    """The " (N failures since the last warning)" suffix for a repeat warning; empty for a first warning."""
    if not is_repeat:
        return ""
    return " (%d failure%s since the last warning)" % (count, "" if count == 1 else "s")
