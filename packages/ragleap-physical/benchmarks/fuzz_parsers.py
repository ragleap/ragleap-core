"""Parser fuzzing harness for ragleap-physical. Simulation only; standard library only; it only reports.

It feeds seeded hostile inputs to the parsers of outside text (the CSV replay adapter, the message-feed adapter, Observation.from_raw and the proposal
constructors with their canonical JSON) and tells what each input did:
  accepted       returned an object; its invariants are then checked
  refused        raised a PhysicalError (the module's own typed error)
  typed_outside  raised an error class that the package defines but that is not a PhysicalError (for example CsvError): listed, not a defect
  untyped        any other exception (RecursionError included)                                  -> finding
  memory         MemoryError, or a peak allocation above 64 MiB measured above the input        -> finding
  hang           no answer within 5 s (the worker is killed)                                      -> finding
  crash          the worker process died without a Python traceback                               -> finding
  leak           the error text contains text of the input (a random canary)                     -> finding
  long_message   an error message of more than 300 characters                                     -> finding
  invariant      an accepted result that breaks a stated invariant                                -> finding
  untyped_after_accept  an accepted result whose digest, canonical form or dict raised            -> finding
A canary that appears only in the exception chain (cause or displayed context) is counted and listed; it does not change the exit code.

The cases run in a worker process per target and seed. The worker prints the case number before each case; the parent kills it when no answer comes
within the bound, restarts it after the culprit and names the case. A finding is reported only after a confirming re-run alone. Same seed, tier and
package version give the same cases and the same report hash (times and memory are outside the hash).

  python benchmarks/fuzz_parsers.py [--tier quick|default|deep] [--seeds 1 2 3] [--targets csv feed observation proposal mtconnect] [--json out.json]
Two classes of finding. "plain-data": reachable with plain values only (str, int, float, bool, None, list, dict, bytes): a finding that is not in KNOWN_FINDINGS changes the
exit code. "hostile-object": every case that reached it needed an object whose own method raises (the planted object raises an error whose text starts with "hostil"):
these are listed as informational, in HOSTILE_OBJECT_FINDINGS, and never change the exit code. Reason: the parsers handle data that a device sends; an object with a
raising method is code that runs in the same process, which this project does not claim to defend against. The table is where a future adapter that takes third-party
objects would start. A finding counts as hostile-object only if no plain-data case reached it.
Exit code: 0 no new plain-data finding, 1 a plain-data finding that is not in KNOWN_FINDINGS, 2 a control failed or the harness itself failed."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import queue
import random
import re
import subprocess
import sys
import threading
import time
import tracemalloc
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

SCHEMA = "ragleap.physical.fuzz/1"
TIERS = {"quick": 5, "default": 50, "deep": 500}  # cases per category and seed
CASE_BOUND_S = 5.0  # absolute: no answer within this time is a hang
PEAK_BOUND = 64 * 1024 * 1024  # absolute: peak allocation of the parser, above what the input already held
MESSAGE_BOUND = 300  # absolute: an error message longer than this is a finding
RLIMIT_MB = 1024  # address-space limit of the worker (Linux): a blow-up becomes a MemoryError and not an out-of-memory kill
STARTUP_S = 120.0
FINDING_KINDS = ("untyped", "memory", "hang", "crash", "leak", "long_message", "invariant", "untyped_after_accept")
OUTCOMES = ("accepted", "refused", "typed_outside") + FINDING_KINDS

# Known findings, listed so that the pull request is green; each gap gets an issue and is removed from the table in the pull request that fixes it.
# KNOWN_FINDINGS: plain-data findings (counted until fixed). HOSTILE_OBJECT_FINDINGS: informational, never counted.
# Fields: id is "F-" and 8 hex digits of SHA-1 of "target|fingerprint"; kind; file is the file whose behaviour has to change; seed and case are where the first
# run met it; minimal is the smallest input found (or what the reproducer uses); note says what happens today.
ALL_TARGETS = ("csv", "feed", "observation", "proposal", "mtconnect")


def _entry(target, kind, file, seed, case, minimal, note):
    return {"target": target, "kind": kind, "file": file, "seed": seed, "case": case, "minimal": minimal, "note": note}


KNOWN_FINDINGS = {
    "F-92658933": _entry("csv", "untyped", "adapters/csv_replay.py", 2, 195, "a str with a lone surrogate, for example '\\ud800'", "_lines: UnicodeEncodeError, not CsvError"),
    "F-75d4030a": _entry("csv", "leak", "adapters/csv_replay.py", 2, 195, "a str with a lone surrogate", "same cause as F-92658933: the exception args hold the whole input"),
    "F-96bbc9ca": _entry("feed", "untyped", "adapters/message_feed.py", 1, 153, "a str with a lone surrogate, for example '\\ud800'", "_lines: UnicodeEncodeError, not FeedError"),
    "F-48fd7eec": _entry("feed", "leak", "adapters/message_feed.py", 2, 171, "a str with a lone surrogate", "same cause as F-96bbc9ca: the exception args hold the whole input"),
}

HOSTILE_OBJECT_FINDINGS = {
    "F-0dcc7c42": _entry("csv", "untyped", "adapters/csv_replay.py", 1, 394, "CsvSpec.time_scale is an int whose __float__ raises", "_number: the error escapes"),
    "F-f7738960": _entry("feed", "untyped", "adapters/csv_replay.py", 3, 395, "Topic.maximum is a float whose __float__ raises", "_number (shared with the CSV adapter): the error escapes"),
    "F-eda42b17": _entry("feed", "untyped", "adapters/message_feed.py", 1, 376, "Topic.words is a mapping whose items() raises", "Topic.__post_init__: the error escapes"),
    "F-ad09227b": _entry("observation", "untyped", "observation.py", 1, 366, "a sensor value that is a float or int whose __float__ raises", "finite(): the error escapes"),
    "F-3609cae6": _entry("observation", "untyped", "observation.py", 1, 355, "sensors whose iteration raises", "_bounded: the error escapes"),
    "F-820ab9b0": _entry("observation", "untyped", "observation.py", 1, 350, "raw mapping whose get() raises, or items whose __getitem__ raises", "from_raw: the error escapes"),
    "F-20fdcbc6": _entry("proposal", "untyped", "observation.py", 1, 258, "Proposal.value or created_at is a float or int whose __float__ raises", "finite(), reached from Proposal: the error escapes"),
    "F-483eb1dc": _entry("proposal", "untyped", "proposal.py", 1, 334, "ExpectedOutcome.quantity is a str subclass whose __eq__ raises", "ExpectedOutcome.__post_init__: the error escapes (entity and unit are not affected)"),
}


# ---------------------------------------------------------------- classification (used by the worker and by the tests)
_ADDRESS_RE = re.compile(r"0x[0-9a-fA-F]{6,}")


def scrub_addresses(text):
    """Memory addresses (as printed in the default repr of an object) differ from run to run: they must not reach a fingerprint, a printed input or the report hash."""
    return _ADDRESS_RE.sub("0x<addr>", text)


def _norm(text):
    """The message with quoted names and numbers collapsed, so that one defect is one fingerprint."""
    text = scrub_addresses(text)
    text = text.replace("can't", "cannot")  # an apostrophe inside a message would break the quote pairing below
    text = re.sub(r"\\u[0-9a-fA-F]{4}|\\x[0-9a-fA-F]{2}", "<esc>", text)
    text = re.sub(r"Object of type [A-Za-z_.]+", "Object of type <t>", text)
    text = re.sub(r": (-?inf|nan)$", ": <v>", text)
    return re.sub(r"[0-9]+", "#", re.sub(r"'[^']{1,60}'", "'<q>'", text))[:60]


def _where(exc):
    """The file and function of the innermost frame inside the package (where the parser let the error escape), else of the innermost frame."""
    tb, last, ours = exc.__traceback__, None, None
    while tb is not None:
        last = tb
        if os.sep + "ragleap_physical" + os.sep in tb.tb_frame.f_code.co_filename:
            ours = tb
        tb = tb.tb_next
    pick = ours or last
    return "%s:%s" % (os.path.basename(pick.tb_frame.f_code.co_filename), pick.tb_frame.f_code.co_name) if pick is not None else "?"


def _text(exc):
    try:
        return str(exc)
    except Exception:  # noqa: BLE001 - a hostile exception may fail to print itself
        return "<unprintable %s>" % type(exc).__name__


def _args_text(exc):
    out = []
    for a in getattr(exc, "args", ()):
        try:
            out.append(str(a))
        except Exception:  # noqa: BLE001
            pass
    return " ".join(out)


def chain_leaks(exc, canary):
    """True if the canary is in the exception chain that a traceback would show (the cause, or the context unless it is suppressed)."""
    seen, cur = 0, exc
    while cur is not None and seen < 6:
        nxt = cur.__cause__ if cur.__cause__ is not None else (None if cur.__suppress_context__ else cur.__context__)
        if nxt is None:
            return False
        if canary in _text(nxt) or canary in _args_text(nxt):
            return True
        cur, seen = nxt, seen + 1
    return False


def classify_exception(exc, canary):
    """Returns (primary, findings, chain) for an exception raised by a parser: primary in refused, typed_outside, untyped, memory; findings is a list
    of (kind, fingerprint, detail); chain is True when the canary is only in the displayed exception chain."""
    from ragleap_physical.errors import PhysicalError
    name, where, msg = type(exc).__name__, _where(exc), _text(exc)
    findings = []
    if isinstance(exc, MemoryError):
        primary = "memory"
        findings.append(("memory", "memory:MemoryError@%s" % where, "MemoryError", name))
    elif isinstance(exc, PhysicalError):
        primary = "refused"
    elif type(exc).__module__.startswith("ragleap_physical"):
        primary = "typed_outside"
    else:
        primary = "untyped"
        findings.append(("untyped", "untyped:%s@%s" % (_norm(msg), where), "%s: %s" % (name, msg[:160]), name))
    leaked = canary in msg or canary in _args_text(exc)
    if leaked:
        findings.append(("leak", "leak:%s@%s" % (name, where), "the message repeats text of the input: %s" % msg[:120].replace(canary, "<CANARY>"), name))
    if len(msg) > MESSAGE_BOUND:
        findings.append(("long_message", "long_message:%s@%s" % (name, where), "%d characters" % len(msg), name))
    chain = (not leaked) and chain_leaks(exc, canary)
    return primary, findings, chain


def execute(case, canary):
    """Run one case. Returns a dict (json-ready) with the outcome, the findings, the peak and the time."""
    started = time.perf_counter()
    tracemalloc.start()
    exc, result = None, None
    try:
        result = case.run()
    except BaseException as e:  # noqa: BLE001 - everything a hostile input can cause is classified
        if isinstance(e, (KeyboardInterrupt, SystemExit)):
            raise
        exc = e
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    elapsed = time.perf_counter() - started
    findings, chain, extra, after = [], False, "", None
    if exc is not None:
        outcome, findings, chain = classify_exception(exc, canary)
        extra = "%s: %s" % (type(exc).__name__, _text(exc)[:100])
    else:
        outcome = "accepted"
        try:
            violations = case.check(result)
        except BaseException as e2:  # noqa: BLE001
            if isinstance(e2, (KeyboardInterrupt, SystemExit)):
                raise
            after = e2
            findings.append(("untyped_after_accept", "untyped_after_accept:%s@%s" % (_norm(_text(e2)), _where(e2)),
                             "%s after the input was accepted: %s" % (type(e2).__name__, _text(e2)[:140]), type(e2).__name__))
        else:
            for v in violations:
                findings.append(("invariant", "invariant:%s" % v, "an accepted result breaks the invariant %s" % v, ""))
    if peak > PEAK_BOUND and not any(f[0] == "memory" for f in findings):
        findings.append(("memory", "memory:peak:%s" % case.label.split(" ")[0], "peak allocation %.0f MiB above the input" % (peak / 1048576.0), ""))
    return {"outcome": outcome, "findings": [list(f) for f in findings], "chain": chain, "peak": peak, "elapsed": round(elapsed, 4), "size": case.size,
            "label": case.label[:80], "class": type(exc).__name__ if exc is not None else "", "extra": extra,
            "hostile": any(x is not None and _text(x).startswith("hostil") for x in (exc, after)),
            "site": _where(exc) if exc is not None else ""}


# ---------------------------------------------------------------- the planted target: the controls of the harness itself
class _Planted:
    name = "_planted"
    categories = ("ok", "refused", "typed_outside", "untyped", "leak", "long", "invariant", "after_accept", "memory", "hang", "crash")
    expect = {"ok": ("accepted", ()), "refused": ("refused", ()), "typed_outside": ("typed_outside", ()), "untyped": ("untyped", ("untyped",)),
              "leak": ("refused", ("leak",)), "long": ("refused", ("long_message",)), "invariant": ("accepted", ("invariant",)),
              "after_accept": ("accepted", ("untyped_after_accept",)), "memory": ("accepted", ("memory",)), "hang": ("hang", ("hang",)), "crash": ("crash", ("crash",))}

    def generate(self, cat, rng, canary):
        from fuzz_targets import Case
        from ragleap_physical.adapters.csv_replay import CsvError
        from ragleap_physical.errors import ValidationError

        def boom(exc):
            def run():
                raise exc
            return run
        if cat == "ok":
            return Case("ok", lambda: 1)
        if cat == "refused":
            return Case("refused", boom(ValidationError("nope")))
        if cat == "typed_outside":
            return Case("typed_outside", boom(CsvError("nope")))
        if cat == "untyped":
            return Case("untyped", boom(KeyError("k")))
        if cat == "leak":
            return Case("leak", boom(ValidationError("refused " + canary)))
        if cat == "long":
            return Case("long", boom(ValidationError("x" * (MESSAGE_BOUND + 1))))
        if cat == "invariant":
            return Case("invariant", lambda: 1, lambda result: ["planted_violation"])
        if cat == "after_accept":
            def check(result):
                raise TypeError("planted error after accept")
            return Case("after_accept", lambda: 1, check)
        if cat == "memory":
            def hog():
                block = bytes(200 * 1024 * 1024)  # zero pages that are not touched: the peak is seen at once and the case cannot run into the time bound
                return len(block)
            return Case("memory", hog)
        if cat == "hang":
            return Case("hang", lambda: time.sleep(3600))
        return Case("crash", lambda: os._exit(7))

    def controls(self):
        return []


def load_target(name):
    if name == "_planted":
        return _Planted()
    import fuzz_targets
    return fuzz_targets.REGISTRY[name]()


def case_ids(target, tier):
    n = 1 if target.name == "_planted" else TIERS[tier]
    return [(cat, i) for cat in target.categories for i in range(n)]


def build_case(target, seed, cat, i):
    rng = random.Random("%s|%d|%s|%d" % (target.name, seed, cat, i))
    canary = "%012x" % rng.getrandbits(48)
    return target.generate(cat, rng, canary), canary


def run_one(target, seed, cat, i):
    case, canary = build_case(target, seed, cat, i)  # built before the measured call
    rec = execute(case, canary)
    rec.update({"cat": cat, "i": i})
    return rec


# ---------------------------------------------------------------- the worker
def worker_main(argv):
    name, seed, tier, start, end, rlimit_mb = argv[0], int(argv[1]), argv[2], int(argv[3]), int(argv[4]), int(argv[5])
    limit = "not set"
    if rlimit_mb > 0:
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (rlimit_mb * 1048576, rlimit_mb * 1048576))
            limit = "%d MiB" % rlimit_mb
        except (ImportError, ValueError, OSError):
            pass
    target = load_target(name)
    ids = case_ids(target, tier)
    print("I " + json.dumps({"rlimit": limit}), flush=True)
    for idx in range(start, min(end, len(ids))):
        print("S %d" % idx, flush=True)
        cat, i = ids[idx]
        print("R " + json.dumps({"idx": idx, **run_one(target, seed, cat, i)}), flush=True)
    print("DONE", flush=True)
    return 0


# ---------------------------------------------------------------- the parent: workers, watchdog, restart after a culprit
class WorkerRun:
    def __init__(self, name, seed, tier, start, end, rlimit_mb, bound):
        cmd = [sys.executable, str(Path(__file__).resolve()), "--worker", name, str(seed), tier, str(start), str(end), str(rlimit_mb)]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8", errors="replace", env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
        self.q, self.err, self.bound = queue.Queue(), [], bound
        threading.Thread(target=self._read_out, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _read_out(self):
        for line in self.proc.stdout:
            self.q.put(line.rstrip("\n"))
        self.q.put(None)

    def _read_err(self):
        for line in self.proc.stderr:
            self.err.append(line)

    def collect(self):
        """Returns (results, end) where end is ('done',), ('hang', idx), ('crash', idx, code) or ('error', text)."""
        results, current, started, info = [], None, time.monotonic(), {}
        began = time.monotonic()
        while True:
            try:
                line = self.q.get(timeout=0.05)
            except queue.Empty:
                now = time.monotonic()
                if current is not None and now - started > self.bound:
                    self.proc.kill()
                    self.proc.wait()
                    return results, ("hang", current), info
                if current is None and now - began > STARTUP_S:
                    self.proc.kill()
                    self.proc.wait()
                    return results, ("error", "the worker did not start within %d s" % STARTUP_S), info
                continue
            if line is None:
                break
            if line.startswith("S "):
                current, started = int(line[2:]), time.monotonic()
            elif line.startswith("R "):
                results.append(json.loads(line[2:]))
                current = None
            elif line.startswith("I "):
                info = json.loads(line[2:])
            elif line == "DONE":
                self.proc.wait()
                return results, ("done",), info
        code = self.proc.wait()
        time.sleep(0.05)
        err = "".join(self.err)
        if "Traceback" in err:
            return results, ("error", err[-1500:]), info
        return results, ("crash", current, code), info


def drive(name, seed, tier, bound=CASE_BOUND_S, rlimit_mb=RLIMIT_MB, only=None):
    """Run every case of one target and seed in workers. Returns (records, notes). A hang or crash becomes a record of that kind for its case."""
    target = load_target(name)
    ids = case_ids(target, tier)
    pos, end = (0, len(ids)) if only is None else (only, only + 1)
    records, notes = [], {"rlimit": "not set", "workers": 0}
    while pos < end:
        w = WorkerRun(name, seed, tier, pos, end, rlimit_mb, bound)
        notes["workers"] += 1
        got, how, info = w.collect()
        notes["rlimit"] = info.get("rlimit", notes["rlimit"])
        records.extend(got)
        if how[0] == "done":
            break
        if how[0] == "error":
            raise RuntimeError("the worker failed: %s" % how[1])
        idx = how[1]
        if idx is None:
            raise RuntimeError("the worker died before its first case (exit code %s)" % (how[2] if len(how) > 2 else "?"))
        cat, i = ids[idx]
        kind = "hang" if how[0] == "hang" else "crash"
        detail = "no answer within %.1f s" % bound if kind == "hang" else "the worker died (exit code %s)" % how[2]
        records.append({"idx": idx, "cat": cat, "i": i, "outcome": kind, "findings": [[kind, "%s:%s:%s" % (kind, name, cat), detail, ""]], "chain": False, "peak": 0,
                        "elapsed": bound if kind == "hang" else 0.0, "size": 0, "label": "", "class": "", "extra": ""})
        pos = idx + 1
    return records, notes


# ---------------------------------------------------------------- reduction of a text input (bounded)
def ddmin(text, still, seconds=2.0):
    """Shrink a bytes or str input while `still(candidate)` stays true. Bounded in time. Returns the smallest input found."""
    deadline = time.monotonic() + seconds
    n = 2
    while len(text) >= 2 and time.monotonic() < deadline:
        chunk = max(1, len(text) // n)
        shrunk = False
        for k in range(0, len(text), chunk):
            if time.monotonic() > deadline:
                break
            cand = text[:k] + text[k + chunk:]
            if cand != text and still(cand):
                text, n, shrunk = cand, max(n - 1, 2), True
                break
        if not shrunk:
            if chunk == 1:
                break
            n = min(len(text), n * 2)
    return text


def fingerprint_of(rec):
    return {f[1] for f in rec["findings"]}


def reduce_input(target, seed, cat, i, fp):
    case, canary = build_case(target, seed, cat, i)
    if case.text is None or case.rebuild is None or len(case.text) > 200000:
        return None

    def still(candidate):
        try:
            return fp in fingerprint_of(execute(case.rebuild(candidate), canary))
        except Exception:  # noqa: BLE001
            return False
    small = ddmin(case.text, still)
    return small


def show(value, limit=240):
    text = scrub_addresses(repr(value))
    return text if len(text) <= limit else text[:limit] + "...(%d characters)" % len(text)


# ---------------------------------------------------------------- controls
def run_controls(bound=1.0, names=ALL_TARGETS):
    """The harness must not be blind: the planted behaviours are classified as planted, and known-good and known-bad inputs behave."""
    out = {}
    planted = _Planted()
    records, notes = drive("_planted", 0, "quick", bound=bound)
    by_cat = {r["cat"]: r for r in records}
    for cat, (primary, kinds) in planted.expect.items():
        r = by_cat.get(cat)
        got = (r["outcome"], tuple(f[0] for f in r["findings"])) if r else None
        out["planted_" + cat] = bool(r) and r["outcome"] == primary and all(k in got[1] for k in kinds) and (kinds != () or got[1] == ())
    for name in names:
        try:
            target = load_target(name)
            ok = True
            for label, case, expect in target.controls():
                rec = execute(case, "000000000000")
                ok = ok and rec["outcome"] in expect and rec["findings"] == []
            out["known_good_and_bad_" + name] = ok
        except Exception as exc:  # noqa: BLE001
            out["known_good_and_bad_" + name] = False
            out["error_" + name] = "%s: %s" % (type(exc).__name__, str(exc)[:100])
    return out


# ---------------------------------------------------------------- the run and the report
def finding_id(target, fp):
    return "F-" + hashlib.sha1(("%s|%s" % (target, fp)).encode()).hexdigest()[:8]


def run(tier="default", seeds=(1, 2, 3), targets=ALL_TARGETS, bound=CASE_BOUND_S, rlimit_mb=RLIMIT_MB, controls=True, confirm=True, reduce=True):
    started = time.monotonic()
    ctl = run_controls(min(bound, 1.0), targets) if controls else {}
    controls_ok = all(v for k, v in ctl.items() if not k.startswith("error_"))
    per_target, findings, chain_examples, unconfirmed, notes_all = {}, {}, [], [], {}
    if controls_ok:
        for name in targets:
            t = {"cases": 0, "outcomes": {k: 0 for k in OUTCOMES}, "by_category": {}, "typed_outside": {}, "typed_outside_sites": {}, "chain_leaks": 0}
            for seed in seeds:
                records, notes = drive(name, seed, tier, bound, rlimit_mb)
                notes_all["%s/%d" % (name, seed)] = notes
                for r in records:
                    t["cases"] += 1
                    t["outcomes"][r["outcome"]] += 1
                    t["by_category"].setdefault(r["cat"], {k: 0 for k in OUTCOMES})[r["outcome"]] += 1
                    if r["outcome"] == "typed_outside":
                        t["typed_outside"][r["class"]] = t["typed_outside"].get(r["class"], 0) + 1
                        key = "%s at %s" % (r["class"], r.get("site", ""))
                        t["typed_outside_sites"][key] = t["typed_outside_sites"].get(key, 0) + 1
                    for item in r["findings"]:
                        kind, fp, detail = item[0], item[1], item[2]
                        if kind != r["outcome"] and kind in OUTCOMES:
                            t["outcomes"][kind] += 1
                        f = findings.setdefault((name, fp), {"target": name, "kind": kind, "fp": fp, "cases": 0, "first": (seed, r["idx"], r["cat"], r["i"]), "label": r["label"],
                                                              "detail": detail, "elapsed": r["elapsed"], "peak": r["peak"], "size": r["size"], "classes": {}, "plain": 0})
                        f["cases"] += 1
                        if not r.get("hostile", False):
                            f["plain"] += 1
                        if len(item) > 3 and item[3]:
                            f["classes"][item[3]] = f["classes"].get(item[3], 0) + 1
                    if r["chain"]:
                        t["chain_leaks"] += 1
                        if len(chain_examples) < 10:
                            chain_examples.append({"target": name, "seed": seed, "case": r["idx"], "label": r["label"]})
            per_target[name] = t
    out_findings = []
    for (name, fp), f in sorted(findings.items()):
        seed, idx, cat, i = f["first"]
        target = load_target(name)
        confirmed = True
        if confirm:
            if f["kind"] in ("hang", "crash", "memory"):
                recs, _ = drive(name, seed, tier, bound, rlimit_mb, only=idx)
                confirmed = any(fp in fingerprint_of(r) or r["outcome"] == f["kind"] for r in recs)
            else:
                confirmed = fp in fingerprint_of(run_one(target, seed, cat, i))
        minimal = None
        if confirmed and reduce and f["kind"] in ("untyped", "leak", "long_message", "invariant", "untyped_after_accept"):
            small = reduce_input(target, seed, cat, i, fp)
            minimal = None if small is None else show(small)
        case_text = None
        if f["kind"] in ("hang", "crash", "memory"):
            case, _ = build_case(target, seed, cat, i)
            case_text = "%s (generator %s, seed %d, case %d; input of %d characters)" % (case.label, cat, seed, i, case.size)
        elif minimal is None:
            case, _ = build_case(target, seed, cat, i)
            case_text = case.shown if case.shown else "%s (generator %s, seed %d, case %d)" % (case.label, cat, seed, i)
        rec = {"id": finding_id(name, fp), "target": name, "kind": f["kind"], "fingerprint": fp, "category": cat, "seed": seed, "case": idx, "cases_with_it": f["cases"],
               "label": f["label"], "detail": f["detail"], "exception_classes": dict(sorted(f["classes"].items())),
               "minimal_input": minimal if minimal is not None else case_text, "confirmed": confirmed,
               "threat": "plain-data" if f["plain"] else "hostile-object", "plain_cases": f["plain"]}
        fid = rec["id"]
        rec["known"] = fid in (KNOWN_FINDINGS if f["plain"] else HOSTILE_OBJECT_FINDINGS)
        (out_findings if confirmed else unconfirmed).append(rec)
    new = [f for f in out_findings if f["threat"] == "plain-data" and not f["known"]]
    new_info = [f for f in out_findings if f["threat"] == "hostile-object" and not f["known"]]
    seen = {f["id"] for f in out_findings}
    not_seen = sorted((set(KNOWN_FINDINGS) | set(HOSTILE_OBJECT_FINDINGS)) - seen) if controls_ok else []
    body = {"schema": SCHEMA, "tier": tier, "seeds": list(seeds), "cases_per_category": TIERS[tier], "python": platform.python_version(), "package_version": _version(),
            "bounds": {"case_s": bound, "peak_mib": PEAK_BOUND // 1048576, "message_chars": MESSAGE_BOUND}, "controls": ctl, "controls_ok": controls_ok,
            "targets": per_target, "findings": out_findings, "new_findings": [f["id"] for f in new], "unconfirmed": [f["id"] for f in unconfirmed],
            "informational_not_in_table": [f["id"] for f in new_info], "table_entries_not_seen_in_this_run": not_seen,
            "threat_note": "hostile-object findings are informational and never change the exit code: the parsers handle data from a device; an object with a raising method is code in the same process",
            "chain_leaks_listed": chain_examples}
    body["report_sha256"] = hashlib.sha256(scrub_addresses(json.dumps(body, sort_keys=True, separators=(",", ":"))).encode()).hexdigest()
    body["environment"] = {"platform": platform.system(), "seconds": round(time.monotonic() - started, 1), "workers": notes_all, "unconfirmed_details": unconfirmed,
                           "peak_and_time_of_findings": {f["id"]: None for f in out_findings}}
    return body


def _version():
    try:
        from ragleap_physical import __version__
        return __version__
    except Exception:  # noqa: BLE001
        return "unknown"


def table(rep):
    lines = ["tier %s | seeds %s | %d cases per category and seed | python %s | package %s | %s s" % (rep["tier"], rep["seeds"], rep["cases_per_category"], rep["python"],
                                                                                                   rep["package_version"], rep["environment"]["seconds"])]
    lines.append("controls: %s" % ("ok" if rep["controls_ok"] else "FAILED " + json.dumps({k: v for k, v in rep["controls"].items() if not v or k.startswith("error_")})))
    lines.append("%-12s %7s %9s %8s %13s %8s | findings (cases that hit one) | chain-only leaks" % ("target", "cases", "accepted", "refused", "typed_outside", "findings"))
    for name, t in rep["targets"].items():
        o = t["outcomes"]
        fcount = sum(o[k] for k in FINDING_KINDS)
        lines.append("%-12s %7d %9d %8d %13d %8s | %s | %d" % (name, t["cases"], o["accepted"], o["refused"], o["typed_outside"], fcount,
                                                               ", ".join("%s=%d" % (k, o[k]) for k in FINDING_KINDS if o[k]) or "none", t["chain_leaks"]))
        if t["typed_outside"]:
            lines.append("   typed-but-outside-PhysicalError: %s" % ", ".join("%s=%d" % kv for kv in sorted(t["typed_outside"].items())))
            lines.append("      where: %s" % ", ".join("%s=%d" % kv for kv in sorted(t.get("typed_outside_sites", {}).items())))
    plain = [f for f in rep["findings"] if f["threat"] == "plain-data"]
    hostile = [f for f in rep["findings"] if f["threat"] == "hostile-object"]
    lines.append("plain-data findings: %d (%d not in KNOWN_FINDINGS: these change the exit code) | hostile-object findings: %d (informational, %d not in the table)" % (
        len(plain), len(rep["new_findings"]), len(hostile), len(rep["informational_not_in_table"])))
    if hostile:
        lines.append("note: " + rep["threat_note"])
    for f in plain + hostile:
        tag = (" [known]" if f["known"] else "") + (" [informational]" if f["threat"] == "hostile-object" else "")
        lines.append("FINDING %s %s %s%s | cases %d | seed %d case %d (%s) | %s" % (f["id"], f["target"], f["kind"], tag, f["cases_with_it"],
                                                                                 f["seed"], f["case"], f["category"], f["detail"]))
        lines.append("   fingerprint: %s%s" % (f["fingerprint"], ("  classes: " + ", ".join("%s=%d" % kv for kv in f["exception_classes"].items())) if f["exception_classes"] else ""))
        lines.append("   minimal input: %s" % f["minimal_input"])
    if rep["unconfirmed"]:
        lines.append("UNCONFIRMED (not reproduced when re-run alone): %s" % ", ".join(rep["unconfirmed"]))
    lines.append("report_sha256 %s" % rep["report_sha256"])
    return "\n".join(lines)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "--worker":
        return worker_main(argv[1:])
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tier", choices=sorted(TIERS), default="default")
    ap.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3])
    ap.add_argument("--targets", nargs="+", choices=list(ALL_TARGETS), default=list(ALL_TARGETS))
    ap.add_argument("--bound", type=float, default=CASE_BOUND_S, help="seconds per case before it counts as a hang")
    ap.add_argument("--rlimit-mb", type=int, default=RLIMIT_MB, help="address-space limit of the worker in MiB (Linux and macOS); 0 for none")
    ap.add_argument("--json")
    a = ap.parse_args(argv)
    try:
        rep = run(a.tier, tuple(a.seeds), tuple(a.targets), a.bound, a.rlimit_mb)
    except RuntimeError as exc:
        print("HARNESS ERROR: %s" % exc)
        return 2
    print(table(rep))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(rep, fh, indent=1, sort_keys=True)
    if not rep["controls_ok"]:
        return 2
    return 1 if rep["new_findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
