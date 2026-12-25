"""Sub-agents: a run can hand one self-contained task to a colleague role, which works on it as a child run and returns a
short result. Off unless SUBAGENTS_ENABLED=true (and the agent loop is on).

Rules, all enforced here and in core/agent_loop.py:
- depth 1: a child cannot hand off further; at most SUBAGENT_MAX_CHILDREN children per run (default 3);
- at most SUBAGENT_MAX_PARALLEL children work at the same moment on this server (default 2);
- the whole tree shares a token cap (SUBAGENT_TREE_TOKENS) and each child has its own (SUBAGENT_CHILD_TOKENS); tokens are
  estimated from the text sent and received, like the usage ledger does when a provider reports none;
- a child works for at most SUBAGENT_SECONDS in its first stretch (a resumed child has no such limit);
- every child action passes the same approval gate as any action, with the child's own role; a child starts as tainted when
  its parent is, and the parent becomes tainted when a child read outside content;
- what a child returns is untrusted text for its parent (the loop's observation block neutralises it);
- a child that needs an approval puts its parent on hold; the parent goes on when the child ends.
"""
import hashlib
import logging
import os
import threading
import time
from typing import Dict, List, Optional

from core import budget

logger = logging.getLogger(__name__)

MAX_DEPTH = 1

# The checks a child has passed when `subagent_started` is written, in order; the audit event carries them, so it says which checks
# admitted the child and not only that the code has them.
ADMISSION_CHECKS = "grant,single_use,tools_resolved,effects_declared,role_active,reservation,start_record"

# Reasons that mean "the gate could NOT decide or something broke", as opposed to "the gate decided no". They end the parent as FAILED
# (not done, not budget) and their audit events carry decided=False, so a failure never reads like a refusal (Boardy, P1-H review).
UNDECIDED = frozenset({"check_failed", "plan_check_failed", "grant_unavailable", "no_grant", "unknown_key", "bad_grant", "grant_used",
                       "grant_check_failed", "reservation_unavailable", "child_not_started"})
TASK_CAP = 600
CAPACITY_WAIT_SECONDS = 30
_sem = None
_sem_lock = threading.Lock()


def _int_env(name: str, default: int, lo: int, hi: int) -> int:
    try:
        n = int(os.environ.get(name, default))
    except ValueError:
        n = default
    return max(lo, min(n, hi))


def enabled() -> bool:
    return os.environ.get("SUBAGENTS_ENABLED", "").strip().lower() == "true"


def max_children() -> int:
    return _int_env("SUBAGENT_MAX_CHILDREN", 3, 1, 5)


def max_parallel() -> int:
    return _int_env("SUBAGENT_MAX_PARALLEL", 2, 1, 4)


def tree_tokens() -> int:
    return _int_env("SUBAGENT_TREE_TOKENS", 30000, 1000, 200000)


def child_tokens() -> int:
    return _int_env("SUBAGENT_CHILD_TOKENS", 8000, 500, 100000)


def child_seconds() -> int:
    return _int_env("SUBAGENT_SECONDS", 120, 10, 600)


def _semaphore() -> threading.BoundedSemaphore:
    global _sem
    with _sem_lock:
        if _sem is None:
            _sem = threading.BoundedSemaphore(max_parallel())
        return _sem


def _count_children(run_id: str) -> int:
    from core.employees._db import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT count(*) FROM agent_runs WHERE parent_id = %s", (str(run_id),))
        n = cur.fetchone()[0]
        cur.close()
        return int(n)
    finally:
        conn.close()


def reservation_limit(parent: Dict) -> int:
    """How many tokens the children of this parent may hold in total (reserved while running, actual once ended): the tree cap
    minus what the parent itself used, and never more than the parent role's own remaining budget. The role ledger is a cost
    counter and fails OPEN (None = no cap); the tree cap always applies."""
    room = tree_tokens() - int((parent or {}).get("tokens_used") or 0)
    try:
        role = (parent or {}).get("role")
        left = budget.remaining(None if role in ("auto", "team") else role)
    except Exception:
        left = None
    return room if left is None else min(room, left)


