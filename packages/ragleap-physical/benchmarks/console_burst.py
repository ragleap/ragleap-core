"""Measure how long a burst of connections to the operator console takes to be accepted (a benchmark, simulation only, loopback only).

A burst of connections that all arrive while every connection slot is taken is refused, one by one, by the console's accept loop. The listen queue
of the console holds only a few connections: when the accept loop is slower than the burst, the operating system drops connection attempts and the
client retries after about 1, 3, 7, 15 and 31 seconds, so a burst can take tens of seconds to be established. This script repeats the burst for
three configurations and reports the spread, so that one run is not mistaken for the typical case:

  inline     the busy refusal is answered and closed in the accept loop itself (listen queue 5)
  queue5     a busy refusal is answered, then handed to a helper thread that discards what the client sent (listen queue 5)
  queue128   the same, with a listen queue of 128
  queue512   the same, with a listen queue of 512 (optional: not in the default run; the operating system may cap the queue lower)

The configurations are set up here, by replacing two class attributes of the console server for the duration of one run and restoring them
afterwards, so the script gives the same answer whatever the console's own default is. The "inline" configuration is a stand-in written here for the
behaviour before busy refusals had helper threads; it is not the old code. The script uses the console's private names (the server class and the
busy answer): if they change, the tests in test_console_burst.py fail.

Each run uses a fresh console. The burst comes from a separate process, because a burst from the same process mostly measures contention for the
interpreter lock. It prints a table; it does not pass or fail on timing. Usage:
  python benchmarks/console_burst.py [--repeats 10] [--flood 200] [--timeout 40] [--configs inline queue5 queue128] [--json out.json]
"""
import argparse
import json
import math
import os
import platform
import socket
import socketserver
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

from ragleap_physical import Bridge, Capability, Envelope, console
from ragleap_physical.adapters import FakeJointAdapter

CONFIGS = {
    "inline": {"queue": 5, "helpers": False},
    "queue5": {"queue": 5, "helpers": True},
    "queue128": {"queue": 128, "helpers": True},
    "queue512": {"queue": 512, "helpers": True},  # optional: not in the default run
}
_ENVELOPE = {"envelope_version": 0, "allowed_commands": ["set_position_target"],
             "targets": {"joint_1": {"pos_min": -1.0, "pos_max": 1.0, "vel_max": 2.0, "force_max": 5.0}},
             "rate": {"max_commands_per_s": 5}, "episode": {"max_sim_time_s": 60, "max_steps": 100000}, "on_violation": "reject"}
_MISSING = object()
# Run in a separate process: open many connections without a pause, say how long it took, keep them open a moment.
# It uses time.perf_counter(): on Windows time.monotonic() ticks only about every 15 ms, so a burst of a few connections read as 0.0 seconds.
_FLOOD = (
    "import json, socket, sys, time\n"
    "port, n, limit = int(sys.argv[1]), int(sys.argv[2]), float(sys.argv[3])\n"
    "start = time.perf_counter()\n"
    "socks = []\n"
    "for _ in range(n):\n"
    "    if time.perf_counter() - start > limit:\n"
    "        break\n"
    "    try:\n"
    "        c = socket.create_connection(('127.0.0.1', port), timeout=limit)\n"
    "    except OSError:\n"
    "        break\n"
    "    socks.append(c)\n"
    "    try:\n"
    "        c.sendall(b'POST /v1/apply HTTP/1.1\\r\\n')\n"
    "    except OSError:\n"
    "        pass\n"
    "print(json.dumps({'opened': len(socks), 'seconds': round(time.perf_counter() - start, 6)}), flush=True)\n"
    "time.sleep(1.0)\n"
)


def summary(values):
    """min, median and max of a list of finite numbers."""
    if isinstance(values, (str, bytes)) or not isinstance(values, (list, tuple)) or not values:
        raise ValueError("values must be a non-empty list")
    for v in values:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError("every value must be a finite number")
    ordered = sorted(values)
    mid = len(ordered) // 2
    median = ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0
    return {"min": ordered[0], "median": median, "max": ordered[-1], "n": len(ordered)}


def per_refusal_ms(seconds0, seconds1, refused0, refused1):
    """Average time the accept loop spent on one refusal, in milliseconds, between two readings of its counters."""
    return 1000.0 * (seconds1 - seconds0) / max(1, refused1 - refused0)


def config(name):
    if name not in CONFIGS:
        raise ValueError("unknown configuration: choose from " + ", ".join(sorted(CONFIGS)))
    return dict(CONFIGS[name])


def _inline_process_request(self, request, client_address):
    """A stand-in for the behaviour before busy refusals had helper threads: answer, close, in the accept loop."""
    if not self._slots.acquire(blocking=False):
        self.count(refused_busy=1)
        try:
            request.settimeout(0.5)
            request.sendall(console._BUSY)
        except OSError:
            pass
        self.shutdown_request(request)
        return
    try:
        socketserver.ThreadingMixIn.process_request(self, request, client_address)
    except BaseException:
        self._slots.release()
        raise


def _timed(original):
    def process_request(self, request, client_address):
        t = time.perf_counter()
        try:
            return original(self, request, client_address)
        finally:
            self._burst_seconds = getattr(self, "_burst_seconds", 0.0) + (time.perf_counter() - t)
    return process_request


