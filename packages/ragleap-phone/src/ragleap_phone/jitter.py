"""Interarrival jitter estimate for the receive path (docs/design/jitter-buffer.md). Standard library only; no clock of its own.

The estimator of RFC 3550: for two packets in order of arrival (not necessarily in sequence), D is the difference between the spacing
of their arrival times and the spacing of their RTP timestamps, both in timestamp units; the estimate moves one sixteenth of the way
towards |D| with each packet: J = J + (|D| - J) / 16, as read in RFC 3550 section 6.4.1. Timestamp differences are signed 32-bit so wrap-around works. The value is in timestamp units (8000 per second for G.711);
`milliseconds` converts it. Not thread-safe. Tested with hand-computed values, not on a real network.
"""

import math


class JitterEstimator:
    def __init__(self, clock_rate=8000):
        if isinstance(clock_rate, bool) or not isinstance(clock_rate, int) or clock_rate < 1:
            raise ValueError("clock_rate must be an integer of at least 1")
        self.clock_rate = clock_rate
        self.count = 0
        self.samples = 0.0
        self._prev = None

    @property
    def milliseconds(self):
        return self.samples * 1000.0 / self.clock_rate

    def observe(self, rtp_timestamp, arrival_seconds):
        """Take one packet in order of arrival: its RTP timestamp and its arrival time in seconds from any steady clock."""
        if (isinstance(rtp_timestamp, bool) or not isinstance(rtp_timestamp, int)
                or not 0 <= rtp_timestamp <= 0xFFFFFFFF):
            raise ValueError("rtp_timestamp must be an unsigned 32-bit integer")
        try:
            valid_arrival = (
                not isinstance(arrival_seconds, bool)
                and isinstance(arrival_seconds, (int, float))
                and math.isfinite(float(arrival_seconds))
            )
        except (OverflowError, TypeError):
            valid_arrival = False
        if not valid_arrival:
            raise ValueError("arrival_seconds must be a finite number")
        if self._prev is not None:
            prev_ts, prev_arrival = self._prev
            ts_diff = ((rtp_timestamp - prev_ts + 0x80000000) & 0xFFFFFFFF) - 0x80000000
            d = (arrival_seconds - prev_arrival) * self.clock_rate - ts_diff
            self.samples += (abs(d) - self.samples) / 16.0
        self._prev = (rtp_timestamp, arrival_seconds)
        self.count += 1
