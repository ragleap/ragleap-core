"""
Pins for three lines of the child-approval binding (#2003) that no test held when it merged. Found by mutation checks on 2026-12-18: each of the
three lines below could be removed or inverted and the whole suite stayed green. These are PINS, not reproductions: they pass on main and fail when
the line is changed (each is checked below by its own mutation, listed in the pull request).
 1. A delegated approval needs a signing key: without one the approval is never created unbound (approval_binding raises), while an ordinary
    approval is still hash-only as before.
 2. The run id inside a child signature must be written in its canonical form: another spelling of the same UUID (upper case, braces) would give the
    same signed value, so it is refused as bad_signature.
 3. The tool of the approved action must still be one of the child's resolved tools, even when the recorded start record is fine.
"""
import uuid

import pytest

from core import autonomy, subagents
from tests.test_subagents import held, parent_and_children, sql, world, DONE   # noqa: F401  (world is the shared fixture)

ARGS = ("ACT1", "send_webhook", "webhook", "ops", "hello", None, "support")


def test_a_delegated_approval_is_never_created_without_a_signing_key(monkeypatch):
    monkeypatch.setattr(autonomy, "_signing_keys", lambda: (None, {}))
    with pytest.raises(ValueError, match="signing key"):
        autonomy.approval_binding(*ARGS, policy="p", child_run_id=str(uuid.uuid4()))
    h, sig = autonomy.approval_binding(*ARGS, policy="p")          # an ordinary approval keeps its old hash-only form
    assert h and sig is None


@pytest.mark.parametrize("spelling", ["upper", "braced"])
def test_another_spelling_of_the_signed_run_id_is_refused(world, monkeypatch, spelling):
    out, _ = held(world, monkeypatch, [DONE, "Parent done."])
    aid = out["action_id"]
    rid = parent_and_children()[1][0]["id"]
    sig, = sql("SELECT action_sig FROM autonomy_pending WHERE action_id = %s", (aid,), fetch=True)[0]
    prefix, child = sig.rsplit(":", 1)
    assert child == rid
    other = rid.upper() if spelling == "upper" else "{" + rid + "}"
    assert str(uuid.UUID(other)) == rid and other != rid           # the same run, written differently
    sql("UPDATE autonomy_pending SET action_sig = %s WHERE action_id = %s", (prefix + ":" + other, aid))
    assert "bad_signature" in autonomy.process_approval_response("YES " + aid)
    assert not world["sent"]
    assert any(n == "approval_mismatch" and f["reason"] == "bad_signature" for n, f in world["audit"])


def test_the_approved_tool_must_still_be_one_of_the_childs_tools(world, monkeypatch):
    out, _ = held(world, monkeypatch, [DONE, "Parent done."])
    aid = out["action_id"]
    # the start record is fine (the hash check is not what is under test here); only the tool list no longer holds the action's tool
    monkeypatch.setattr(autonomy, "check_spawn_record", lambda run, tools: (True, "ok"))
    monkeypatch.setattr(subagents, "resolved_tools", lambda run: ())
    assert "child_tool_unavailable" in autonomy.process_approval_response("YES " + aid)
    assert not world["sent"]
    assert any(n == "approval_mismatch" and f["reason"] == "child_tool_unavailable" for n, f in world["audit"])
    assert not any(n in ("child_dispatch_intent", "child_adapter_outcome") for n, _ in world["audit"])
