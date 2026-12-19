"""Token budgets and the small-model-first ladder for the AI court (stage C3).

Plain code, no network, no files, no model of its own: models are passed in as functions, so everything here is tested with fakes.
Integers only. The rules (see docs/ai-court.md): a budget per case, per role and per agent; every call reserves tokens first and settles
what it really used; agents see digests of the evidence they cite, not whole documents; a small model answers first and a stronger
one only when the answer is not acceptable; the bench of judges stops asking as soon as the result cannot change; a repeated
question is answered from a cache; and when the budget is gone the court says "cannot decide" instead of overspending.
"""
import hashlib
import threading
from collections import OrderedDict

VERDICTS = ("proven", "likely", "not proven", "cannot decide")
DEFAULT_SHARES = {"clerk": 5, "advocate": 25, "investigator": 25, "critic": 15, "judge": 25, "chief": 5}
MAX_EVENTS = 10000
MAX_CACHE_TEXT = 20000
MAX_ID = 40


def estimate_tokens(text) -> int:
    """The same rough count the rest of the product uses (one token for about four characters)."""
    n = len(text) if isinstance(text, str) else 0
    return (n + 3) // 4 if n else 0


def _whole(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


# ---------------------------------------------------------------- sharing a budget

def allocate(total, weights) -> dict:
    """Split `total` tokens by whole-number weights so the parts add up to exactly `total` (largest remainder, ties by name)."""
    if not _whole(total) or not isinstance(weights, dict) or not weights or not all(_whole(w) for w in weights.values()):
        return {}
    weight_sum = sum(weights.values())
    if weight_sum == 0:
        return {}
    base = {k: total * w // weight_sum for k, w in weights.items()}
    left = total - sum(base.values())
    order = sorted(weights, key=lambda k: (-(total * weights[k] % weight_sum), k))
    for k in order[:left]:
        base[k] += 1
    return base


class Reservation:
    def __init__(self, agent, role, tokens):
        self.agent, self.role, self.tokens, self.done = agent, role, tokens, False


class Budget:
    """Tokens for one case. `case_tokens` is the hard cap; `role_caps` (default: DEFAULT_SHARES of the case) cap each role;
    `agent_cap` (0 = none) caps each agent. reserve() before a call, settle() after it with what was really used."""

    def __init__(self, case_tokens, role_caps=None, agent_cap=0):
        if not _whole(case_tokens) or not _whole(agent_cap):
            raise ValueError("budgets are whole numbers of tokens")
        self.case_tokens = case_tokens
        self.role_caps = dict(role_caps) if role_caps is not None else allocate(case_tokens, DEFAULT_SHARES)
        if not all(_whole(v) for v in self.role_caps.values()):
            raise ValueError("budgets are whole numbers of tokens")
        self.agent_cap = agent_cap
        self._lock = threading.Lock()
        self._used = self._reserved = 0
        self._role = {}
        self._agent = {}
        self._events = []
        self.overruns = 0
        self.stopped = None

    def _event(self, kind, agent, role, tokens, **more):
        if len(self._events) < MAX_EVENTS:
            self._events.append(dict(kind=kind, agent=agent, role=role, tokens=tokens, **more))

    def reserve(self, agent, role, tokens) -> dict:
        """Ask for tokens before a call. {"ok": True, "reservation": r} or {"ok": False, "reason": "case"|"role"|"agent"|"unknown_role"|"bad_amount"}."""
        if not _whole(tokens) or tokens == 0 or not isinstance(agent, str) or not agent:
            return {"ok": False, "reason": "bad_amount"}
        if role not in self.role_caps:
            return {"ok": False, "reason": "unknown_role"}
        with self._lock:
            if self._used + self._reserved + tokens > self.case_tokens:
                self.stopped = "budget"
                self._event("refused", agent, role, tokens, reason="case")
                return {"ok": False, "reason": "case"}
            if self._role.get(role, 0) + tokens > self.role_caps[role]:
                self._event("refused", agent, role, tokens, reason="role")
                return {"ok": False, "reason": "role"}
            if self.agent_cap and self._agent.get(agent, 0) + tokens > self.agent_cap:
                self._event("refused", agent, role, tokens, reason="agent")
                return {"ok": False, "reason": "agent"}
            self._reserved += tokens
            self._role[role] = self._role.get(role, 0) + tokens
            self._agent[agent] = self._agent.get(agent, 0) + tokens
            self._event("reserved", agent, role, tokens)
            return {"ok": True, "reservation": Reservation(agent, role, tokens)}

    def settle(self, reservation, tokens_in, tokens_out) -> bool:
        """Record what the call really used. A call that used more than it reserved is counted (`overruns`) and still charged in full."""
        if not isinstance(reservation, Reservation) or reservation.done or not _whole(tokens_in) or not _whole(tokens_out):
            return False
        actual = tokens_in + tokens_out
        with self._lock:
            reservation.done = True
            self._reserved -= reservation.tokens
            self._used += actual
            self._role[reservation.role] += actual - reservation.tokens
            self._agent[reservation.agent] += actual - reservation.tokens
            if actual > reservation.tokens:
                self.overruns += 1
            self._event("settled", reservation.agent, reservation.role, actual, reserved=reservation.tokens)
            if self._used + self._reserved >= self.case_tokens:
                self.stopped = "budget"
        return True

    def cancel(self, reservation) -> bool:
        """Give a reservation back (the call never happened)."""
        if not isinstance(reservation, Reservation) or reservation.done:
            return False
        with self._lock:
            reservation.done = True
            self._reserved -= reservation.tokens
            self._role[reservation.role] -= reservation.tokens
            self._agent[reservation.agent] -= reservation.tokens
            self._event("cancelled", reservation.agent, reservation.role, reservation.tokens)
        return True

    def used(self) -> int:
        return self._used

    def remaining(self) -> int:
        return max(0, self.case_tokens - self._used - self._reserved)

    def exhausted(self) -> bool:
        return self.stopped == "budget"

    def snapshot(self) -> dict:
        with self._lock:
            return {"case_tokens": self.case_tokens, "used": self._used, "reserved": self._reserved, "remaining": self.remaining(),
                    "by_role": dict(self._role), "by_agent": dict(self._agent), "overruns": self.overruns, "stopped": self.stopped}

    def events(self) -> list:
        with self._lock:
            return [dict(e) for e in self._events]


def stop_result(budget) -> dict | None:
    """When the budget is gone the court's answer is "cannot decide", never a guess made with what was left."""
    if budget.exhausted():
        return {"verdict": "cannot decide", "reason": "budget exhausted", "used": budget.used(), "cap": budget.case_tokens}
    return None


# ---------------------------------------------------------------- digests of cited evidence

def build_context(evidence, ids, per_item_tokens=300, total_tokens=2000) -> dict:
    """What one agent is shown: only the evidence items it cites, each cut to `per_item_tokens`, in order, until `total_tokens` is full.
    `evidence` maps an id to its text. Returns the text and which ids were included, cut, left out for room, or missing."""
    included, cut, omitted, missing, lines, used = [], [], [], [], [], 0
    seen = set()
    for eid in ids if isinstance(ids, (list, tuple)) else []:
        if not isinstance(eid, str):
            missing.append(str(eid)[:40])         # an id that is not text can never name an item (and may not be hashable)
            continue
        if eid in seen:
            continue
        seen.add(eid)
        item = evidence.get(eid) if isinstance(evidence, dict) else None
        text = item.get("text") if isinstance(item, dict) else item
        if not isinstance(text, str):
            missing.append(eid)
            continue
        limit = per_item_tokens * 4
        clipped = text[:limit]
        line = "[%s] %s" % (eid, clipped)
        cost = estimate_tokens(line)
        if used + cost > total_tokens:
            omitted.append(eid)
            continue
        lines.append(line)
        used += cost
        included.append(eid)
        if len(clipped) < len(text):
            cut.append(eid)
    return {"text": "\n".join(lines), "tokens": used, "included": included, "cut": cut, "omitted": omitted, "missing": missing}


# ---------------------------------------------------------------- citations

def cited_ids(text) -> list:
    """Evidence ids written as [E1] or [E1, E2] in a text, in order, without repeats. Read by hand, no regular expression."""
    s = text if isinstance(text, str) else ""
    out, i, n = [], 0, len(s)
    while i < n:
        if s[i] != "[":
            i += 1
            continue
        j = s.find("]", i + 1, i + 1 + 4 * (MAX_ID + 2))
        if j < 0:
            i += 1
            continue
        parts = [p.strip() for p in s[i + 1:j].split(",")]
        if parts and all(p and len(p) <= MAX_ID and p[0].isalpha() and all(c.isalnum() or c in "-_" for c in p) for p in parts):
            for p in parts:
                if p not in out:
                    out.append(p)
            i = j + 1
        else:
            i += 1
    return out


def require_citations(valid_ids, minimum=1):
    """An `accept` function for the ladder: the answer must cite at least `minimum` evidence ids and every id must exist."""
    valid = set(valid_ids)

    def accept(text):
        ids = cited_ids(text)
        if len(ids) < minimum:
            return False, "no_citation"
        unknown = [i for i in ids if i not in valid]
        if unknown:
            return False, "unknown_evidence_id"
        return True, "ok"
    return accept


# ---------------------------------------------------------------- cache

class AnswerCache:
    """Remembers accepted answers to repeated questions. The key holds the question, the tier and `extra` (put the evidence
    hashes there, so changed evidence never reuses an old answer). Oldest entries go first."""

    def __init__(self, max_entries=256):
        self.max_entries = max(1, int(max_entries))
        self._items = OrderedDict()
        self._lock = threading.Lock()
        self.hits = self.misses = 0

    @staticmethod
    def key(prompt, tier, extra="") -> str:
        normal = " ".join(str(prompt).split()).lower()
        return hashlib.sha256("\x1f".join((str(tier), str(extra), normal)).encode("utf-8")).hexdigest()

    def get(self, key):
        with self._lock:
            if key in self._items:
                self._items.move_to_end(key)
                self.hits += 1
                return self._items[key]
            self.misses += 1
            return None

    def put(self, key, text) -> bool:
        if not isinstance(text, str) or len(text) > MAX_CACHE_TEXT:
            return False
        with self._lock:
            self._items[key] = text
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)
        return True

    def __len__(self):
        return len(self._items)


# ---------------------------------------------------------------- the ladder

def run_ladder(prompt, tiers, accept, budget, agent, role, cache=None, extra="") -> dict:
    """Ask the first (smallest) tier; go to the next only when the answer is not acceptable. A tier is
    {"name", "model": function(prompt, max_output) -> {"text", optional "tokens_in", "tokens_out"}, optional "max_output"}.
    `accept(text)` returns (ok, reason). Every call reserves tokens first; when the budget refuses, the ladder stops with
    {"ok": False, "stopped": "budget"}. A model that raises, or answers in the wrong shape, counts as a failed attempt."""
    attempts, last_text = [], ""
    for tier in tiers:
        name, model = tier["name"], tier["model"]
        max_out = int(tier.get("max_output", 500))
        use_cache = cache is not None
        key = cache.key(prompt, name, extra) if use_cache else None
        if use_cache:
            hit = cache.get(key)
            if hit is not None:
                ok, reason = _accepted(accept, hit)
                attempts.append({"tier": name, "tokens": 0, "cached": True, "accepted": ok, "reason": reason})
                if ok:
                    return {"ok": True, "tier": name, "text": hit, "attempts": attempts, "tokens": sum(a["tokens"] for a in attempts)}
                continue
        got = budget.reserve(agent, role, estimate_tokens(prompt) + max_out)
        if not got["ok"]:
            return {"ok": False, "stopped": "budget", "reason": got["reason"], "attempts": attempts, "last_text": last_text}
        reservation = got["reservation"]
        try:
            response = model(prompt, max_out)
        except Exception:                                  # the message is not kept: it could carry a secret
            budget.cancel(reservation)
            attempts.append({"tier": name, "tokens": 0, "cached": False, "accepted": False, "reason": "model_error"})
            continue
        text = response.get("text") if isinstance(response, dict) else None
        if not isinstance(text, str):
            budget.cancel(reservation)
            attempts.append({"tier": name, "tokens": 0, "cached": False, "accepted": False, "reason": "bad_response"})
            continue
        t_in = response.get("tokens_in") if _whole(response.get("tokens_in")) else estimate_tokens(prompt)
        t_out = response.get("tokens_out") if _whole(response.get("tokens_out")) else estimate_tokens(text)
        budget.settle(reservation, t_in, t_out)
        last_text = text
        ok, reason = _accepted(accept, text)
        attempts.append({"tier": name, "tokens": t_in + t_out, "cached": False, "accepted": ok, "reason": reason})
        if ok:
            if use_cache:
                cache.put(key, text)
            return {"ok": True, "tier": name, "text": text, "attempts": attempts, "tokens": sum(a["tokens"] for a in attempts)}
    return {"ok": False, "stopped": "no_acceptable_answer", "attempts": attempts, "last_text": last_text}


def _accepted(accept, text):
    try:
        ok, reason = accept(text)
    except Exception:
        return False, "accept_error"
    return bool(ok), str(reason)[:60]


# ---------------------------------------------------------------- the bench stops as soon as the result cannot change

def bench_state(votes, size) -> dict:
    """Votes so far: [{"judge", "verdict"}]. A verdict wins with more than half of the bench. The bench stops asking when a verdict has
    that majority, or when no verdict can reach it any more (then the result is "cannot decide"). An unknown verdict counts as
    "cannot decide"; a judge's second vote is ignored."""
    if not isinstance(size, int) or isinstance(size, bool) or size < 1:
        return {"decided": False, "error": "bad_size"}
    counts, judges, order = {v: 0 for v in VERDICTS}, {}, []
    for vote in votes if isinstance(votes, (list, tuple)) else []:
        judge = vote.get("judge") if isinstance(vote, dict) else None
        if not isinstance(judge, str) or not judge or judge in judges or len(judges) >= size:
            continue
        verdict = vote.get("verdict")
        verdict = verdict if verdict in VERDICTS else "cannot decide"
        judges[judge] = verdict
        counts[verdict] += 1
    pending = size - len(judges)
    need = size // 2 + 1
    winners = [v for v in VERDICTS if counts[v] >= need]
    verdict = reason = None
    if winners:
        verdict, reason = winners[0], "majority"
    elif all(counts[v] + pending < need for v in VERDICTS):
        verdict, reason = "cannot decide", "no_majority_possible"
    out = {"decided": verdict is not None, "verdict": verdict, "reason": reason, "counts": counts, "pending": pending, "needed": need}
    out["dissent"] = sorted(j for j, v in judges.items() if v != verdict) if verdict else []
    return out
