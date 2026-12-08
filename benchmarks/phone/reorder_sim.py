"""Simulation of the opt-in reorder buffer under synthetic jitter (docs/design/jitter-buffer.md, benchmarks/phone/README.md).

Usage, from the repository root:
    PYTHONPATH=packages/ragleap-phone/src python3 benchmarks/phone/reorder_sim.py          # table of packets kept
    PYTHONPATH=packages/ragleap-phone/src python3 benchmarks/phone/reorder_sim.py where    # which packets are lost at depth 3

Hand-built packets, a fake clock, seeded random delays: no sockets, no real network, no audio recognition. Standard library only.
"""

import random
import statistics
import sys

from ragleap_phone import rtp
from ragleap_phone.endpoint import EndpointConfig, RtpCall
from ragleap_phone.reorder import ReorderBuffer

SRC = ("10.0.0.5", 4000)
N = 500
SEEDS = (1, 2, 3)
DEPTHS = (0, 1, 2, 3, 5, 10)
JITTERS = (0, 20, 40, 60, 100)
LOSSES = (0.0, 0.02)


class Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def run(depth, jitter_ms, loss, seed):
    rng = random.Random(seed * 1000 + jitter_ms)
    events = []
    for i in range(N):
        if rng.random() < loss:
            continue
        events.append((i * 0.02 + 0.05 + rng.random() * jitter_ms / 1000.0, i))
    events.sort()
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
    c = call.counts
    return 100.0 * c["accepted"] / len(events), c["rate_limited"], c["queue_full"]


def table():
    print("kept = percent of arrived packets that reached the audio path; mean of %d seeds, %d packets each" % (len(SEEDS), N))
    print("%-22s" % "case" + "".join("%9s" % ("d=%d" % d) for d in DEPTHS))
    worst = [0, 0]
    for loss in LOSSES:
        for j in JITTERS:
            row = []
            for d in DEPTHS:
                res = [run(d, j, loss, s) for s in SEEDS]
                row.append(statistics.mean(r[0] for r in res))
                worst[0] = max(worst[0], max(r[1] for r in res))
                worst[1] = max(worst[1], max(r[2] for r in res))
            print("%-22s" % ("jitter %3d ms loss %d%%" % (j, int(loss * 100))) + "".join("%9.1f" % v for v in row))
    print("largest rate_limited in a run: %d, largest queue_full in a run: %d" % tuple(worst))


def arrivals(seed, jitter_ms):
    rng = random.Random(seed * 1000 + jitter_ms)
    ev = []
    for i in range(N):
        rng.random()  # the loss draw of table(), kept so the arrivals are the same
        ev.append((i * 0.02 + 0.05 + rng.random() * jitter_ms / 1000.0, i))
    ev.sort()
    return ev


def accepted_sequences(events, depth):
    buf = ReorderBuffer(depth)
    rx = rtp.Receiver(0)
    acc = []

    def feed(d):
        got = rx.handle(d)
        if got:
            acc.append(got[0].sequence)

    next_poll = 0.0
    for arrive, i in events:
        while next_poll < arrive:
            for d in buf.release_due(next_poll):
                feed(d)
            next_poll += 0.02
        for d in buf.push(rtp.build(0, i, 160 * i, 7, b"\x80" * 160), arrive):
            feed(d)
    for d in buf.flush():
        feed(d)
    return acc


def where():
    for jitter in (40, 100):
        for seed in SEEDS:
            ev = arrivals(seed, jitter)
            acc = accepted_sequences(ev, 3)
            missing = sorted(set(range(N)) - set(acc))
            print("jitter %3d seed %d depth 3: first arrivals %s accepted %d missing %s" % (jitter, seed, [i for _, i in ev[:4]], len(acc), missing[:8]))
    print("tiny case, packet 2 arrives first, depth 3:")
    print("accepted", accepted_sequences([(0.0, 2), (0.01, 1), (0.02, 3)], 3))


if __name__ == "__main__":
    where() if len(sys.argv) > 1 and sys.argv[1] == "where" else table()
