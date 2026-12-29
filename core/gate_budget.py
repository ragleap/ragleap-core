"""Call limits for the built-in tools, applied by the gate just before an action runs. Per run (a child counts on its
parent's run) and per day (UTC). Over the limit, or with the counters or the rules unreadable, the action is refused: it is
never turned into an approval request, so a limit cannot be clicked through. A call that certainly did not run is given back."""
import contextvars
import logging
from contextlib import contextmanager
from typing import Callable, Optional

from core import gate_registry, tool_usage
from core.action_result import ActionResult, not_run

logger = logging.getLogger(__name__)
_RUN = contextvars.ContextVar("ragleap_budget_run", default=None)


@contextmanager
def for_run(root_run_id: Optional[str]):
    """The run that the calls inside count on."""
    token = _RUN.set(str(root_run_id) if root_run_id else None)
    try:
        yield
    finally:
        _RUN.reset(token)


def run_of(cur, action_id: str) -> Optional[str]:
    """The run (the parent's, for a child) that waits for this action, read on the claiming cursor."""
    cur.execute("SELECT COALESCE(parent_id, id) FROM agent_runs WHERE pending_action_id = %s", (action_id,))
    row = cur.fetchone()
    return str(row[0]) if row and row[0] else None


def _store():
    return tool_usage.DatabaseCounterStore()


def _limits(action_type: str):
    """(declaration id, limits) for a built-in tool, or None for an action type that is no tool. Raises if unreadable."""
    declared = gate_registry.declaration_of(action_type)
    if declared is None:
        return None
    from core.connector_host.policy import OwnerPolicy, resolve_policy
    policy = resolve_policy(declared.to_dict(), action_type,
                            OwnerPolicy(mode="full", granted_operations=frozenset({action_type})),
                            declaration_hash=declared.hash)
    return policy.declaration_id, policy.budgets


def counted(action_type: str, send: Callable[[], object], on_refused: Callable[[str], None]):
    """Reserves one call, runs `send`, and returns its result. `on_refused` gets the reason code for the audit record."""
    taken, store = [], None
    try:
        limits = _limits(action_type)
        if limits is None:
            return send()
        ident, budgets = limits
        store, run_id = _store(), _RUN.get()
        wanted = [("run:%s" % run_id, budgets.get("max_calls_per_run"), "in this task")] if run_id else []
        wanted.append(("day:%s" % tool_usage.utc_day(), budgets.get("max_calls_per_day"), "today"))
        for scope, limit, when in wanted:
            if not limit:
                continue
            key = "%s:%s:calls" % (scope, ident)
            if store.incr_if_below(key, limit) is None:
                _give_back(store, taken)
                on_refused("budget_exceeded")
                return not_run("Not run: the limit of %d calls %s for %s is reached." % (limit, when, action_type),
                               "budget_exceeded")
            taken.append(key)
    except Exception as e:                  # a closed door, never an open one
        logger.error("The call limit of %s could not be checked (%s)", action_type, type(e).__name__)
        _give_back(store, taken)
        on_refused("budget_store_unavailable")
        return not_run("Not run: the call limit for %s could not be checked." % action_type, "budget_store_unavailable")
    result = send()
    if isinstance(result, ActionResult) and result.effect == "not_run":
        _give_back(store, taken)
    return result


def _give_back(store, keys) -> None:
    for key in keys:
        try:
            store.release(key)
        except Exception as e:              # the call stays counted: the safe direction
            logger.warning("A reserved call could not be given back (%s)", type(e).__name__)
