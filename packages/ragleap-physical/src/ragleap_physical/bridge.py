"""The bridge: capability checks, proposals, approvals, the safety envelope, apply and verify.

Path for a command: proposal -> envelope check -> approval bound to the exact proposal ->
fresh re-check -> dry run -> apply in short slices -> outcome check. Any unexpected error goes to the
safe state. Only simulated adapters are accepted in this version.

Threads: all calls take one lock, except ``stop()``. ``stop()`` sets a flag at once and never waits for a
running apply; the apply notices the flag between slices (``chunk_s`` of simulated time) and stops. A busy
``stop()`` also tells the adapter to refuse commands, so a stop that lands after the last check still stops the command.
Memory: pending proposals, kept records and the in-memory audit list are all capped.
"""
from __future__ import annotations

import functools
import sys
import hashlib
import hmac
import json
import math
import threading
import time
import unicodedata
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Sequence

from .adapters.base import Adapter
from .capability import Capability
from .envelope import _is_pos_int
from .envelope import Envelope
from .errors import ApprovalError, CapabilityError, ConfigError, EnvelopeViolation, SafetyStop, ValidationError
from .observation import Observation, actor, ident
from .proposal import ExpectedOutcome, Proposal

_LIVE = ("validated", "approved", "applying", "dry_run_ok", "applied")  # records that must not be evicted
AUDIT_GENESIS = "0" * 64
_REQUIRED_AUDIT_FIELDS = ("seq", "t", "event", "envelope", "prev", "hash")


@dataclass(frozen=True)
class AuditVerifyResult:
    """Outcome of verifying a sequence of Bridge audit records."""

    ok: bool
    records: int
    first_seq: Optional[int]
    last_seq: Optional[int]
    last_hash: str
    error: Optional[str] = None
    index: Optional[int] = None


