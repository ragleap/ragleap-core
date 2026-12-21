"""Resume a work package where it stopped (#2082 part 1, part of #2079).

Plain code, standard library only: no database, network or model call. The caller passes the store, the clock and the
function that does a step. A saved step is never run again. A step that was running when the process died is run again,
because nothing can know whether its answer arrived. Every attempt is counted BEFORE the step runs, so a step that
keeps killing the process still stops. Functions return a dict with "ok".
"""
import copy
import hashlib
import json
import threading

STATES = ("planned", "running", "closed", "stopped", "failed")
MAX_STEPS = 100
MAX_RESULT = 20_000


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def step_key(case, package, step, inputs, earlier):
    """The idempotency key: it changes if the step, its inputs or any earlier result changes."""
    return hashlib.sha256(_canonical([case, package, step, inputs, earlier]).encode("utf-8")).hexdigest()


class MemoryStore:
    """The store interface, in memory. Every call names the tenant and the case. A database store must keep the same two
    rules: put() succeeds only at the expected version, and save_result() keeps the FIRST result for a key."""

    def __init__(self):
        self._lock = threading.Lock()
        self._packages, self._results = {}, {}

    def get(self, tenant, case, package):
        with self._lock:
            record, version = self._packages.get((tenant, case, package), (None, 0))
            return copy.deepcopy(record), version

    def put(self, tenant, case, package, record, expected_version):
        with self._lock:
            if self._packages.get((tenant, case, package), (None, 0))[1] != expected_version:
                return False
            self._packages[(tenant, case, package)] = (copy.deepcopy(record), expected_version + 1)
            return True

    def load_result(self, tenant, case, key):
        with self._lock:
            return self._results.get((tenant, case, key))

    def save_result(self, tenant, case, key, text):
        with self._lock:
            return self._results.setdefault((tenant, case, key), text)

    def packages(self, tenant, case):
        with self._lock:
            return {k[2]: copy.deepcopy(v[0]) for k, v in self._packages.items() if k[:2] == (tenant, case)}


def resumable(store, tenant, case, now):
    """The packages a restart or an operator may pick up: not finished, and nobody holds a live lease."""
    return sorted(name for name, r in store.packages(tenant, case).items()
                  if r["state"] in ("planned", "running") and (r["owner"] is None or r["lease_until"] <= now))


def _fail(code, **more):
    return {"ok": False, "error": code, **more}


def _valid(tenant, case, package, steps, owner, lease_seconds, max_attempts):
    names = (tenant, case, package, owner)
    if not all(isinstance(n, str) and 0 < len(n) <= 100 for n in names):
        return False
    if type(lease_seconds) is not int or type(max_attempts) is not int or lease_seconds < 1 or not 1 <= max_attempts <= 10:
        return False
    if not (isinstance(steps, list) and 0 < len(steps) <= MAX_STEPS
            and all(isinstance(s, dict) and set(s) == {"name", "inputs"} and isinstance(s["name"], str) and s["name"] for s in steps)):
        return False
    try:
        _canonical(steps)
    except (TypeError, ValueError, RecursionError):
        return False
    return len({s["name"] for s in steps}) == len(steps)


class _Stop(Exception):
    def __init__(self, result):
        self.result = result


def run_package(store, tenant, case, package, steps, execute, *, owner, clock, lease_seconds=60, max_attempts=3,
                on_event=None):
    """Run or resume one package. execute(step, earlier_results, attempt, heartbeat) returns a JSON value; an Exception
    counts as a failed attempt. heartbeat() extends the lease and returns False if it was lost. on_event(name, data)
    gets names, keys and counts, never results."""
    if not _valid(tenant, case, package, steps, owner, lease_seconds, max_attempts):
        return _fail("bad_request")
    where = (tenant, case, package)
    token = None

    def emit(name, **data):
        if on_event is not None:
            on_event(name, {"case": case, "package": package, **data})

    def update(change):
        """Change the record while we still hold it, and extend the lease."""
        record, version = store.get(*where)
        if record is None or record["token"] != token:
            raise _Stop(_fail("lease_lost"))
        record["lease_until"] = clock() + lease_seconds
        change(record)
        if not store.put(*where, record, version):
            raise _Stop(_fail("lease_lost"))
        return record

    def heartbeat():
        try:
            update(lambda r: None)
        except _Stop:
            return False
        return True

    def end(state, reason=None):
        update(lambda r: r.update(state=state, reason=reason, owner=None, lease_until=0))
        emit("package." + state, reason=reason)

    try:
        record, version = store.get(*where)
        if record is None:
            record = {"state": "planned", "owner": None, "lease_until": 0, "token": 0, "attempts": {}, "reason": None}
        if record["state"] in ("stopped", "failed"):
            return _fail(record["state"], reason=record["reason"])
        if record["state"] != "closed":
            if record["owner"] not in (None, owner) and record["lease_until"] > clock():
                return _fail("leased")
            token = record["token"] + 1
            record.update(state="running", owner=owner, lease_until=clock() + lease_seconds, token=token)
            if not store.put(*where, record, version):
                return _fail("leased")
        results, reused = [], 0
        for step in steps:
            key = step_key(case, package, step["name"], step["inputs"], results)
            saved = store.load_result(tenant, case, key)
            if saved is not None:
                results.append(json.loads(saved))
                reused += 1
                emit("step.reused", step=step["name"], key=key)
                continue
            if token is None:                       # closed, but the steps asked for are not the ones that ran
                return _fail("closed_with_other_steps")
            error = None
            while True:
                attempt = update(lambda r: None)["attempts"].get(key, 0) + 1
                if attempt > max_attempts:
                    end("stopped", "cannot decide: step %s failed %d times%s" % (step["name"], max_attempts,
                                                                                ", last " + error if error else ""))
                    return _fail("stopped", reason="attempts_used", step=step["name"])
                update(lambda r: r["attempts"].update({key: attempt}))
                emit("step.started", step=step["name"], key=key, attempt=attempt)
                try:
                    value = execute(copy.deepcopy(step), copy.deepcopy(results), attempt, heartbeat)
                except Exception as exc:                # the message is not kept: it may hold case text
                    error = type(exc).__name__[:60]
                    emit("step.failed", step=step["name"], key=key, error=error)
                    continue
                try:
                    text = _canonical(value)
                except (TypeError, ValueError, RecursionError):
                    text = None
                if text is None or len(text) > MAX_RESULT:
                    end("failed", "step %s returned an unusable result" % step["name"])
                    return _fail("failed", reason="bad_result", step=step["name"])
                results.append(json.loads(store.save_result(tenant, case, key, text)))   # the first saved result wins
                emit("step.saved", step=step["name"], key=key)
                break
        if token is not None:
            end("closed")
        return {"ok": True, "results": results, "reused": reused}
    except _Stop as stop:
        return stop.result
    except Exception:
        return _fail("store")