# The reservation counter lives on the PARENT's row. That equals a counter for the whole tree only while every child's parent is the
# root run (MAX_DEPTH == 1). run_delegation therefore refuses to reserve against a parent that is itself a child unless this is
# "tree" (a root-level counter every reservation compare-and-swaps against, which does not exist yet). The property is enforced in
# code, not by pinning the number: raising MAX_DEPTH or its default cannot silently break the bound.
RESERVATION_SCOPE = "parent"


def check_depth_invariant() -> None:
    """Raises when the depth limit is above 1 while the reservation counter is per parent: that combination would let the per-parent
    bound be mistaken for a per-tree bound. Checked when this module is imported (the app does not start) and again by run_delegation's
    scope guard on every spawn (which also refuses the reservation below the first level), so the invariant is structural and not only
    a test that runs in CI."""
    if MAX_DEPTH > 1 and RESERVATION_SCOPE != "tree":
        raise RuntimeError(f"MAX_DEPTH={MAX_DEPTH} needs a tree-wide reservation counter (RESERVATION_SCOPE='tree'); refusing to start")


check_depth_invariant()


def reserve_reason(reserved: int, spawned: int) -> str:
    """The one cause of a refused reservation, from the numbers the refusing statement itself used: the slots come first."""
    return "child_limit" if int(spawned) >= max_children() else "budget_reserved"


def reserve_child_result(parent_id: str, cap: int, limit: int):
    """(\"ok\", {reserved, spawned}) when the reservation was made; (\"refused\", {code, reserved, spawned, limit, cap, max_children})
    when slots or budget did not allow it, where `code` (child_limit or budget_reserved) comes from the SAME statement and the SAME
    locked row version that made the decision, so it cannot disagree with the refusal; (\"error\", None) when the database could not be
    reached or the parent row does not exist. ONE statement: the parent row is locked (FOR UPDATE) and read, and the update, if
    allowed, is computed from those locked values only, never from a second read. A refusal writes nothing."""
    from core.employees._db import get_connection
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute(
                "WITH o AS (SELECT id, reserved_tokens AS r0, spawned AS s0 FROM agent_runs WHERE id = %(id)s FOR UPDATE), "
                "u AS (UPDATE agent_runs a SET reserved_tokens = o.r0 + %(cap)s, spawned = o.s0 + 1 FROM o "
                "      WHERE a.id = o.id AND o.s0 < %(maxc)s AND o.r0 + %(cap)s <= %(limit)s RETURNING a.reserved_tokens AS r1, a.spawned AS s1) "
                "SELECT o.r0, o.s0, u.r1, u.s1 FROM o LEFT JOIN u ON TRUE",
                {"id": str(parent_id), "cap": int(cap), "maxc": max_children(), "limit": int(limit)})
            row = cur.fetchone()
            conn.commit()
            cur.close()
        finally:
            conn.close()
        if not row:
            return "error", None                         # no such parent row: nothing to reserve against, and no reason to give
        r0, s0, r1, s1 = row
        if s1 is not None:
            return "ok", {"reserved": int(r1), "spawned": int(s1)}
        return "refused", {"code": reserve_reason(r0, s0), "reserved": int(r0), "spawned": int(s0), "limit": int(limit), "cap": int(cap),
                           "max_children": max_children()}
    except Exception as e:
        logger.warning("Sub-agent reservation failed (refusing the spawn): %s", e)
        return "error", None


def reserve_child(parent_id: str, cap: int, limit: int) -> Optional[Dict]:
    """Reserve `cap` tokens and one child slot on the PARENT's row in ONE conditional UPDATE (compare-and-swap in the database); see
    reserve_child_result. Returns the new totals, or None when refused (slots used up, not enough budget left, or the database could
    not be reached: a spawn limit is a safety counter, so it fails CLOSED). A crash after this call leaves a reservation that only
    lowers what the parent may still spawn; reconcile_children frees it when a spawn is refused for budget."""
    state, row = reserve_child_result(parent_id, cap, limit)
    return row if state == "ok" else None