def _is_hex64(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def _same_hash(a: Any, b: str) -> bool:
    return isinstance(a, str) and a.isascii() and hmac.compare_digest(a.encode("ascii"), b.encode("ascii"))


def _audit_digest(body: Mapping[str, Any]) -> str:
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


def verify_audit(records: Sequence[Mapping[str, Any]], *, expected_count: Optional[int] = None,
                 expected_last_hash: Optional[str] = None, allow_head_truncation: bool = False) -> AuditVerifyResult:
    """Verify the sequence numbers, SHA-256 hash chain, and optional completeness anchors of audit records.

    Tamper-EVIDENT, not tamper-proof. Without ``expected_count`` and ``expected_last_hash`` (kept outside
    the log via ``bridge.audit_anchor()``), tail truncation or a full-log rewrite cannot be detected.
    Pass ``allow_head_truncation=True`` when verifying a capped ``bridge.audit`` tail. Because ``audit_sink``
    is invoked outside the log lock to avoid deadlock, concurrent callers may deliver records to a sink
    out of ``seq`` order while ``bridge.audit`` remains ordered; sort sink records by ``seq`` before verifying.
    """
    if not records:
        if expected_count is not None and (isinstance(expected_count, bool) or expected_count != 0):
            return AuditVerifyResult(False, 0, None, None, AUDIT_GENESIS,
                                     "record count does not match the anchor", None)
        if expected_last_hash is not None and not _same_hash(expected_last_hash, AUDIT_GENESIS):
            return AuditVerifyResult(False, 0, None, None, AUDIT_GENESIS,
                                     "last hash does not match the anchor", None)
        return AuditVerifyResult(True, 0, None, None, AUDIT_GENESIS)

    first_seq: Optional[int] = None
    prev_seq = 0
    prev_hash = AUDIT_GENESIS

    def bad(msg: str, idx: Optional[int], count_so_far: int) -> AuditVerifyResult:
        last_seq = None if idx == 0 or count_so_far == 0 else prev_seq
        return AuditVerifyResult(False, count_so_far, first_seq, last_seq, prev_hash, msg, idx)

    for idx, rec in enumerate(records):
        if not isinstance(rec, Mapping):
            return bad("record must be a mapping", idx, idx)
        if any(k not in rec for k in _REQUIRED_AUDIT_FIELDS):
            return bad("record is missing required audit fields", idx, idx)
        seq = rec["seq"]
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 1:
            return bad("invalid sequence number", idx, idx)
        prev = rec["prev"]
        if not _is_hex64(prev):
            return bad("invalid previous hash", idx, idx)
        if idx == 0:
            first_seq = seq
            if not allow_head_truncation:
                if seq != 1:
                    return bad("first record must have sequence number 1", idx, idx)
                if not _same_hash(prev, AUDIT_GENESIS):
                    return bad("first record prev must match genesis", idx, idx)
        else:
            if seq != prev_seq + 1:
                return bad("sequence number is out of order", idx, idx)
            if not _same_hash(prev, prev_hash):
                return bad("chain link does not match the previous record", idx, idx)
        rec_hash = rec["hash"]
        if not _is_hex64(rec_hash):
            return bad("invalid record hash", idx, idx)
        body = {k: v for k, v in rec.items() if k != "hash"}
        try:
            expected = _audit_digest(body)
        except (TypeError, ValueError):
            return bad("record content is not canonical JSON", idx, idx)
        if not _same_hash(rec_hash, expected):
            return bad("record hash does not match its content", idx, idx)
        prev_seq, prev_hash = seq, rec_hash

    count = len(records)
    if expected_count is not None:
        if (isinstance(expected_count, bool) or not isinstance(expected_count, int)
                or prev_seq != expected_count or (not allow_head_truncation and count != expected_count)):
            return AuditVerifyResult(False, count, first_seq, prev_seq, prev_hash,
                                     "record count does not match the anchor", None)
    if expected_last_hash is not None and not _same_hash(expected_last_hash, prev_hash):
        return AuditVerifyResult(False, count, first_seq, prev_seq, prev_hash,
                                 "last hash does not match the anchor", None)
    return AuditVerifyResult(True, count, first_seq, prev_seq, prev_hash)


@dataclass(frozen=True)
class ApplyResult:
    """Outcome of one apply. ``outcome_ok`` comes from a real check of the state, not from a model."""

    proposal_id: str
    state: str
    outcome_ok: bool
    final_observation: Observation
    proposal_digest: str
    envelope_digest: str


class _StopRequested(Exception):
    """Internal: stop was requested while an apply was running."""


def _says_simulated(adapter: Any) -> bool:
    """S13: true only when the adapter's ``simulated`` flag is exactly True. A truthy value that is not True, and a flag that cannot be read, count as no."""
    try:
        return adapter.simulated is True
    except Exception:  # a flag that cannot be read is not a yes
        return False


def _same_identity(a: str, b: str) -> bool:
    """Ids are the same person if they match after Unicode NFKC and case folding (letter case must not matter)."""
    fold = lambda s: unicodedata.normalize("NFKC", s).casefold().strip()
    return fold(a) == fold(b)


def _locked(fn):
    @functools.wraps(fn)
    def wrapper(self, *args, **kwargs):
        try:
            with self._lock:
                try:
                    return fn(self, *args, **kwargs)
                finally:
                    self._enforce_stop()
        finally:
            self._enforce_stop_after_release()
    return wrapper


class Bridge:
    """Holds one adapter, one envelope and the approval ledger for one organization."""

    def __init__(self, adapter: Adapter, envelope: Optional[Envelope], *, org_id: str, max_capability: Capability,
                 clock: Callable[[], float] = time.time, ttl_s: float = 300.0,
                 audit_sink: Optional[Callable[[dict], None]] = None, max_pending: int = 50,
                 max_records: int = 1000, max_audit: int = 10000, chunk_s: float = 0.25) -> None:
        ident(org_id, "org_id")
        if not _says_simulated(adapter):
            raise CapabilityError("real hardware is not supported in this version")
        if not isinstance(max_capability, Capability):
            raise CapabilityError("max_capability must be a Capability")
        if not all(_is_pos_int(v) for v in (max_pending, max_records, max_audit)):
            raise ConfigError("max_pending, max_records and max_audit must be positive whole numbers")
        for what, v in (("ttl_s", ttl_s), ("chunk_s", chunk_s)):
            try:
                ok = not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) and v > 0
            except OverflowError:
                ok = False
            if not ok:
                raise ConfigError(what + " must be a finite number above zero")
        if envelope is None:  # a bridge that only reads needs no limits
            if max_capability > Capability.ANALYSE:
                raise ConfigError("an envelope is required for recommend and control")
            envelope = Envelope.observe_only()
        elif envelope.is_observe_only and max_capability > Capability.ANALYSE:
            raise ConfigError("an observe-only envelope cannot be used with recommend or control")
        names = adapter.targets()
        if names is not None:
            missing = sorted(set(names) - set(envelope.as_dict()["targets"]))
            if missing:
                raise ConfigError("the envelope must list every joint the adapter can move; missing: " + ", ".join(missing))
        self._adapter, self._env, self.org_id = adapter, envelope, org_id
        self._max, self._clock, self._ttl, self._sink = max_capability, clock, float(ttl_s), audit_sink
        self._record_failure = threading.local()  # per thread: another request cannot overwrite it
        self._max_pending, self._max_records, self._max_audit, self._chunk_s = max_pending, max_records, max_audit, chunk_s
        self._ledger: dict = {}
        self._applied_at: deque = deque()
        self._lock = threading.RLock()
        self._log_lock = threading.Lock()
        self._stop_flag = threading.Event()
        self._stop_request_lock = threading.Lock()
        self._stop_generation = 0
        self._adapter_held = False
        self._n_obs = self._n_prop = 0
        self._audit_seq: int = 0
        self._audit_head: str = AUDIT_GENESIS
        self.audit: list = []

    @property
    def max_capability(self) -> Capability:
        """The highest capability level this bridge offers."""
        return self._max

    # ---- helpers
    def _need(self, level: Capability) -> None:
        if self._max < level:
            raise CapabilityError(f"this bridge offers at most {self._max.name.lower()}")

    def _log(self, event: str, **fields: Any) -> None:
        t = self._clock()
        with self._log_lock:
            next_seq = self._audit_seq + 1
            rec = {"seq": next_seq, "t": t, "event": event, "envelope": self._env.digest,
                   "prev": self._audit_head, **fields}
            rec["hash"] = _audit_digest(rec)
            self._audit_seq = next_seq
            self._audit_head = rec["hash"]
            self.audit.append(rec)
            extra = len(self.audit) - self._max_audit
            if extra > 0:
                del self.audit[:extra]  # memory cap; the sink (if any) has every entry
            sink_rec = dict(rec) if self._sink else None
        if self._sink and sink_rec is not None:
            in_flight = sys.exc_info()[1]  # set when this record is written while another error is propagating
            try:
                self._sink(sink_rec)
            except Exception as exc:
                self._record_failure.error = exc if in_flight is None else None
                raise

    def audit_anchor(self) -> tuple[int, str]:
        """Return ``(seq, last_hash)`` for the latest audit record logged by this bridge."""
        with self._log_lock:
            return self._audit_seq, self._audit_head

    def _safe_stop(self, why: str) -> None:
        with self._stop_request_lock:
            if not self._stop_flag.is_set():  # a new stop, so a clear_stop() that began earlier must not clear it
                self._stop_generation += 1
            self._stop_flag.set()
        try:
            self._adapter.stop()
            self._adapter_held = True
        finally:
            self._log("safe_stop", why=why)

    def _enforce_stop(self) -> None:
        """Called with the lock held: if a stop was requested and the adapter is not yet held, hold it."""
        if self._stop_flag.is_set() and not self._adapter_held:
            self._safe_stop("stop requested")

    def _enforce_stop_after_release(self) -> None:
        """Called after a call released the lock. A stop() that found the lock busy after the call's last check
        set the flag before it tried the lock, so it is seen here; hold the adapter unless another call has the
        lock, which then holds it in its own finally (#2182). Never waits."""
        if self._stop_flag.is_set() and self._lock.acquire(blocking=False):
            try:
                self._enforce_stop()
            finally:
                self._lock.release()

    # ---- observe / view
    @_locked
    def observe(self) -> Observation:
        """Read state. org_id is set here from our own config, never from the device."""
        self._need(Capability.OBSERVE)
        self._n_obs += 1
        return Observation.from_raw(self._adapter.observe_raw(), org_id=self.org_id,
                                    observation_id=f"obs_{self._n_obs:06d}")

    @_locked
    def envelope_view(self) -> dict:
        """Read-only copy of the limits."""
        self._need(Capability.OBSERVE)
        return self._env.as_dict()

    # ---- propose / approve
    def _expire_and_count(self, now: float) -> int:
        pending = 0
        for rec in self._ledger.values():
            if rec["state"] in ("validated", "approved"):
                if now > rec["proposal"].expires_at:
                    rec["state"] = "expired"
                else:
                    pending += 1
        return pending

    def _evict(self) -> None:
        over = len(self._ledger) - self._max_records
        if over <= 0:
            return
        for pid in [p for p, r in self._ledger.items() if r["state"] not in _LIVE][:over]:
            del self._ledger[pid]  # replay stays refused: an unknown proposal has no approval

    @_locked
    def propose(self, *, requested_by: str, target: str, command: str, value: float, unit: str,
                expected_outcome: ExpectedOutcome, reason: str = "") -> Proposal:
        """Return a validated proposal. Nothing is sent to the device."""
        self._need(Capability.RECOMMEND)
        now = self._clock()
        if self._expire_and_count(now) >= self._max_pending:
            self._log("rejected", code="pending_limit")
            raise EnvelopeViolation("pending_limit", "too many proposals are waiting for approval")
        obs = self.observe()
        self._n_prop += 1
        p = Proposal(f"prop_{self._n_prop:06d}", self.org_id, requested_by, target, command, value, unit,
                     expected_outcome, obs.observation_id, reason, now, now + self._ttl)
        self._env.check_state(obs)
        self._env.check_static(p, obs)
        movable = self._adapter.targets()
        if movable is not None and p.target not in movable:  # nothing to approve: apply() could only fail
            self._log("rejected", code="unknown_target")
            raise EnvelopeViolation("unknown_target", "the adapter does not list this target")
        self._ledger[p.proposal_id] = {"proposal": p, "digest": p.digest(), "state": "validated", "approval": None}
        self._evict()
        self._log("validated", proposal_id=p.proposal_id, digest=p.digest())
        return p

    @_locked
    def get_proposal(self, proposal_id: str) -> Proposal:
        """Operator side: fetch a proposal to show to the person who approves. Not a model tool."""
        rec = self._ledger.get(proposal_id)
        if rec is None:
            raise ApprovalError("unknown proposal")
        return rec["proposal"]

    @_locked
    def pending_proposals(self) -> list:
        """Operator side: proposals waiting for a person (validated, not expired), oldest first. Not a model tool."""
        self._expire_and_count(self._clock())
        return [rec["proposal"] for rec in self._ledger.values() if rec["state"] == "validated"]

    @_locked
    def approve(self, proposal: Proposal, approver: str) -> str:
        """Record an approval bound to the exact proposal shown. Returns its digest."""
        if type(proposal) is not Proposal:
            raise ApprovalError("proposal must be the validated Proposal instance")
        rec = self._ledger.get(proposal.proposal_id)
        if rec is None or rec["state"] != "validated":
            raise ApprovalError("proposal is unknown or not waiting for approval")
        try:
            actor(approver, "approver")
        except ValidationError:
            raise ApprovalError("approver must be a named person id") from None
        validated = rec["proposal"]
        if (type(validated) is not Proposal
                or Proposal.digest(proposal) != rec["digest"]
                or Proposal.digest(validated) != rec["digest"]):
            raise ApprovalError("proposal differs from the validated one")
        proposal = validated
        if _same_identity(approver, proposal.requested_by):
            self._log("rejected", proposal_id=proposal.proposal_id, code="self_approval")
            raise ApprovalError("the requester cannot approve its own proposal")
        if self._clock() > proposal.expires_at:
            rec["state"] = "expired"
            raise ApprovalError("proposal has expired")
        rec["approval"] = {"approver": approver, "digest": rec["digest"], "t": self._clock()}
        rec["state"] = "approved"
        try:
            self._log("approved", proposal_id=proposal.proposal_id, approver=approver, digest=rec["digest"])
        except BaseException:  # the approver is told it failed, so the approval must not stand
            rec["state"], rec["approval"] = "validated", None
            try:
                self._log("approval_withdrawn", proposal_id=proposal.proposal_id)
            except Exception:  # the record is kept in memory; the first error is the one to report
                pass
            raise
        return rec["digest"]

    # ---- apply
    @_locked
    def apply(self, proposal: Proposal) -> ApplyResult:
        """Apply an approved proposal in simulation, then verify the expected outcome."""
        self._need(Capability.CONTROL)
        if type(proposal) is not Proposal:
            self._log("rejected", code="invalid_proposal")
            raise ApprovalError("proposal must be the approved Proposal instance")
        if self._stop_flag.is_set():
            self._log("rejected", proposal_id=proposal.proposal_id, code="stopped")
            raise SafetyStop("the bridge is stopped")
        if not _says_simulated(self._adapter):  # S13 again at apply: the flag was read when the Bridge was built, it is read now, before any approval is used
            try:
                self._log("rejected", proposal_id=proposal.proposal_id, code="not_simulated")
            finally:  # a failing audit sink must not keep the adapter from being held
                self._safe_stop("the adapter no longer says it is simulated")
            raise CapabilityError("real hardware is not supported in this version")
        rec = self._ledger.get(proposal.proposal_id)
        if rec is None or rec["state"] != "approved":
            state = "unknown" if rec is None else rec["state"]
            self._log("rejected", proposal_id=proposal.proposal_id, code="no_valid_approval")
            raise ApprovalError(f"no valid approval (state: {state})")
        approved = rec["proposal"]
        digest = rec["digest"]
        if (type(approved) is not Proposal
                or Proposal.digest(proposal) != digest
                or Proposal.digest(approved) != digest
                or digest != rec["approval"]["digest"]):
            self._log("rejected", proposal_id=proposal.proposal_id, code="changed_after_approval")
            raise ApprovalError("proposal changed after approval")
        proposal = approved
        if self._clock() > proposal.expires_at:
            rec["state"] = "expired"
            self._log("rejected", proposal_id=proposal.proposal_id, code="expired")
            raise ApprovalError("approval has expired")
        rec["state"] = "applying"  # single use: consumed even if a later check fails
        actuated = False
        try:
            obs = self.observe()
            self._env.check_state(obs)
            self._env.check_static(proposal, obs)
            self._check_rate()
            o = proposal.expected_outcome
            if o.by_sim_time_s <= obs.sim_time_s:
                raise EnvelopeViolation("outcome_time", "expected outcome time is already past")
            dry_steps = self._step_call_budget(self._env.max_steps)
            pred = self._adapter.dry_run(proposal.target, proposal.command, proposal.value, o.by_sim_time_s,
                                         dry_steps)
            # If the adapter's work cap shortened the prediction, we must not
            # apply a command on evidence covering only part of its planned path.
            if dry_steps < self._env.max_steps and pred.reached_time is not True:
                raise EnvelopeViolation("max_steps", "adapter dry run could not reach the expected time within its step cap")
            self._env.check_dry_run(proposal.target, pred)
            if self._stop_flag.is_set():  # a stop that landed during the dry run: no command reaches the adapter
                raise _StopRequested()
            if not _says_simulated(self._adapter):  # S13 once more, after the dry run and just before the command
                raise CapabilityError("real hardware is not supported in this version")
            rec["state"] = "dry_run_ok"
            self._applied_at.append(self._clock())
            try:
                self._adapter.apply(proposal.target, proposal.command, proposal.value)
            except ValueError:
                if self._stop_flag.is_set():  # the adapter refused because a stop overtook the check above (#1339)
                    raise _StopRequested() from None
                raise
            actuated = True
            rec["state"] = "applied"
            self._run_to(o.by_sim_time_s, obs.step)
            final = self.observe()
            ok = self._outcome_ok(final, o)
            rec["state"] = "verified" if ok else "failed"
            self._log(rec["state"], proposal_id=proposal.proposal_id, digest=digest)
            return ApplyResult(proposal.proposal_id, rec["state"], ok, final, digest, self._env.digest)
        except _StopRequested:
            rec["state"] = "stopped"
            self._log("rejected", proposal_id=proposal.proposal_id, code="stopped_during_apply")
            self._safe_stop("stop requested during apply")
            raise SafetyStop("stopped while the command was running") from None
        except EnvelopeViolation as exc:
            rec["state"] = "rejected"
            try:
                self._log("rejected", proposal_id=proposal.proposal_id, code=exc.code)
            finally:  # the order of the records is unchanged, but a failing audit sink must not keep the adapter from being held
                if actuated:
                    self._safe_stop(exc.code)
            raise
        except Exception as exc:
            rec["state"] = "failed"
            try:
                self._safe_stop(type(exc).__name__)
            finally:  # hold first; log even if the adapter's stop() raises
                self._log("failed", proposal_id=proposal.proposal_id, digest=digest, code=type(exc).__name__,
                          actuated=actuated)
            raise

    def _step_call_budget(self, remaining: int) -> int:
        """Keep an adapter's work cap distinct from the envelope's episode budget."""
        limit = getattr(self._adapter, "_max_steps_per_call", None)
        if limit is None:
            return remaining
        if not _is_pos_int(limit):
            raise ConfigError("adapter step cap must be a positive whole number")
        return min(remaining, limit)

    def _run_to(self, target_t: float, start_step: int) -> None:
        """Advance in slices so a stop request is honoured within ``chunk_s`` of simulated time."""
        budget = self._env.max_steps
        while True:
            if self._stop_flag.is_set():
                raise _StopRequested()
            now = self.observe()
            if self._stop_flag.is_set():
                raise _StopRequested()
            self._env.check_workspace(now)  # runtime monitor: the real motion must stay inside, not only the prediction
            if now.sim_time_s >= target_t - 1e-12:
                return
            remaining = budget - (now.step - start_step)
            if remaining <= 0:
                raise EnvelopeViolation("max_steps", "step limit reached before the expected time")
            self._adapter.advance(min(now.sim_time_s + self._chunk_s, target_t), self._step_call_budget(remaining))
            if self.observe().step == now.step:
                raise EnvelopeViolation("no_progress", "the simulation did not advance")

    def _check_rate(self) -> None:
        now = self._clock()
        while self._applied_at and now - self._applied_at[0] >= 1.0:
            self._applied_at.popleft()
        if len(self._applied_at) >= self._env.max_commands_per_s:
            raise EnvelopeViolation("rate", "too many commands per second")

    @staticmethod
    def _outcome_ok(obs: Observation, o: ExpectedOutcome) -> bool:
        try:
            e = obs.entity(o.entity)
        except ValidationError:
            return False
        value, unit = (e.pos, e.pos_unit) if o.quantity == "pos" else (e.vel, e.vel_unit)
        return unit == o.unit and o.lo <= value <= o.hi

    # ---- stop
    def stop(self) -> None:
        """Safe state. Needs no approval, no capability and never waits for a running apply.

        The flag is set at once. If nothing is running we hold the adapter now; otherwise the running call
        holds it (an apply notices within ``chunk_s``, any other call does it when it finishes, and a stop that
        lands after that call's last check is held as soon as the call releases the lock). While a call is
        running, ``adapter.refuse_commands()`` is called at once, so a command the running apply has not sent yet
        is refused by the adapter. It waits only for an adapter call that is setting a command at that moment;
        ``refuse_commands()`` must never block on a device. If it raises, ``stop()`` logs ``refuse_commands_failed``
        with the error type and returns.
        """
        with self._stop_request_lock:
            self._stop_generation += 1
            self._stop_flag.set()
        if self._lock.acquire(blocking=False):
            try:
                self._enforce_stop()
            finally:
                self._lock.release()
        else:
            try:
                refuse = getattr(self._adapter, "refuse_commands", None)  # a duck-typed adapter may not have it
                if callable(refuse):
                    refuse()  # reaches the adapter without the bridge lock, so a command not yet sent is refused (#1339)
            except Exception as exc:  # a stop must keep working whatever the adapter does; the flag is already set
                self._log("refuse_commands_failed", error=type(exc).__name__)
            finally:
                self._log("stop_requested_while_busy")

    def clear_stop(self) -> None:
        """Operator only. Do not expose this through any model tool.

        Ending a stop invalidates every approval given before the clear: an action that was approved before the stop needs a fresh approval by a
        named person. The proposal itself stays valid until it expires. A clear when nothing was stopped changes no approval.
        A stop requested after this clear begins remains active.
        """
        # Capture before waiting for the bridge lock: a stop arriving at any point
        # after this snapshot must not be cleared by this operator action.
        with self._stop_request_lock:
            stop_generation = self._stop_generation
        try:
            with self._lock:
                try:
                    was_stopped = self._stop_flag.is_set()
                    self._adapter.clear_stop()
                    self._adapter_held = False
                    with self._stop_request_lock:
                        overtaken = self._stop_generation != stop_generation
                        if not overtaken:
                            self._stop_flag.clear()
                        else:
                            self._stop_flag.set()
                    revoked = []
                    if was_stopped:
                        for pid, rec in self._ledger.items():
                            if rec["state"] == "approved":
                                rec["state"], rec["approval"] = "validated", None
                                revoked.append(pid)
                    # revoke every approval before the first record, so a failing audit sink cannot leave one behind
                    for pid in revoked:
                        self._log("approval_revoked_by_stop", proposal_id=pid)
                    self._log("stop_clear_overtaken" if overtaken else "stop_cleared")
                finally:
                    self._enforce_stop()
        finally:
            self._enforce_stop_after_release()
