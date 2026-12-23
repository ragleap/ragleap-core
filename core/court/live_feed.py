"""Live feed, alerts and replay for a case (#2081 part 2, part of #2079).

Plain code, standard library only. It turns the events of core/court/observe.py into server-sent-event text (SSE), keeps no
buffer per viewer, checks a role function the caller passes in, resumes after a dropped connection, raises budget and
stall alerts, and replays a finished case step by step. It has no web route and no page: whoever writes the route sends the
strings. Public functions return dicts with "ok" and a refusal is {"ok": False, "error": code}.
"""
import json
import threading

from core.court import observe

MAX_POLL = 100
MAX_REPLAY = 5000
_FILTERS = ("agent", "package", "side")


def _generation(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


def encode(event, generation=None):
    """One SSE frame. The optional generation distinguishes case lifetimes without changing event data."""
    if not (isinstance(event, dict) and event.get("kind") in observe.KINDS and type(event.get("id")) is int):
        return None
    if generation is not None and not _generation(generation):
        return None
    cursor = str(event["id"]) if generation is None else "%s:%d" % (generation, event["id"])
    return "id: %s\nevent: %s\ndata: %s\n\n" % (cursor, event["kind"], json.dumps(event, sort_keys=True, ensure_ascii=True))


KEEPALIVE = ": keepalive\n\n"


def parse_last_event_id(value):
    """The Last-Event-ID header: an opaque generation:id cursor, legacy digits, or nothing."""
    if value is None or value == "":
        return {"ok": True, "id": 0}
    if isinstance(value, str) and value.isascii() and len(value) <= 45:
        generation, sep, number = value.partition(":")
        if not sep:
            number, generation = generation, None
        if number.isdigit() and len(number) <= 12 and (generation is None or _generation(generation)):
            result = {"ok": True, "id": int(number)}
            if generation is not None:
                result["generation"] = generation
            return result
    return {"ok": False, "error": "bad_last_event_id"}


def _wanted(event, filters):
    return all(v is None or event.get(k) == v for k, v in filters.items())


class Feed:
    """One viewer of one case. Create it with open_feed(). It keeps no event buffer: it reads the bus's own bounded store
    after the last id it sent, so a slow viewer cannot make memory grow."""

    def __init__(self, bus, tenant, case, viewer, may_read, filters, after):
        self._bus, self._tenant, self._case = bus, tenant, case
        self._viewer, self._may_read, self._filters = viewer, may_read, filters
        self._seen, self._closed = after["id"], False
        self._generation = after.get("generation")
        self._news = threading.Event()
        self._stop = bus.subscribe(tenant, case, lambda event: self._news.set())

    def wait(self, timeout):
        """Block until something new may be there (or the time is up). A route calls this between polls."""
        woke = self._news.wait(timeout) if type(timeout) in (int, float) and 0 <= timeout <= 60 else False
        self._news.clear()
        return woke

    def poll(self, limit=MAX_POLL):
        """The next frames, in order, each event once. Asked again for the role every time. If the bus no longer holds
        events the viewer never got, a "gap" frame says which ids were lost."""
        if self._closed:
            return {"ok": False, "error": "closed"}
        if not (type(limit) is int and 0 < limit <= MAX_POLL):
            return {"ok": False, "error": "bad_request"}
        try:
            allowed = self._may_read(self._viewer, self._tenant, self._case) is True
        except Exception:
            allowed = False
        if not allowed:
            self.close()
            return {"ok": False, "error": "forbidden"}
        generation, newest, retained = self._bus.feed_snapshot(self._tenant, self._case)
        frames = []
        if generation is not None:
            changed = self._generation is not None and self._generation != generation
            if changed or self._seen > newest:
                # Legacy numeric cursors can detect a restart only while the new sequence is below the cursor.
                self._seen = 0
                frames.append('id: %s:0\nevent: reset\ndata: {"reason": "sequence_restarted"}\n\n' % generation)
            self._generation = generation
        found = [event for event in retained if event["id"] > self._seen][:limit]
        if found and found[0]["id"] > self._seen + 1:
            frames.append("event: gap\ndata: %s\n\n" % json.dumps({"missed_from": self._seen + 1, "missed_to": found[0]["id"] - 1}))
        for event in found:
            self._seen = event["id"]
            frame = encode(event, generation) if _wanted(event, self._filters) else None
            if frame:
                frames.append(frame)
        return {"ok": True, "frames": frames or [KEEPALIVE], "last_id": self._seen}

    def close(self):
        self._closed = True
        if self._stop:
            self._stop()


def open_feed(bus, tenant, case, viewer, may_read, last_event_id=None, agent=None, package=None, side=None):
    """Start a feed. Every refusal looks the same for a case that does not exist and one the viewer may not read."""
    after = parse_last_event_id(last_event_id)
    if not after["ok"]:
        return after
    if not (callable(may_read) and all(v is None or observe._name(v) for v in (agent, package, side))):
        return {"ok": False, "error": "bad_request"}
    try:
        allowed = may_read(viewer, tenant, case) is True
    except Exception:
        allowed = False
    feed = None
    if allowed:
        feed = Feed(bus, tenant, case, viewer, may_read, {"agent": agent, "package": package, "side": side}, after)
        if feed._stop is None:
            feed = None
    if feed is None:
        return {"ok": False, "error": "forbidden"}
    return {"ok": True, "feed": feed}


def alerts(events, now, case_budget=None, package_budgets=None, stall_after=None, warn_at=0.8):
    """Budget and stall alerts from the events so far. now is in the same unit as the event times; budgets are tokens."""
    package_budgets = {} if package_budgets is None else package_budgets
    if not (isinstance(events, list) and type(now) in (int, float) and 0 < warn_at < 1
            and (case_budget is None or (type(case_budget) is int and case_budget > 0))
            and isinstance(package_budgets, dict)
            and all(type(v) is int and v > 0 for v in package_budgets.values())
            and (stall_after is None or (type(stall_after) in (int, float) and stall_after > 0))):
        return {"ok": False, "error": "bad_request"}
    totals = observe.totals(events)
    out = []

    def check(scope, used, limit):
        if used >= limit:
            out.append({"alert": "budget_spent", "scope": scope, "used": used, "limit": limit})
        elif used >= limit * warn_at:
            out.append({"alert": "budget_nearly_spent", "scope": scope, "used": used, "limit": limit})
    if case_budget is not None:
        check("case", totals["tokens"], case_budget)
    for package in sorted(package_budgets):
        p = totals["packages"].get(package)
        check(package, p["tokens_in"] + p["tokens_out"] if p else 0, package_budgets[package])
    if stall_after is not None:
        finished = {
            e["package"]
            for e in events
            if e["kind"] == "checkpoint"
            and e.get("status") in {"package.closed", "package.stopped", "package.failed"}
            and "package" in e
        }
        for package in sorted(totals["packages"]):
            idle = now - totals["packages"][package]["last_at"]
            if package not in finished and idle >= stall_after:
                out.append({"alert": "package_stalled", "scope": package, "idle": idle})
    return {"ok": True, "alerts": out}


def replay_at(events, step):
    """The case as it stood after the first `step` events: the agent tree and the totals."""
    if not (isinstance(events, list) and len(events) <= MAX_REPLAY and type(step) is int and 0 <= step <= len(events)):
        return {"ok": False, "error": "bad_request"}
    shown = events[:step]
    return {"ok": True, "step": step, "event": shown[-1] if shown else None, "tree": observe.tree(shown),
            "totals": observe.totals(shown)}


def timeline(events):
    """One line per event with running totals, for a scrubber. Linear in the number of events."""
    if not (isinstance(events, list) and len(events) <= MAX_REPLAY):
        return {"ok": False, "error": "bad_request"}
    tokens = calls = errors = 0
    lines = []
    for e in events:
        if e["kind"] == "model_call_end":
            calls += 1
            tokens += e.get("tokens_in", 0) + e.get("tokens_out", 0)
        elif e["kind"] == "error":
            errors += 1
        lines.append({"id": e["id"], "kind": e["kind"], "at": e["at"], "agent": e.get("agent"), "tokens": tokens,
                      "calls": calls, "errors": errors})
    return {"ok": True, "lines": lines}