def refund_child(parent_id: str, cap: int) -> None:
    """Give back a reservation whose child row was never written."""
    from core.employees._db import get_connection
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE agent_runs SET reserved_tokens = GREATEST(0, reserved_tokens - %s), spawned = GREATEST(0, spawned - 1) "
                        "WHERE id = %s", (int(cap), str(parent_id)))
            conn.commit()
            cur.close()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Sub-agent refund failed (the reservation stays; that only lowers the budget): %s", e)


def release_child(child_id: str) -> bool:
    """A child ended: turn its reservation into what it really used. Safe to call twice (the child's own reservation is zeroed
    under a row lock, so only the first call changes the parent). True when a reservation was settled."""
    from core.employees._db import get_connection
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT parent_id, reserved_tokens, tokens_used FROM agent_runs WHERE id = %s AND reserved_tokens > 0 FOR UPDATE",
                        (str(child_id),))
            row = cur.fetchone()
            if not row:
                conn.commit()
                cur.close()
                return False
            parent_id, cap, used = row[0], int(row[1]), int(row[2] or 0)
            cur.execute("UPDATE agent_runs SET reserved_tokens = 0 WHERE id = %s", (str(child_id),))
            cur.execute("UPDATE agent_runs SET reserved_tokens = GREATEST(0, reserved_tokens - %s + %s) WHERE id = %s",
                        (cap, used, str(parent_id)))
            conn.commit()
            cur.close()
            return True
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Sub-agent reservation release failed (the reservation stays; that only lowers the budget): %s", e)
        return False


def _refusal_text(code: str, facts: Dict) -> str:
    if code == "child_limit":
        return f"Stopped: the limit of {facts.get('max_children', max_children())} sub-agents was reached (reason: child_limit)."
    if code == "budget_reserved":
        return (f"Stopped: the sub-agent token budget is fully reserved (reason: budget_reserved; {facts.get('reserved')} of "
                f"{facts.get('limit')} tokens are held and a child needs {facts.get('cap')}).")
    return "Stopped: the sub-agent budget could not be checked (reason: reservation_unavailable)."


def _idle_text(seconds: int) -> str:
    seconds = int(seconds)
    return f"{seconds // 60} minutes" if seconds % 60 == 0 and seconds >= 120 else f"{seconds} seconds"


def _abandon_child(child_id: str, status: str, stale_seconds: int) -> bool:
    """End a child run nobody is working on any more. ONE conditional UPDATE: it only changes a run that still has the status we
    saw and has not been saved for longer than the stale limit, so a child that is alive (its save moves updated_at) is never hit."""
    from core.employees._db import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("UPDATE agent_runs SET status = 'failed', updated_at = now(), summary = %s "
                    "WHERE id = %s AND status = %s AND updated_at < now() - make_interval(secs => %s)",
                    (f"Stopped: this run was abandoned (no activity for over {_idle_text(stale_seconds)}, for example after a restart); "
                     "its budget reservation was released.", str(child_id), status, int(stale_seconds)))
        done = cur.rowcount == 1
        conn.commit()
        cur.close()
        return done
    finally:
        conn.close()


