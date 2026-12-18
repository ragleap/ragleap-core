"""Tamper-evident integrity and completeness guarantees for Bridge audit records (simulation only)."""
from ragleap_physical import AUDIT_GENESIS, AuditVerifyResult, Bridge, Capability, Envelope, verify_audit
from ragleap_physical.adapters import FakeJointAdapter

from helpers import BASE, Clock, make, propose


def _run_full_lifecycle(max_audit=10000):
    sink = []
    bridge = Bridge(FakeJointAdapter(), Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL,
                    clock=Clock(), max_audit=max_audit, audit_sink=sink.append)
    p = propose(bridge)
    bridge.approve(p, "person:alice")
    bridge.apply(p)
    bridge.stop()
    bridge.clear_stop()
    return bridge, sink


def test_audit_chain_verifies_across_bridge_lifecycle():
    bridge, sink = _run_full_lifecycle()
    count, last_hash = bridge.audit_anchor()
    assert count == len(sink) == len(bridge.audit) == 5

    res_bridge = verify_audit(bridge.audit, expected_count=count, expected_last_hash=last_hash)
    res_sink = verify_audit(sink, expected_count=count, expected_last_hash=last_hash)
    assert res_bridge == AuditVerifyResult(True, 5, 1, 5, last_hash)
    assert res_sink == res_bridge
    assert bridge.audit[0]["prev"] == AUDIT_GENESIS
    assert bridge.audit[-1]["hash"] == last_hash


def test_empty_audit_log_and_anchor_checks():
    bridge, _adapter, _clock = make()
    count, last_hash = bridge.audit_anchor()
    assert (count, last_hash) == (0, AUDIT_GENESIS)
    assert verify_audit(bridge.audit) == AuditVerifyResult(True, 0, None, None, AUDIT_GENESIS)
    assert not verify_audit(bridge.audit, expected_count=1).ok
    assert not verify_audit(bridge.audit, expected_last_hash="a" * 64).ok


def test_verify_audit_detects_edit_reorder_insert_and_delete():
    bridge, sink = _run_full_lifecycle()
    count, last_hash = bridge.audit_anchor()

    edited = [dict(r) for r in sink]
    edited[1]["approver"] = "person:mallory"
    res = verify_audit(edited)
    assert not res.ok and res.index == 1

    reordered = [sink[0], sink[2], sink[1], sink[3], sink[4]]
    res = verify_audit(reordered)
    assert not res.ok and res.index == 1

    inserted = [sink[0], dict(sink[1]), *sink[1:]]
    res = verify_audit(inserted)
    assert not res.ok and res.index == 2

    deleted_middle = [sink[0], sink[1], sink[3], sink[4]]
    res = verify_audit(deleted_middle)
    assert not res.ok and res.index == 2

    deleted_head = sink[1:]
    res = verify_audit(deleted_head)
    assert not res.ok and res.index == 0

    truncated_tail = sink[:-1]
    assert verify_audit(truncated_tail).ok  # without an external anchor, tail truncation is undetectable
    res = verify_audit(truncated_tail, expected_count=count, expected_last_hash=last_hash)
    assert not res.ok and res.index is None


def test_verify_audit_detects_rewritten_chain_when_anchored():
    bridge, sink = _run_full_lifecycle()
    count, last_hash = bridge.audit_anchor()

    # An attacker who controls the log can recompute every hash from genesis, changing the final hash.
    rewritten = [dict(r) for r in sink]
    rewritten[1]["approver"] = "person:mallory"
    prev = AUDIT_GENESIS
    for rec in rewritten:
        rec["prev"] = prev
        body = {k: v for k, v in rec.items() if k != "hash"}
        import hashlib
        import json
        rec["hash"] = hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")
        ).hexdigest()
        prev = rec["hash"]

    assert verify_audit(rewritten, expected_count=count).ok
    res = verify_audit(rewritten, expected_count=count, expected_last_hash=last_hash)
    assert not res.ok and res.index is None


def test_capped_bridge_audit_preserves_chain_and_sink_has_full_history():
    sink = []
    bridge = Bridge(FakeJointAdapter(), Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL,
                    clock=Clock(), max_audit=3, max_pending=100, audit_sink=sink.append)
    for _ in range(10):
        propose(bridge)

    count, last_hash = bridge.audit_anchor()
    assert count == 10 and len(sink) == 10 and len(bridge.audit) == 3

    assert verify_audit(sink, expected_count=count, expected_last_hash=last_hash).ok
    assert not verify_audit(bridge.audit).ok
    res_tail = verify_audit(bridge.audit, allow_head_truncation=True, expected_count=count,
                            expected_last_hash=last_hash)
    assert res_tail == AuditVerifyResult(True, 3, 8, 10, last_hash)


