"""Real-socket check of the opt-in reorder buffer: a UDP socket plays the remote and sends 500 hand-built packets with seeded random
delays to a real RtpMediaEndpoint on 127.0.0.1, which runs its own 20 ms step. Compares with the simulation (reorder_sim.py) for the
same seed. Loopback only; no network, no carrier, no audio recognition. Takes about 11 s per cell.

Usage, from the repository root:
    PYTHONPATH=packages/ragleap-phone/src python3 benchmarks/phone/reorder_loopback.py          # reduced table
    PYTHONPATH=packages/ragleap-phone/src python3 benchmarks/phone/reorder_loopback.py full     # more cells, several minutes
"""

import asyncio
import os
import random
import socket
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import reorder_sim  # noqa: E402
from ragleap_phone import rtp  # noqa: E402
from ragleap_phone.udp import EndpointConfig, RtpMediaEndpoint  # noqa: E402


def schedule(jitter_ms, loss, seed):
    rng = random.Random(seed * 1000 + jitter_ms)
    events = []
    for i in range(reorder_sim.N):
        if rng.random() < loss:
            continue
        events.append((i * 0.02 + 0.05 + rng.random() * jitter_ms / 1000.0, i))
    events.sort()
    return events


async def one(depth, jitter_ms, loss, seed):
    peer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    peer.bind(("127.0.0.1", 0))
    peer.setblocking(False)
    cfg = EndpointConfig(law="ulaw", remote_ip="127.0.0.1", remote_port=peer.getsockname()[1], reorder_depth=depth)
    ep = RtpMediaEndpoint(cfg)

    async def on_call(call):
        async for _ in call.audio_in():
            pass

    task = asyncio.create_task(ep.run(on_call))
    for _ in range(300):
        if ep.local_address:
            break
        await asyncio.sleep(0.01)
    assert ep.local_address, "endpoint did not start"
    events = schedule(jitter_ms, loss, seed)
    loop = asyncio.get_running_loop()
    dest = ep.local_address
    for arrive, i in events:
        loop.call_later(arrive, peer.sendto, rtp.build(0, i & 0xFFFF, 160 * i, 7, b"\x80" * 160), dest)
    await asyncio.sleep(events[-1][0] + 0.6)
    counts = dict(ep.call.counts)
    errors = ep.socket_errors
    await ep.close()
    await asyncio.wait_for(task, 3)
    peer.close()
    return 100.0 * counts["accepted"] / len(events), counts["rate_limited"], errors


def main():
    full = len(sys.argv) > 1 and sys.argv[1] == "full"
    jitters = (0, 20, 40, 60, 100) if full else (40, 100)
    depths = (0, 3, 10) if full else (0, 3)
    seeds = (1, 2, 3) if full else (1,)
    print("real = endpoint over loopback sockets; sim = reorder_sim.py, same seed; kept = percent of sent packets accepted; 500 packets per cell")
    print("%-14s %-6s %-5s %8s %8s %8s %7s %7s" % ("jitter", "depth", "seed", "real", "sim", "diff", "ratelim", "sockerr"))
    for j in jitters:
        for d in depths:
            for s in seeds:
                real, rl, err = asyncio.run(one(d, j, 0.0, s))
                sim = reorder_sim.run(d, j, 0.0, s)[0]
                print("%-14s %-6d %-5d %8.1f %8.1f %8.1f %7d %7d" % ("%d ms" % j, d, s, real, sim, real - sim, rl, err))
                sys.stdout.flush()


if __name__ == "__main__":
    main()