def reconcile_children(parent_id: str) -> Dict:
    """Settle or release the budget reservations of this parent's children that a dead child left behind (P1-E). Called when a
    spawn is refused for budget, so a leaked reservation cannot shrink the parent's budget for good. For every child that still holds
    a reservation: an ended child is settled to what it really used; a child "running" with no save for longer than the stale limit,
    or "waiting_approval" with no pending action and no save for that long, is ended as failed and settled; a live child or one
    truly waiting for an approval is left alone. "Waiting" is read from the child's own row: the claim of its approval restarts its clock
    (see _claim_and_release), so a child whose approved effect is running is not mistaken for an abandoned one. Every change writes an
    audit event. Never raises. NOT atomic across children: each child is handled by its own statements, so when one fails the counts
    (settled, released) say what was done before the failure, `error` is set, and nothing is rolled back; "nothing was changed after the
    failure" holds only from the failure point on."""
    from core import agent_loop
    from core.employees._db import get_connection
    out = {"settled": 0, "released": 0, "kept": 0, "changed": False}
    try:
        stale = int(agent_loop.CANCEL_STALE_SECONDS)
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT c.id, c.status, c.tokens_used, c.reserved_tokens, EXTRACT(EPOCH FROM (now() - c.updated_at)), "
                        "EXISTS (SELECT 1 FROM autonomy_pending p WHERE p.action_id = c.pending_action_id) "
                        "FROM agent_runs c WHERE c.parent_id = %s AND c.reserved_tokens > 0", (str(parent_id),))
            rows = cur.fetchall()
            cur.close()
        finally:
            conn.close()
        for cid, status, used, reserved, idle, has_pending in rows:
            cid, idle = str(cid), float(idle or 0)
            if status not in ("running", "waiting_approval"):
                if release_child(cid):
                    out["settled"] += 1
                    _emit("subagent_reservation_settled", parent_run=str(parent_id), child_run=cid, reason="child_ended",
                          reserved=int(reserved), used=int(used or 0))
                continue
            # This idle test is a cheap pre-filter. _abandon_child repeats it atomically inside its UPDATE, so a mutation of this line is
            # equivalent (a live child is still refused there and counted as kept), not a test gap; the live-child tests pin the outcome.
            if not (idle > stale and (status == "running" or not has_pending)):
                out["kept"] += 1
                continue
            if _abandon_child(cid, status, stale):
                release_child(cid)
                out["released"] += 1
                _emit("subagent_reservation_released", parent_run=str(parent_id), child_run=cid, reason="abandoned_" + status,
                      idle_seconds=int(idle), reserved=int(reserved), used=int(used or 0))
            else:
                out["kept"] += 1
    except Exception as e:
        logger.warning("Sub-agent reservation reconciliation failed (nothing was changed after the failure): %s", e)
        out["error"] = True
    out["changed"] = bool(out["settled"] or out["released"])
    return out


def _tree_used(root_id: str) -> int:
    from core.employees._db import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT coalesce(sum(tokens_used), 0) FROM agent_runs WHERE id = %s OR parent_id = %s",
                    (str(root_id), str(root_id)))
        n = cur.fetchone()[0]
        cur.close()
        return int(n)
    finally:
        conn.close()


def _active_roles() -> List[str]:
    from core.employees import roles
    return [r["role"] for r in roles.list_roles(active_only=True)]


def with_delegate(tools: Dict[str, str], run: Dict) -> Dict[str, str]:
    """The tools of a run, plus `delegate` when this run may hand work to a colleague."""
    try:
        if not enabled() or int(run.get("depth") or 0) >= MAX_DEPTH:
            return tools
        if run.get("id") and _count_children(run["id"]) >= max_children():
            return tools
        names = _active_roles()
        if not names:
            return tools
        out = dict(tools)
        out["delegate"] = (
            "Hand ONE self-contained task to a colleague role, who works on it and returns a short result. "
            "target: exactly one of these role names: " + ", ".join(names) + ". "
            f"content: the task in plain words (at most {TASK_CAP} characters) with everything the colleague needs, "
            "because the colleague sees only this text. A colleague cannot hand work off further. "
            f"At most {max_children()} per request."
        )
        return out
    except Exception as e:
        logger.warning("Sub-agent tool check failed (non-fatal): %s", e)
        return tools


class _ToolView(dict):
    """The only fields resolved_tools may read of a run. At spawn it is called with a child that has no row yet, when the child is
    driven with the full row: reading any other field (for instance run["forced"]) would make the two digests differ and refuse
    every in-flight child, so it raises here instead (tests/test_start_record.py)."""
    ALLOWED = ("id", "parent_id", "role", "depth")

    def _check(self, k):
        if k not in self.ALLOWED:
            raise KeyError(f"resolved_tools may only read {self.ALLOWED}, not {k!r}")

    def __getitem__(self, k):
        self._check(k)
        return dict.__getitem__(self, k)

    def get(self, k, default=None):
        self._check(k)
        return dict.get(self, k, default)


