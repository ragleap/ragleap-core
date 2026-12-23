"""Token measures and reuse of repeated work (#2083 part 1, part of #2079): levers 4 and 5.

Plain code, standard library only: no database, network or model of its own. Model calls are passed in as functions.
ReuseStore is in memory, scoped to one tenant AND one case, and matches EXACTLY: no lower-casing or space folding,
because "CO" and "Co" are different questions. measures() is a pure function of #2081 events.
"""
import hashlib
import json
import threading
from collections import OrderedDict

from core.court import observe
from core.court.tokens import require_citations

MAX_TEXT = 20_000


def key_of(*parts):
    """An exact key. Parts must be JSON values."""
    text = json.dumps(parts, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _whole(value):
    return type(value) is int and value >= 0


class _ActiveCalls:
    """One case's in-flight generation; kept only while requests are active."""

    def __init__(self):
        self.users = 0
        self.erased = False
        self.running = {}


class ReuseStore:
    """Do the same call once. Identical calls running at the same time wait for the first. Only answers that pass
    `accept` are kept. A call that calls itself with the same key would wait for ever."""

    def __init__(self, max_entries=256):
        self._max = max(1, int(max_entries))
        self._lock = threading.Lock()
        self._items, self._active, self._stats = {}, {}, {}

    def stats(self, tenant, case):
        with self._lock:
            return dict(self._stats.get((tenant, case), {"calls": 0, "reused": 0, "tokens_spent": 0, "tokens_saved": 0}))

    def _count(self, scope, **add):
        """Caller holds the lock."""
        row = self._stats.setdefault(scope, {"calls": 0, "reused": 0, "tokens_spent": 0, "tokens_saved": 0})
        for name, value in add.items():
            row[name] += value

    def get_or_call(self, tenant, case, key, call, accept=None):
        """call() returns {"text", "tokens_in", "tokens_out"}. Returns {"ok", "text", "reused", "tokens"} on success.
        If the case is erased before a request commits its result, it returns {"ok": False, "error": "case_erased"}."""
        if not all(isinstance(v, str) and v for v in (tenant, case, key)):
            return {"ok": False, "error": "bad_request"}
        scope = (tenant, case)
        with self._lock:
            active = self._active.get(scope)
            if active is None:
                active = self._active[scope] = _ActiveCalls()
            active.users += 1
        try:
            return self._get_or_call(scope, active, key, call, accept)
        finally:
            with self._lock:
                active.users -= 1
                if not active.users and self._active.get(scope) is active:
                    del self._active[scope]

    def _get_or_call(self, scope, active, key, call, accept):
        """Work only within the request's original generation, even after waiting."""
        while True:
            with self._lock:
                if active.erased:
                    return {"ok": False, "error": "case_erased"}
                items = self._items.get(scope, {})
                if key in items:
                    items.move_to_end(key)
                    text, cost = items[key]
                    self._count(scope, reused=1, tokens_saved=cost)
                    return {"ok": True, "text": text, "reused": True, "tokens": 0}
                waiting = active.running.get(key)
                if waiting is None:
                    done = active.running[key] = threading.Event()
                    break
            waiting.wait()          # then look again: if the first call failed, one waiter makes its own
        try:
            return self._call(scope, active, key, call, accept)
        finally:
            with self._lock:
                del active.running[key]
                done.set()

    def _call(self, scope, active, key, call, accept):
        try:
            response = call()
            text, t_in, t_out = response["text"], response["tokens_in"], response["tokens_out"]
            if not (isinstance(text, str) and _whole(t_in) and _whole(t_out)):
                raise ValueError
        except Exception:           # the message is not kept: it may hold case text
            with self._lock:
                if active.erased:
                    return {"ok": False, "error": "case_erased"}
                self._count(scope, calls=1)
            return {"ok": False, "error": "call_failed"}
        with self._lock:
            if active.erased:
                return {"ok": False, "error": "case_erased"}
        cost = t_in + t_out
        try:
            accepted = accept is None or accept(text)[0] is True
        except Exception:
            accepted = False
        with self._lock:
            if active.erased:
                return {"ok": False, "error": "case_erased"}
            self._count(scope, calls=1, tokens_spent=cost)
            if accepted and len(text) <= MAX_TEXT:
                items = self._items.setdefault(scope, OrderedDict())
                items[key] = (text, cost)
                while len(items) > self._max:
                    items.popitem(last=False)
        if not accepted:
            return {"ok": False, "error": "not_accepted", "tokens": cost}
        return {"ok": True, "text": text, "reused": False, "tokens": cost}

    def forget(self, tenant, case):
        """Drop answers and counts and invalidate in-flight requests for this case."""
        scope = (tenant, case)
        with self._lock:
            self._items.pop(scope, None)
            self._stats.pop(scope, None)
            active = self._active.pop(scope, None)
            if active is not None:
                active.erased = True
                for done in active.running.values():
                    done.set()  # old waiters stop; new requests use a new generation

    def summarize(self, tenant, case, source, evidence_id, model, prompt_version, summarizer):
        """One summary per source text. summarizer(source) returns the call() shape. It must cite evidence_id."""
        if not all(isinstance(v, str) and v for v in (source, evidence_id, model, prompt_version)):
            return {"ok": False, "error": "bad_request"}
        key = key_of("summary", model, prompt_version, evidence_id, hashlib.sha256(source.encode("utf-8", "surrogatepass")).hexdigest())
        return self.get_or_call(tenant, case, key, lambda: summarizer(source), require_citations([evidence_id]))


def _tokens(totals):
    return totals["tokens_in"] + totals["tokens_out"]


def _per(tokens, count):
    return tokens // count if count else None


def measures(events):
    """Tokens per verified claim and per closed package, by agent and by side. An agent's claims are the admission
    events it carries. A package is closed when a checkpoint says "package.closed". None means nothing to divide by."""
    nodes = observe.tree(events)
    verified, closed = {}, set()
    for event in events:
        if event["kind"] == "admission" and event.get("status") == "verified":
            verified[event.get("agent")] = verified.get(event.get("agent"), 0) + 1
        elif event["kind"] == "checkpoint" and event.get("status") == "package.closed" and "package" in event:
            closed.add(event["package"])
    agents, sides = {}, {}
    for node in nodes:
        tokens, count = _tokens(node["own"]), verified.get(node["agent"], 0)
        agents[node["agent"]] = {"tokens": tokens, "verified": count, "tokens_per_verified": _per(tokens, count)}
        side = sides.setdefault(node["side"] or "none", {"tokens": 0, "verified": 0})
        side["tokens"] += tokens
        side["verified"] += count
    for side in sides.values():
        side["tokens_per_verified"] = _per(side["tokens"], side["verified"])
    totals = observe.totals(events)
    closed_tokens = sum(_tokens(totals["packages"][p]) for p in closed if p in totals["packages"])
    return {"agents": agents, "sides": sides, "tokens": totals["tokens"], "verified": totals["verified"],
            "tokens_per_verified": totals["tokens_per_verified"], "closed_packages": len(closed),
            "tokens_per_closed_package": _per(closed_tokens, len(closed))}
