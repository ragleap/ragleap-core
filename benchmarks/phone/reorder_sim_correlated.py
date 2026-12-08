"""Reorder buffer under correlated delay and burst loss (benchmarks/phone/README.md). Extends reorder_sim.py.

Usage, from the repository root:
    PYTHONPATH=packages/ragleap-phone/src python3 benchmarks/phone/reorder_sim_correlated.py

Delay follows an AR(1) process with correlation 0.9 (it drifts, as on a real link, so neighbouring packets resemble each other); burst
loss is a two-state model (good to bad with probability 0.02 per packet, back with 0.3). Hand-built packets, a fake clock, seeded random
numbers: no sockets, no real network, no recognition. The second table measures the wait the buffer adds to each packet.
"""

import math
import random
import statistics
import struct

from reorder_sim import Clock, N, SRC
from ragleap_phone import rtp
from ragleap_phone.endpoint import EndpointConfig, RtpCall
from ragleap_phone.reorder import ReorderBuffer

SEEDS = (1, 2, 3)
DEPTHS = (0, 1, 3, 10)
SIGMAS = (10, 20, 40)
RHO = 0.9


def schedule(sigma_ms, burst, seed):
    rng = random.Random(seed * 1000 + sigma_ms + (7 if burst else 0))
    x = rng.gauss(0, sigma_ms)
    k = math.sqrt(1 - RHO * RHO)
    bad = False
    events = []
    for i in range(N):
        x = RHO * x + k * sigma_ms * rng.gauss(0, 1)
        delay = min(max(2 * sigma_ms + x, 0.0), 6.0 * sigma_ms)
        if burst:
            if bad:
                if rng.random() < 0.3:
                    bad = False
            elif rng.random() < 0.02:
                bad = True
            if bad:
                continue
        events.append((i * 0.02 + 0.05 + delay / 1000.0, i))
    events.sort()
    return events


def late_percent(events):
    top = -1
    late = 0
    for _, i in events:
        if i < top:
            late += 1
        top = max(top, i)
    return 100.0 * late / len(events)


def run_events(depth, events):
    base = 1000.0
    clk = Clock(base)
    cfg = EndpointConfig(law="ulaw", remote_ip="10.0.0.5", remote_port=4000, reorder_depth=depth)
    call = RtpCall(cfg, clock=clk)
    next_poll = base
    for arrive, i in events:
        t = base + arrive
        while next_poll < t:
            clk.t = next_poll
            call.poll()
            next_poll += 0.02
        clk.t = t
        call.on_datagram(rtp.build(0, i & 0xFFFF, 160 * i, 7, b"\x80" * 160), SRC)
    clk.t += 11
    call.tick()
    return 100.0 * call.counts["accepted"] / len(events)


def added_waits(depth, events):
    """Milliseconds each packet waited in the buffer, from its arrival to its release (0 when it passes straight through)."""
    buf = ReorderBuffer(depth)
    arrival = {}
    waits = []

    def out(datagrams, t):
        for d in datagrams:
            waits.append((t - arrival[struct.unpack("!H", d[2:4])[0]]) * 1000.0)

    next_poll = 0.0
    for arrive, i in events:
        while next_poll < arrive:
            out(buf.release_due(next_poll), next_poll)
            next_poll += 0.02
        arrival[i] = arrive
        out(buf.push(rtp.build(0, i, 160 * i, 7, b"\x80" * 160), arrive), arrive)
    out(buf.flush(), events[-1][0])
    return waits


def main():
    print("correlated delay (AR(1), rho %.1f), optional burst loss; kept = percent of arrived packets accepted; mean of %d seeds, %d packets" % (RHO, len(SEEDS), N))
    print("%-22s %7s" % ("case", "late%") + "".join("%8s" % ("d=%d" % d) for d in DEPTHS) + "   lost%")
    for sigma in SIGMAS:
        for burst in (False, True):
            evs = [schedule(sigma, burst, s) for s in SEEDS]
            late = statistics.mean(late_percent(e) for e in evs)
            lost = statistics.mean(100.0 * (N - len(e)) / N for e in evs)
            row = [statistics.mean(run_events(d, e) for e in evs) for d in DEPTHS]
            print("%-22s %7.1f" % ("sigma %2d ms %s" % (sigma, "bursts" if burst else "no loss"), late) + "".join("%8.1f" % v for v in row) + "%8.1f" % lost)
    print()
    print("added wait per packet in the buffer, milliseconds, all packets of 3 seeds, no loss")
    print("%-14s %-6s %8s %8s %8s" % ("case", "depth", "mean", "p95", "max"))
    for sigma in SIGMAS:
        evs = [schedule(sigma, False, s) for s in SEEDS]
        for d in (1, 3, 10):
            waits = sorted(w for e in evs for w in added_waits(d, e))
            print("%-14s %-6d %8.1f %8.1f %8.1f" % ("sigma %2d ms" % sigma, d, statistics.mean(waits), waits[int(0.95 * len(waits))], waits[-1]))


if __name__ == "__main__":
    main()