def resolved_tools(run: Dict) -> Dict[str, str]:
    """THE tool list of a run. The gate hashes it into a child's signed start record and the loop uses the same function to
    drive the child, so what was signed is what runs. It sees only a four-field view of the run (see _ToolView)."""
    from core.employees import actions
    view = _ToolView({k: (run or {}).get(k) for k in _ToolView.ALLOWED})
    return limit_to_parent(with_delegate(actions.available_tools(), view), view)


def parent_tool_names(parent: Dict) -> set:
    """The tool names a parent run may use. Today every run has the same list; this is the one place to narrow it per run."""
    from core.employees import actions
    return set(actions.available_tools())


def limit_to_parent(tools: Dict[str, str], run: Dict) -> Dict[str, str]:
    """A child's tools are its parent's tools, never more. A top-level run is unchanged. Fails closed (no tools)."""
    parent_id = (run or {}).get("parent_id")
    if not parent_id:
        return tools
    try:
        from core import agent_loop
        parent = agent_loop.get_run(parent_id)
        if parent is None:
            return {}
        allowed = parent_tool_names(parent)
        return {k: v for k, v in tools.items() if k in allowed}
    except Exception as e:
        logger.warning("Sub-agent tool limit failed, giving the child no tools: %s", e)
        return {}


def _children_tokens(parent_id: str, self_id) -> int:
    """Tokens the OTHER children of this parent already spent (they are booked to their own roles, not to the parent's)."""
    from core.employees._db import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT coalesce(sum(tokens_used), 0) FROM agent_runs WHERE parent_id::text = %s AND id::text <> %s",
                    (str(parent_id), str(self_id or "")))
        n = cur.fetchone()[0]
        cur.close()
        return int(n)
    finally:
        conn.close()


def budget_stop(run: Dict) -> bool:
    """True when a child must stop because its PARENT's role budget is spent, so a child draws the smaller of its own
    remaining budget and its parent's. The child's OWN role budget and the global caps need no check here: agent_loop._llm
    checks them before every model call, children included (a test pins that). What the other children of this parent
    already spent is subtracted, because it is booked to their own roles. Token budgets are cost control and fail OPEN,
    like core/budget.py: a ledger that cannot be read stops nobody."""
    pid = (run or {}).get("parent_id")
    if not pid:
        return False
    try:
        from core import agent_loop
        parent = agent_loop.get_run(pid)
        if parent is None:
            return False
        left = budget.remaining(None if parent.get("role") in ("auto", "team") else parent.get("role"))
        if left is None:
            return False
        return left - (_children_tokens(pid, run.get("id")) + int(run.get("tokens_used") or 0)) <= 0
    except Exception as e:
        logger.warning("Sub-agent budget stop check failed (not stopping): %s", e)
        return False


def _other_steps(root_id: str, self_id) -> int:
    """Steps taken by the other runs of this tree (the root and its children)."""
    from core.employees._db import get_connection
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT coalesce(sum(jsonb_array_length(steps)), 0) FROM agent_runs "
                    "WHERE (id::text = %s OR parent_id::text = %s) AND id::text <> %s", (str(root_id), str(root_id), str(self_id or "")))
        n = cur.fetchone()[0]
        cur.close()
        return int(n)
    finally:
        conn.close()


def steps_exhausted(run: Dict, limit: int) -> bool:
    """True when this run, or its whole run tree, has used the step limit: delegating does not multiply the steps.
    A step limit is an action cap, so it fails CLOSED: a tree whose count cannot be read stops."""
    own = len(run.get("steps") or [])
    if own >= limit:
        return True
    parent = run.get("parent_id")
    if not parent and not any(s.get("tool") == "delegate" for s in run.get("steps", [])):
        return False
    try:
        root = parent or run.get("id")
        return bool(root) and own + _other_steps(root, run.get("id")) >= limit
    except Exception as e:
        logger.warning("Sub-agent step check failed (stopping): %s", e)
        return True


