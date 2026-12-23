"""Live observability of a case (#2081 part 1, part of #2079).

Plain code, standard library only: no database, network or model call. An event has a fixed set of typed fields and no
free text, so prompts and answers cannot be put in one. The bus is in memory, OFF by default, bounded, and every call
names the tenant and the case. tree() and totals() are pure functions of a list of events, so a finished case can be
replayed. Who may read a case is the caller's job.
"""
import re
import threading
from uuid import uuid4
from collections import OrderedDict, deque

KINDS = ("spawn", "assignment", "model_call_start", "model_call_end", "checker_call", "question", "answer",
         "admission", "fusion", "stop", "fallback", "error", "checkpoint")
CHOICES = ("user_profile", "task_profile", "automatic", "fallback")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}", re.ASCII)
_TEXT_FIELDS = ("agent", "parent_agent", "package", "role", "side", "model", "status")
_NUMBER_FIELDS = ("parent", "tokens_in", "tokens_out", "cost_micro", "latency_ms")
_MAX_NUMBER = 10**12


def _name(value):
    return isinstance(value, str) and _NAME.fullmatch(value) is not None


class Bus:
    def __init__(self, clock, enabled=False, max_events=5000, max_cases=100, max_subscribers=20):
        self._clock, self.enabled = clock, enabled is True
        self._max_events, self._max_cases, self._max_subscribers = max_events, max_cases, max_subscribers
        self._lock = threading.Lock()
        self._tenants = {}          # tenant -> OrderedDict(case -> {"generation", "seq", "events", "listeners"})
        self.listener_errors = 0

    def _case(self, tenant, case):
        """Caller holds the lock. A tenant with too many cases loses its OWN oldest one."""
        cases = self._tenants.setdefault(tenant, OrderedDict())
        if case not in cases:
            while len(cases) >= self._max_cases:
                cases.popitem(last=False)
            cases[case] = {"generation": uuid4().hex, "seq": 0, "events": deque(maxlen=self._max_events), "listeners": []}
        return cases[case]

    def publish(self, tenant, case, kind, **fields):
        """Returns {"ok": True, "id": n}. With the bus off nothing is kept and the answer is {"ok": True, "id": 0}."""
        if not self.enabled:
            return {"ok": True, "id": 0}
        if not (_name(tenant) and _name(case)) or kind not in KINDS:
            return {"ok": False, "error": "bad_event"}
        event = {"kind": kind, "case": case}
        for key, value in fields.items():
            if key in _TEXT_FIELDS and _name(value):
                event[key] = value
            elif key in _NUMBER_FIELDS and type(value) is int and 0 <= value <= _MAX_NUMBER:
                event[key] = value
            elif key == "choice" and value in CHOICES:
                event[key] = value
            elif value is not None:
                return {"ok": False, "error": "bad_field"}
        with self._lock:
            box = self._case(tenant, case)
            box["seq"] += 1
            event["id"], event["at"] = box["seq"], self._clock()
            box["events"].append(event)
            listeners = list(box["listeners"])
        for listener in listeners:
            try:
                listener(dict(event))
            except Exception:           # watching a run must never break the run
                self.listener_errors += 1
        return {"ok": True, "id": event["id"]}

    def feed_snapshot(self, tenant, case):
        """The generation, newest id and retained events, read atomically; no case is created."""
        with self._lock:
            box = self._tenants.get(tenant, {}).get(case)
            if box is None:
                return None, 0, []
            return box["generation"], box["seq"], [dict(e) for e in box["events"]]

    def events(self, tenant, case, after=0, agent=None, package=None, side=None):
        _, _, found = self.feed_snapshot(tenant, case)
        wanted = {"agent": agent, "package": package, "side": side}
        return [e for e in found if e["id"] > after and all(v is None or e.get(k) == v for k, v in wanted.items())]

    def subscribe(self, tenant, case, listener):
        """Returns a function that ends the subscription, or None if the bus is off or the case has too many."""
        if not self.enabled or not (_name(tenant) and _name(case)):
            return None
        with self._lock:
            listeners = self._case(tenant, case)["listeners"]
            if len(listeners) >= self._max_subscribers:
                return None
            listeners.append(listener)

        def stop():
            with self._lock:
                if listener in listeners:
                    listeners.remove(listener)
        return stop

    def resume_listener(self, tenant, case):
        """An on_event for core.court.resume.run_package: its events become checkpoint events."""
        def on_event(name, data):
            self.publish(tenant, case, "checkpoint", package=data.get("package"), status=name)
        return on_event


_SUMS = ("tokens_in", "tokens_out", "cost_micro", "latency_ms")


def _empty():
    return {**{k: 0 for k in _SUMS}, "calls": 0, "errors": 0, "fallbacks": 0}


def _add(total, event):
    if event["kind"] == "model_call_end":
        total["calls"] += 1
        for key in _SUMS:
            total[key] += event.get(key, 0)
    elif event["kind"] == "error":
        total["errors"] += 1
    elif event["kind"] == "fallback":
        total["fallbacks"] += 1


def tree(events):
    """One node per agent, in first-seen order: its parent, children, status, own totals and "subtree" totals. A parent
    seen later than its child is not linked, so there can be no loop."""
    nodes = OrderedDict()
    for event in events:
        agent = event.get("agent")
        if agent is None:
            continue
        node = nodes.get(agent)
        if node is None:
            parent = event.get("parent_agent")
            parent = parent if parent in nodes else None
            node = nodes[agent] = {"agent": agent, "parent": parent, "children": [], "role": None, "side": None,
                                   "package": None, "status": None, "model": None, "choice": None, "own": _empty()}
            if parent:
                nodes[parent]["children"].append(agent)
        for key in ("role", "side", "package", "status", "model", "choice"):
            if key in event:
                node[key] = event[key]
        _add(node["own"], event)
    for node in nodes.values():
        node["subtree"] = dict(node["own"])
    for node in reversed(list(nodes.values())):         # children were all seen after their parents
        if node["parent"]:
            above = nodes[node["parent"]]["subtree"]
            for key, value in node["subtree"].items():
                above[key] += value
    return list(nodes.values())


def totals(events):
    """Case totals, per package times and totals, verified claims and open questions."""
    all_, packages, asked, answered, verified, refused = _empty(), {}, set(), set(), 0, 0
    for event in events:
        _add(all_, event)
        if "package" in event:
            p = packages.setdefault(event["package"], {**_empty(), "first_at": event["at"], "last_at": event["at"]})
            _add(p, event)
            p["first_at"], p["last_at"] = min(p["first_at"], event["at"]), max(p["last_at"], event["at"])
        if event["kind"] == "question":
            asked.add(event["id"])
        elif event["kind"] == "answer":
            answered.add(event.get("parent"))
        elif event["kind"] == "admission":
            verified += event.get("status") == "verified"
            refused += event.get("status") == "refused"
    tokens, calls = all_["tokens_in"] + all_["tokens_out"], all_["calls"]
    return {**all_, "tokens": tokens, "packages": packages, "verified": verified, "refused": refused,
            "tokens_per_verified": tokens // verified if verified else None,
            "verified_share": verified / (verified + refused) if verified + refused else None,
            "error_rate": all_["errors"] / calls if calls else None,
            "fallback_rate": all_["fallbacks"] / calls if calls else None,
            "open_questions": len(asked - answered)}
