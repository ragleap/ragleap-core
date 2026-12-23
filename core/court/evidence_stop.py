"""Offline stop conditions for obtaining missing evidence, with no acquisition path."""

import re
import threading
from dataclasses import dataclass
from itertools import islice

from core.court.tokens import Budget

_CHANNELS = ("manual", "web", "connector")
_KEY = re.compile(r"[A-Za-z0-9_.-]{1,60}", re.ASCII)
_REF = re.compile(r"E[1-9][0-9]{0,17}", re.ASCII)
_MAX_REQUIREMENTS = 256
_MAX_REFUSALS = 512


def _whole(value):
    return type(value) is int and value >= 0


def _valid(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


@dataclass(frozen=True)
class MissingEvidence:
    """An independently defined missing item and its potential provider category."""

    key: str
    description: str
    provider: str

    def __post_init__(self):
        if (not _valid(self.key, _KEY) or not _valid(self.provider, _KEY)
                or not isinstance(self.description, str)
                or not self.description.strip() or len(self.description) > 500
                or not self.description.isprintable()):
            raise ValueError("invalid missing evidence declaration")


def plan_missing_evidence(requirements, *, approved_sources=None):
    """Classify outstanding requirements for a trusted case controller; do not dispatch anything.

    Each requirement is a dict with MissingEvidence's three fields. The controller supplies current, case-specific
    approved source candidates, each bound to the exact same three fields plus channel (web or connector) and a
    registered source id. Provider hints alone never authorize a search. The plan does not reserve tokens, check
    the source's permissions or replace the outward-action gate.
    """
    def parse(records, *, source=False):
        fields = {"key", "description", "provider"} | ({"channel", "source"} if source else set())
        if type(records) is not list or len(records) > _MAX_REQUIREMENTS:
            return None
        parsed = {}
        for row in records:
            if (type(row) is not dict or any(type(k) is not str for k in row)
                    or row.keys() != fields or any(type(v) is not str for v in row.values())):
                return None
            try:
                requirement = MissingEvidence(row["key"], row["description"], row["provider"])
            except ValueError:
                return None
            if requirement.key in parsed:
                return None
            if source and (row["channel"] not in ("web", "connector") or not _valid(row["source"], _KEY)):
                return None
            parsed[requirement.key] = (requirement, dict(row))
        return parsed

    needed = parse(requirements)
    allowed = parse([] if approved_sources is None else approved_sources, source=True)
    if needed is None:
        return {"ok": False, "error": "bad_requirements"}
    if allowed is None:
        return {"ok": False, "error": "bad_approved_sources"}
    search, human = [], []
    for key, (requirement, _) in needed.items():
        match = allowed.get(key)
        if match and match[0] == requirement:
            search.append({**match[1], "requires_approval": True})
        else:
            human.append({**vars(requirement), "channel": "manual", "requires_approval": True})
    return {"ok": True, "search_proposals": search, "human_requests": human}


class EvidenceStop:
    """One in-memory case guard. Call before dispatch and after admission, never to dispatch."""

    def __init__(self, required, *, max_requests, max_rounds, extra_tokens):
        needs = tuple(islice(required, _MAX_REQUIREMENTS + 1))
        if len(needs) > _MAX_REQUIREMENTS or not all(isinstance(n, MissingEvidence) for n in needs):
            raise ValueError("invalid case requirements")
        if len({n.key for n in needs}) != len(needs):
            raise ValueError("duplicate evidence keys")
        if not all(_whole(n) for n in (max_requests, max_rounds, extra_tokens)):
            raise ValueError("limits must be non-negative whole numbers")
        self._needed = {n.key: n for n in needs}
        self._budget = Budget(extra_tokens, role_caps={"investigator": extra_tokens})
        self._max_requests, self._max_rounds = max_requests, max_rounds
        self._lock = threading.Lock()
        self._round = 0
        self._seen = set()
        self._pending = {}
        self._admitted = {}
        self._journal = []
        self._refusals = 0
        self._unlogged_refusals = 0
        self._closed = None

    def _record(self, kind, **fields):
        self._journal.append({"seq": len(self._journal) + 1, "kind": kind, **fields})

    def _close(self, reason):
        if self._closed is None:
            self._closed = reason
            self._record("closed", reason=reason)
        return {"ok": False, "error": "closed", "reason": self._closed}

    def _refuse(self, reason, **fields):
        if self._refusals < _MAX_REFUSALS:
            self._refusals += 1
            self._record("refused", reason=reason, **fields)
        else:
            self._unlogged_refusals += 1
            self._close("audit_limit")
        return {"ok": False, "error": reason}

    def begin_round(self):
        """Start the next round only after all previous reservations are settled."""
        with self._lock:
            if self._closed is not None:
                return self._refuse("closed")
            if self._pending:
                return self._refuse("pending_answers")
            if len(self._admitted) == len(self._needed):
                return self._close("requirements_met")
            if self._round >= self._max_rounds:
                return self._close("round_limit")
            self._round += 1
            return {"ok": True, "round": self._round}

    def request(self, key, channel, *, reserve_tokens):
        """Reserve the trusted upper bound before any existing evidence operation."""
        with self._lock:
            if self._closed is not None:
                return self._refuse("closed")
            if not _valid(key, _KEY) or key not in self._needed or channel not in _CHANNELS:
                return self._refuse("unknown_request")
            if not _whole(reserve_tokens) or reserve_tokens == 0:
                return self._refuse("invalid_reservation", key=key)
            if not self._round:
                return self._refuse("round_not_started", key=key)
            if key in self._seen:
                return self._refuse("duplicate_request", key=key, channel=channel)
            if len(self._seen) >= self._max_requests:
                self._refuse("request_limit", key=key)
                return self._close("request_limit")
            reserved = self._budget.reserve("evidence", "investigator", reserve_tokens)
            if not reserved["ok"]:
                self._refuse("token_limit", key=key)
                return self._close("token_limit")
            self._seen.add(key)
            self._pending[key] = reserved["reservation"]
            self._record("request", key=key, channel=channel, round=self._round,
                         reserved=reserve_tokens)
            return {"ok": True, "key": key, "round": self._round}

    def answer(self, key, *, actual_tokens, admitted_ref=None):
        """Settle once, optionally with a ledger reference verified by the trusted host."""
        with self._lock:
            if not _valid(key, _KEY) or key not in self._pending:
                return self._refuse("no_pending_request")
            reservation = self._pending[key]
            if (not _whole(actual_tokens)
                    or (admitted_ref is not None and not _valid(admitted_ref, _REF))):
                # Invalid completion cannot refund a possibly spent reservation.
                self._budget.settle(reservation, reservation.tokens, 0)
                del self._pending[key]
                self._refuse("invalid_answer", key=key)
                return self._close("invalid_answer")
            self._budget.settle(reservation, actual_tokens, 0)
            del self._pending[key]
            if actual_tokens > reservation.tokens:
                self._record("answer", key=key, outcome="token_overrun", used=actual_tokens)
                return self._close("token_overrun")
            if self._closed is not None:
                self._record("answer", key=key, outcome="late", used=actual_tokens)
                return {"ok": False, "error": "late_answer"}
            if admitted_ref is not None:
                self._admitted[key] = admitted_ref
            self._record("answer", key=key, outcome="admitted" if admitted_ref else "missing",
                         used=actual_tokens, ref=admitted_ref)
            return {"ok": True, "admitted": admitted_ref is not None}

    def finish(self):
        """Close when no further evidence will be obtained, including a timeout."""
        with self._lock:
            if self._closed is None:
                self._close("evidence_unavailable" if self._needed.keys() - self._admitted.keys()
                            else "requirements_met")
            return self._snapshot()

    def _snapshot(self):
        missing = [{**vars(item)} for key, item in self._needed.items() if key not in self._admitted]
        result = {"closed": self._closed is not None, "reason": self._closed, "missing": missing,
                  "admitted": dict(self._admitted), "budget": self._budget.snapshot(),
                  "rounds": self._round, "requests": len(self._seen),
                  "unlogged_refusals": self._unlogged_refusals}
        if self._closed is not None and missing:
            result["verdict"] = "cannot decide"
        return result

    def snapshot(self):
        """Inspect without closing. Successful acquisition is not a verdict."""
        with self._lock:
            return self._snapshot()

    def events(self):
        """Return ordered in-memory records, safe to copy to a reviewed proof sink."""
        with self._lock:
            return [dict(event) for event in self._journal]