def over_budget(run: Dict) -> bool:
    """True when this run (a child, or a parent that has delegated) must stop because a token cap was reached."""
    try:
        parent = run.get("parent_id")
        delegated = any(s.get("tool") == "delegate" for s in run.get("steps", []))
        if not parent and not delegated:
            return False
        if parent and int(run.get("tokens_used") or 0) >= child_tokens():
            return True
        root = parent or run.get("id")
        return bool(root) and _tree_used(root) >= tree_tokens()
    except Exception as e:
        logger.warning("Sub-agent budget check failed (not stopping): %s", e)
        return False


def _emit(event: str, **fields) -> None:
    try:
        from core import audit
        audit.emit(event, **fields)
    except Exception:
        pass


def _apply_child(parent: Dict, step: Dict, child: Optional[Dict]) -> None:
    from core import agent_loop
    st = (child or {}).get("status", "failed")
    step["status"] = "executed" if st == "done" else "failed"
    text = ((child or {}).get("summary") or f"The sub-agent stopped ({st}).")
    step["observation"] = f"Sub-agent {step.get('target')} finished ({st}): {text}"[:agent_loop.OBS_CAP]
    if child and child.get("tainted"):
        parent["tainted"] = True


def run_delegation(parent: Dict, service, role: Optional[str], target: str, task: str, auth: Dict) -> Optional[Dict]:
    """Start and drive one child for a parent run. NOT to be called directly: core.autonomy.execute_delegation (the gate) is the
    only caller (a tripwire test and the boundary scan enforce it) and passes the decision `auth` it got from authorize_spawn.
    Returns None when the parent should go on with its next step, or an outcome dict when the parent must stop (finished, or
    waiting because the child needs an approval)."""
    from core import agent_loop, autonomy
    ok, why = autonomy.check_spawn_grant(auth, parent, target)     # evidence that the gate said yes, not an assertion (defence in depth)
    if ok:
        try:
            if agent_loop.start_record_exists(auth["spawn_id"]):         # single use: a spawn id that already started a child is spent
                ok, why = False, "grant_used"
        except Exception as e:
            logger.warning("Spawn id check failed, refusing: %s", e)
            ok, why = False, "grant_check_failed"
    if not ok:
        _emit("subagent_denied", parent_run=str((parent or {}).get("id")), role=target, reason=why, decided=False)
        return agent_loop._finish(parent, None, role, "failed", f"Stopped: the sub-agent was not started because there is no valid decision from the gate (reason: {why}).")
    if int(parent.get("depth") or 0) > 0 and RESERVATION_SCOPE != "tree":                # see RESERVATION_SCOPE
        _emit("subagent_denied", parent_run=parent.get("id"), role=target, reason="reservation_scope_unsupported", depth=int(parent.get("depth") or 0))
        return agent_loop._finish(parent, None, role, "budget", "Stopped: a sub-agent below the first level needs a budget counter for the whole "
                                  "tree, which does not exist yet (reason: reservation_scope_unsupported).")
    sig = ["delegate", target, hashlib.sha256(task.encode()).hexdigest()[:16]]
    if any(s.get("sig") == sig for s in parent["steps"]):
        return agent_loop._finish(parent, service, role, "done", "Stopped: the same action was proposed twice.")
    if over_budget(parent):
        return agent_loop._finish(parent, None, role, "budget", "Stopped: the sub-agent token cap was reached.")
    if not parent.get("_persisted", parent.get("id") is not None):
        agent_loop._save(parent)
    import uuid
    child_id = str(uuid.uuid4())
    child_depth = int(parent.get("depth") or 0) + 1
    child_tools = resolved_tools({"id": child_id, "parent_id": parent["id"], "role": target, "depth": child_depth})
    if not child_tools:                                  # an explicit check with its own reason, not a missing record
        _emit("subagent_denied", parent_run=parent["id"], role=target, reason="no_tools")
        return agent_loop._finish(parent, service, role, "done", "Stopped: this sub-agent would have no tools, so it was not started.")
    unknown = autonomy.unresolved_tools(child_tools)
    if unknown:
        _emit("subagent_denied", parent_run=parent["id"], role=target, reason="unknown_tool_handler", tools=",".join(unknown))
        return agent_loop._finish(parent, service, role, "done", "Stopped: a tool of this sub-agent has no known handler, so it was not started.")
    undeclared = autonomy.undeclared_effects(child_tools)
    if undeclared:                                       # a tool with no declared effect class is never started (P1-H); not a handler problem
        _emit("subagent_denied", parent_run=parent["id"], role=target, reason="undeclared_effect", tools=",".join(undeclared))
        return agent_loop._finish(parent, service, role, "done", "Stopped: a tool of this sub-agent has no declared effect class, so it was not started (reason: undeclared_effect).")
    try:                                                  # the role was checked at the gate; check it again NOW, so a revoked role cannot start one more child
        role_active = target in _active_roles()
    except Exception as e:
        logger.warning("Sub-agent role re-check failed, refusing: %s", e)
        _emit("subagent_denied", parent_run=parent["id"], role=target, reason="plan_check_failed", decided=False)
        return agent_loop._finish(parent, None, role, "failed", "Stopped: the sub-agent plan could not be checked (reason: plan_check_failed).")
    if not role_active:
        _emit("subagent_denied", parent_run=parent["id"], role=target, reason="role_not_active", decided=True)
        return agent_loop._finish(parent, service, role, "done", "Stopped: the role of this sub-agent is no longer active, so it was not started (reason: role_not_active).")
    child_query = task[:agent_loop.TEXT_CAP]
    child_tainted = bool(parent["tainted"])
    record = autonomy.spawn_record(auth.get("spawn_id"), child_id, parent["id"], target, child_depth, auth["force_approval"],
                                   autonomy.tools_digest(child_tools), autonomy.task_digest(target, child_query), child_tainted)
    if record is None:
        _emit("subagent_denied", parent_run=parent["id"], role=target, reason="no_record")
        return agent_loop._finish(parent, service, role, "done", "Stopped: no start record could be made for this sub-agent.")
    step = {"tool": "delegate", "target": target, "content": task[:600], "sig": sig, "status": "running",
            "forced_approval": False, "observation": "", "child_run_id": None}
    sem = _semaphore()
    if not sem.acquire(timeout=CAPACITY_WAIT_SECONDS):
        step["status"] = "failed"
        step["observation"] = "Sub-agent capacity is busy right now; try again later."
        parent["steps"].append(step)
        agent_loop._save(parent)
        return None
    try:
        cap = None
        try:                                                            # anything that raises here ends the parent with a named reason
            cap = child_tokens()
            limit = reservation_limit(parent)
            state, info = reserve_child_result(parent["id"], cap, limit)   # P1-B: one atomic statement, before anything is created
            if state == "refused":
                if reconcile_children(parent["id"])["changed"]:         # P1-E: free what a dead child left behind, then try once more
                    state, info = reserve_child_result(parent["id"], cap, limit)
        except Exception as e:
            logger.warning("Sub-agent reservation step failed (refusing the spawn): %s", e)
            state, info = "error", None
        if state != "ok":
            # the reason comes out of the refusing statement itself (P1-H); an error or anything else is never reported as a full budget
            if state == "refused" and isinstance(info, dict) and info.get("code") in ("child_limit", "budget_reserved"):
                code, facts = info["code"], {k: v for k, v in info.items() if k != "code"}
            else:
                code, facts = "reservation_unavailable", {}
            _emit("subagent_denied", parent_run=parent["id"], role=target, reason=code, decided=code not in UNDECIDED, **facts)
            return agent_loop._finish(parent, service if code == "child_limit" else None, role,
                                      "done" if code == "child_limit" else ("budget" if code == "budget_reserved" else "failed"),
                                      _refusal_text(code, facts))
        child = {"id": None, "role": target, "query": child_query, "context_answer": "", "status": "running",
                 "steps": [], "tainted": child_tainted, "pending_action_id": None, "summary": "",
                 "parent_id": parent["id"], "depth": int(parent.get("depth") or 0) + 1, "tokens_used": 0,
                 "deadline": time.time() + child_seconds()}
        try:
            agent_loop._save_child(child, record, reserved=cap)
        except Exception as e:                           # for example a spent spawn id (the primary key of the start record): no child exists
            logger.warning("Sub-agent child could not be saved, refusing: %s", e)
            refund_child(parent["id"], cap)
            _emit("subagent_denied", parent_run=parent["id"], role=target, reason="child_not_started", decided=False)
            return agent_loop._finish(parent, None, role, "failed", "Stopped: the sub-agent could not be started (reason: child_not_started).")
        step["child_run_id"] = child["id"]
        parent["steps"].append(step)
        agent_loop._save(parent)
        _emit("subagent_started", parent_run=parent["id"], child_run=child["id"], role=target, depth=child["depth"], spawn_id=record["spawn_id"],
              admitted_by=ADMISSION_CHECKS)
        previous = budget.get_role()
        try:
            budget.set_role(None if target in ("auto", "team") else target)
            agent_loop._drive(child, service, target)
        finally:
            budget.set_role(previous)
    finally:
        sem.release()
    fresh = agent_loop.get_run(child["id"])
    if not fresh or fresh["status"] != "waiting_approval":
        release_child(child["id"])           # idempotent: normally the child's own end already settled it
    if fresh and fresh["status"] == "waiting_approval":
        step["status"] = "waiting_child"
        parent["status"] = "waiting_approval"
        parent["pending_action_id"] = None
        agent_loop._save(parent)
        out = agent_loop._outcome(parent)
        out["action_id"] = fresh.get("pending_action_id")
        return out
    _apply_child(parent, step, fresh)
    agent_loop._save(parent)
    _emit("subagent_finished", parent_run=parent["id"], child_run=child["id"], status=(fresh or {}).get("status"))
    return None


