"""Measure the time from a consent withdrawal to the stop of a fake video generator (issue 2093). Standard library only.

Run from the repository root:
    PYTHONPATH=packages/ragleap-video/src python3 benchmarks/video/withdrawal_stop.py [runs]

Prints a Markdown table. Each case states its rate, frame size and simulated delay. The withdrawal is sent at a seeded random
point after the first frame is delivered, except in the half-frame case, where it is sent when half the chunks of frame 1 are done.
Simulated timing on one machine: the fake generator sleeps, there is no real model and no network.
"""

import platform
import random
import statistics
import sys
import threading
import time

from ragleap_video.fake_generator import FakeFrameGenerator, GeneratorSettings
from ragleap_video.withdrawal import WithdrawalController

KIB = 1024
SEED = 2093

# name, settings, stop bound in seconds, honours the stop signal, withdraw at half of frame 1
CASES = [
    ("fast", GeneratorSettings(30, 64 * KIB, 0.010, 1), 0.5, True, False),
    ("slow, 1 chunk", GeneratorSettings(2, 64 * KIB, 0.400, 1), 1.0, True, False),
    ("slow, 8 chunks", GeneratorSettings(2, 64 * KIB, 0.400, 8), 1.0, True, False),
    ("half frame", GeneratorSettings(5, 64 * KIB, 0.200, 8), 0.5, True, True),
    ("large frame", GeneratorSettings(25, 1024 * KIB, 0.040, 4), 0.5, True, False),
    ("ignores stop", GeneratorSettings(2, 64 * KIB, 1.000, 4), 0.2, False, True),
]


def run_once(settings, bound, honours_stop, at_half, rng):
    delivered = []
    half = threading.Event()
    half_chunk = settings.chunks_per_frame // 2 - 1

    def on_chunk(number, chunk):
        if number == 1 and chunk == half_chunk:
            half.set()

    gen = FakeFrameGenerator(settings, honours_stop=honours_stop, on_chunk=on_chunk if at_half else None)
    ctl = WithdrawalController(gen, delivered.append, stop_bound=bound)
    ctl.start()
    if at_half:
        if not half.wait(10):
            raise RuntimeError("frame 1 never reached half way")
    else:
        deadline = time.monotonic() + 10
        while ctl.frames_delivered < 1:
            if time.monotonic() > deadline:
                raise RuntimeError("no frame delivered in 10 s")
            time.sleep(0.001)
        time.sleep(rng.uniform(0, max(settings.frame_interval, settings.production_seconds)))
    result = ctl.withdraw()
    if not ctl.join(10):
        raise RuntimeError("generator thread did not end within 10 s")
    if len(delivered) != result.frames_delivered:
        raise RuntimeError("a frame was delivered after the withdrawal")
    return result, ctl.frames_dropped_after_withdrawal + gen.frames_abandoned


def sleep_overshoot_ms(seconds=0.010, n=50):
    over = []
    for _ in range(n):
        t = time.monotonic()
        time.sleep(seconds)
        over.append(time.monotonic() - t - seconds)
    return statistics.median(over) * 1000, max(over) * 1000


def main(runs):
    rng = random.Random(SEED)
    med, worst = sleep_overshoot_ms()
    med25, worst25 = sleep_overshoot_ms(0.025, 20)
    print(f"Python {platform.python_version()}, {platform.system()} {platform.machine()}, {runs} runs per case, seed {SEED}")
    print(f"time.sleep(0.010) overshoot on this host: median {med:.1f} ms, max {worst:.1f} ms")
    print(f"time.sleep(0.025) overshoot on this host: median {med25:.1f} ms, max {worst25:.1f} ms\n")
    print("| Case | Rate | Frame size | Simulated delay per frame | Bound | Outcomes | Gate closed, max | Last frame emitted after signal, max | Stop, median | Stop, max | Frames cut or dropped |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for name, settings, bound, honours_stop, at_half in CASES:
        results, cut = [], 0
        for _ in range(runs):
            result, lost = run_once(settings, bound, honours_stop, at_half, rng)
            results.append(result)
            cut += lost
        stops = [r.stop_seconds * 1000 for r in results]
        emitted = max(r.emitted_after_withdrawal_seconds * 1000 for r in results)
        gate = max((r.gate_closed_at - r.withdrawn_at) * 1000 for r in results)
        clean = sum(r.is_clean for r in results)
        delay = f"{settings.production_seconds * 1000:.0f} ms in {settings.chunks_per_frame} chunk(s)"
        outcomes = f"{clean} clean, {runs - clean} forced"
        print(
            f"| {name} | {settings.rate_fps:g} fps | {settings.frame_size // KIB} KiB | {delay} | {bound * 1000:.0f} ms | {outcomes} "
            f"| {gate:.2f} ms | {emitted:.1f} ms | {statistics.median(stops):.1f} ms | {max(stops):.1f} ms | {cut} |"
        )


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 20)