def test_sink_mutation_does_not_corrupt_bridge_audit():
    def mutating_sink(rec):
        rec["event"] = "tampered_in_sink"

    bridge = Bridge(FakeJointAdapter(), Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL,
                    clock=Clock(), audit_sink=mutating_sink)
    propose(bridge)
    count, last_hash = bridge.audit_anchor()
    assert bridge.audit[0]["event"] == "validated"
    assert verify_audit(bridge.audit, expected_count=count, expected_last_hash=last_hash).ok


def test_verify_audit_rejects_malformed_inputs():
    bridge, sink = _run_full_lifecycle()
    count, _last_hash = bridge.audit_anchor()

    assert not verify_audit(["not-a-mapping"]).ok  # type: ignore[list-item]

    missing_field = [dict(sink[0])]
    del missing_field[0]["envelope"]
    res = verify_audit(missing_field)
    assert not res.ok and res.index == 0

    bool_seq = [dict(sink[0], seq=True)]
    res = verify_audit(bool_seq)
    assert not res.ok and res.index == 0

    assert not verify_audit([], expected_count=False).ok  # type: ignore[arg-type]
    assert not verify_audit(sink, expected_count=True).ok  # type: ignore[arg-type]
    assert count == len(sink)

    bad_hex = [dict(sink[0], prev="z" * 64)]
    assert not verify_audit(bad_hex).ok

    bad_hash_hex = [dict(sink[0], hash="not-hex")]
    assert not verify_audit(bad_hash_hex).ok

    nan_body = [dict(sink[0], t=float("nan"))]
    res = verify_audit(nan_body)
    assert not res.ok and res.index == 0

    non_json_body = [dict(sink[0], extra=object())]
    res = verify_audit(non_json_body)
    assert not res.ok and res.index == 0


def test_concurrent_stop_preserves_audit_chain_integrity():
    import threading
    from ragleap_physical.errors import EnvelopeViolation, SafetyStop

    sink = []
    sink_lock = threading.Lock()

    def thread_safe_sink(rec):
        with sink_lock:
            sink.append(rec)

    bridge = Bridge(FakeJointAdapter(), Envelope(BASE), org_id="org_demo", max_capability=Capability.CONTROL,
                    clock=Clock(), chunk_s=0.01, audit_sink=thread_safe_sink)
    p = propose(bridge)
    bridge.approve(p, "person:alice")

    errors = []

    def run_apply():
        try:
            bridge.apply(p)
        except SafetyStop:
            pass
        except EnvelopeViolation as exc:
            # If stop() halts the adapter right before advance() runs, advance() makes no progress.
            if exc.code != "no_progress":
                errors.append(exc)
        except Exception as exc:  # pragma: no cover - unexpected failure
            errors.append(exc)

    t1 = threading.Thread(target=run_apply)
    t2 = threading.Thread(target=bridge.stop)
    t1.start()
    t2.start()
    t1.join(timeout=5)
    t2.join(timeout=5)

    assert not errors
    count, last_hash = bridge.audit_anchor()
    assert verify_audit(bridge.audit, expected_count=count, expected_last_hash=last_hash).ok
    ordered_sink = sorted(sink, key=lambda r: r["seq"])
    assert verify_audit(ordered_sink, expected_count=count, expected_last_hash=last_hash).ok


def test_failed_log_leaves_audit_anchor_unchanged():
    import pytest

    bridge, _adapter, _clock = make()
    propose(bridge)
    anchor_before = bridge.audit_anchor()
    assert anchor_before[0] == 1

    with pytest.raises(TypeError):
        bridge._log("bad", payload=object())
    with pytest.raises(ValueError):
        bridge._log("bad_nan", payload=float("nan"))

    assert bridge.audit_anchor() == anchor_before
    assert len(bridge.audit) == 1

    propose(bridge)
    count, last_hash = bridge.audit_anchor()
    assert count == 2
    assert verify_audit(bridge.audit, expected_count=count, expected_last_hash=last_hash).ok


def test_verify_audit_handles_non_ascii_expected_last_hash():
    res_empty = verify_audit([], expected_last_hash="é" * 64)
    assert not res_empty.ok and res_empty.index is None

    _bridge, sink = _run_full_lifecycle()
    res_non_empty = verify_audit(sink, expected_last_hash="é" * 64)
    assert not res_non_empty.ok and res_non_empty.index is None
