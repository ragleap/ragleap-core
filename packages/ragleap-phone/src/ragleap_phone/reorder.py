"""An opt-in reorder buffer for the receive path (docs/design/jitter-buffer.md). Standard library only; no sockets, no clock of its own.

It sits in front of rtp.Receiver and puts datagrams in sequence order when they arrive slightly out of order. Depth 0 (the default)
passes every datagram through unchanged. A packet that arrives ahead of the expected sequence is held until the missing ones arrive,
until more than `depth` packets are held, or until the oldest held packet has waited depth times 20 ms; the missing ones are then given
up and counted, and the Receiver works out the gap from the timestamps as it does today. No audio is made up for a missing packet.
Memory is bounded by depth + 1 datagrams. The first valid datagram fixes the SSRC, as in the Receiver; a datagram that cannot be read
as RTP, or that has another SSRC, passes through unchanged for the Receiver to count. Large jumps use the Receiver's limits. The depth
and the wait are starting values and have not been measured on a real network. Not thread-safe. Not wired into the endpoint yet.
"""

import struct

from . import rtp

PACKET_SECONDS = 0.02
MAX_DEPTH = 10
COUNTERS = ("held", "reordered", "gaps_given_up", "late", "duplicate", "jumps", "other_ssrc")


def _peek(datagram):
    """(sequence, ssrc) of a datagram that looks like RTP, else None. A cheap look only: rtp.Receiver still makes the full checks."""
    if not isinstance(datagram, (bytes, bytearray)) or len(datagram) < 12 or datagram[0] >> 6 != 2:
        return None
    sequence, _timestamp, ssrc = struct.unpack("!HII", bytes(datagram[2:12]))
    return sequence, ssrc


class ReorderBuffer:
    """push(datagram, now) returns the datagrams to hand on, in order; release_due(now) returns those whose wait is over; flush()
    returns everything still held. `now` is a time in seconds from any steady clock chosen by the caller."""

    def __init__(self, depth=0):
        if isinstance(depth, bool) or not isinstance(depth, int) or not 0 <= depth <= MAX_DEPTH:
            raise ValueError("depth must be an integer from 0 to %d" % MAX_DEPTH)
        self.depth = depth
        self.counts = {name: 0 for name in COUNTERS}
        self._wait = depth * PACKET_SECONDS
        self._ssrc = None
        self._next = None
        self._held = {}

    @property
    def pending(self):
        """How many datagrams are held now."""
        return len(self._held)

    def _drain(self):
        out = []
        while self._next in self._held:
            out.append(self._held.pop(self._next)[0])
            self._next = (self._next + 1) & 0xFFFF
        return out

    def _give_up(self):
        lowest = min(self._held, key=lambda s: (s - self._next) & 0xFFFF)
        self.counts["gaps_given_up"] += (lowest - self._next) & 0xFFFF
        self._next = lowest
        return self._drain()

    def push(self, datagram, now):
        if self.depth == 0:
            return [datagram]
        seen = _peek(datagram)
        if seen is None:
            return [datagram]
        sequence, ssrc = seen
        if self._ssrc is None:
            self._ssrc = ssrc
            self._next = (sequence + 1) & 0xFFFF
            return [datagram]
        if ssrc != self._ssrc:
            self.counts["other_ssrc"] += 1
            return [datagram]
        delta = rtp.seq_delta(sequence, self._next)
        if delta == 0:
            if self._held:
                self.counts["reordered"] += 1
            self._next = (sequence + 1) & 0xFFFF
            return [datagram] + self._drain()
        if delta < -rtp.MAX_MISORDER or delta > rtp.MAX_DROPOUT:
            self.counts["jumps"] += 1
            out = self.flush()
            self._next = (sequence + 1) & 0xFFFF
            return out + [datagram]
        if delta < 0:
            self.counts["late"] += 1
            return [datagram]
        if sequence in self._held:
            self.counts["duplicate"] += 1
            return []
        self._held[sequence] = (datagram, now)
        self.counts["held"] += 1
        out = []
        while len(self._held) > self.depth:
            out += self._give_up()
        return out

    def release_due(self, now):
        out = []
        while self._held:
            oldest = min(t for _, t in self._held.values())
            if now - oldest < self._wait:
                break
            out += self._give_up()
        return out

    def flush(self):
        out = []
        while self._held:
            out += self._give_up()
        return out