@contextmanager
def apply_config(name):
    """Set the listen queue and the busy path of the console server for the duration of the block, then restore both."""
    cfg = config(name)
    cls = console._ConsoleServer
    saved = {"queue": cls.__dict__.get("request_queue_size", _MISSING), "process_request": cls.__dict__["process_request"]}
    try:
        cls.request_queue_size = cfg["queue"]
        if not cfg["helpers"]:
            cls.process_request = _inline_process_request
        cls.process_request = _timed(cls.process_request)
        yield cfg
    finally:
        cls.process_request = saved["process_request"]
        if saved["queue"] is _MISSING:
            del cls.request_queue_size
        else:
            cls.request_queue_size = saved["queue"]


def _bridge():
    return Bridge(FakeJointAdapter(), Envelope(dict(_ENVELOPE)), org_id="org_demo", max_capability=Capability.CONTROL)


def _wait_busy(port, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            c = socket.create_connection(("127.0.0.1", port), timeout=2)
            try:
                c.settimeout(1.0)
                if c.recv(32).startswith(b"HTTP/1.0 503"):
                    return True
            finally:
                c.close()
        except OSError:
            pass
        time.sleep(0.02)
    return False


def run_once(name, flood=200, timeout=40.0):
    """One burst on a fresh console. Returns how many connections opened, how long that took and what the console counted."""
    if isinstance(flood, bool) or not isinstance(flood, int) or not 1 <= flood <= 2000:
        raise ValueError("flood must be a whole number from 1 to 2000")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1.0 <= timeout <= 120.0:
        raise ValueError("timeout must be a number from 1 to 120")
    config(name)
    old = (console.MAX_CONNECTIONS, console.READ_TIMEOUT_S)
    console.MAX_CONNECTIONS, console.READ_TIMEOUT_S = 2, 60.0
    held, server, thread = [], None, None
    try:
        with apply_config(name):
            server = console.make_console(_bridge(), {os.urandom(12).hex(): "person:alice"})
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            thread.start()
            port = server.server_address[1]
            for _ in range(2):  # two unfinished requests hold both slots, so everything that follows is refused as busy
                c = socket.create_connection(("127.0.0.1", port), timeout=10)
                c.sendall(b"POST /v1/apply HTTP/1.1\r\n")
                held.append(c)
            if not _wait_busy(port):
                raise RuntimeError("the connection slots did not fill")
            time.sleep(0.8)  # the probe may have been lingered: let that end before the counters are read
            refused0, seconds0 = server.refused_busy, getattr(server, "_burst_seconds", 0.0)
            done = subprocess.run([sys.executable, "-c", _FLOOD, str(port), str(flood), str(timeout)], capture_output=True, text=True,
                                  timeout=timeout + 60)
            info = json.loads(done.stdout.strip().splitlines()[-1])
            end = time.monotonic() + 5.0
            while time.monotonic() < end and server.refused_busy < refused0 + info["opened"]:
                time.sleep(0.02)
            time.sleep(0.6)  # the helpers finish their lingering
            refused1, seconds1 = server.refused_busy, getattr(server, "_burst_seconds", 0.0)
            return {"opened": info["opened"], "seconds": info["seconds"], "refused_busy": refused1 - refused0,
                    "refusal_ms": per_refusal_ms(seconds0, seconds1, refused0, refused1),
                    "lingered_calls": getattr(server, "lingered_calls", 0), "refused_unlingered": getattr(server, "refused_unlingered", 0)}
    finally:
        for c in held:
            try:
                c.close()
            except OSError:
                pass
        if server is not None:
            server.shutdown()
            server.server_close()
        if thread is not None:
            thread.join(5.0)
        console.MAX_CONNECTIONS, console.READ_TIMEOUT_S = old


def measure(names, repeats=10, flood=200, timeout=40.0):
    if isinstance(repeats, bool) or not isinstance(repeats, int) or not 1 <= repeats <= 100:
        raise ValueError("repeats must be a whole number from 1 to 100")
    out = {}
    for name in names:
        runs = []
        for _ in range(repeats):
            runs.append(run_once(name, flood, timeout))
        out[name] = {"runs": runs, "queue": config(name)["queue"], "helpers": config(name)["helpers"],
                     "seconds": summary([r["seconds"] for r in runs]), "refusal_ms": summary([r["refusal_ms"] for r in runs]),
                     "all_opened": sum(1 for r in runs if r["opened"] == flood)}
    return out


def table(results, flood):
    lines = ["%-9s %5s %7s %12s | opening time of %d connections (s): %8s %8s %8s | accept loop per refusal (ms, median)" % (
        "config", "queue", "helpers", "all opened", flood, "min", "median", "max")]
    for name, r in results.items():
        n = len(r["runs"])
        lines.append("%-9s %5d %7s %12s | %48s %8.3f %8.3f %8.3f | %.3f" % (
            name, r["queue"], "yes" if r["helpers"] else "no", "%d of %d" % (r["all_opened"], n), "", r["seconds"]["min"],
            r["seconds"]["median"], r["seconds"]["max"], r["refusal_ms"]["median"]))
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repeats", type=int, default=10)
    ap.add_argument("--flood", type=int, default=200)
    ap.add_argument("--timeout", type=float, default=40.0)
    ap.add_argument("--configs", nargs="+", choices=sorted(CONFIGS), default=["inline", "queue5", "queue128"])
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    print("python %s | %s | %d repeats of a burst of %d connections from another process" % (platform.python_version(), platform.system(), a.repeats, a.flood))
    results = measure(a.configs, a.repeats, a.flood, a.timeout)
    print(table(results, a.flood))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump({"flood": a.flood, "repeats": a.repeats, "results": results}, fh, indent=1, sort_keys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