def on_child_ended(child: Dict) -> None:
    """A child run ended. If its parent was put on hold for it (the child needed an approval), the parent goes on."""
    try:
        from core import agent_loop
        if child.get("id"):
            release_child(child["id"])       # settle the child's budget reservation (P1-B), whatever happens to the parent
        parent = agent_loop.get_run(child["parent_id"]) if child.get("parent_id") else None
        if not parent or parent["status"] != "waiting_approval":
            return
        step = next((s for s in reversed(parent["steps"])
                     if s.get("tool") == "delegate" and s.get("child_run_id") == child["id"]), None)
        if step is None or step.get("status") != "waiting_child":
            return
        _apply_child(parent, step, agent_loop.get_run(child["id"]))
        parent["status"] = "running"
        parent["pending_action_id"] = None
        agent_loop._save(parent)
        _emit("subagent_finished", parent_run=parent["id"], child_run=child["id"], status=child.get("status"))
        role = parent.get("role")
        if not agent_loop.enabled():
            agent_loop._finish(parent, None, role, "done", "The agent loop was switched off, so the run stopped here.")
            return

        def go():
            try:
                budget.set_role(None if role in ("auto", "team") else role)
                agent_loop._drive(parent, agent_loop._service(), role)
            except Exception as e:
                logger.warning("Parent run could not be resumed (non-fatal): %s", e)
                try:
                    agent_loop._finish(parent, None, role, "failed", "Stopped: the run could not be resumed.")
                except Exception:
                    pass
        agent_loop._spawn(go)
    except Exception as e:
        logger.warning("Sub-agent follow-up failed (non-fatal): %s", e)
