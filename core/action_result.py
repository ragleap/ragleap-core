"""
The result of an action as text that also says what became of the action.

An ActionResult is a str, so callers, the log table and JSON see the same text as before. It adds `effect` ("done", "not_run"
or "unknown") and `failure` (None when done, else a code from REASONS). Only the object carries them: str(), slicing, strip()
and formatting give back a plain string, so read the outcome before any of these.
"""
from typing import Optional

EFFECTS = ("done", "not_run", "unknown")

REASONS = frozenset({
    "budget_exceeded",          # the call limit of the tool is used up (core/gate_budget.py)
    "budget_store_unavailable", # the call limit could not be checked
    "action_error",           # a local operation failed before its effect began
    "refused_input",         # empty, too long, invalid characters, or a spec that breaks a rule
    "not_enabled",           # switched off, or no token
    "not_for_tenant",        # not available for the resolved tenant
    "refused_target",        # the address or the request is not allowed (scheme, port, credentials, host, address class, folder grant)
    "host_unreachable",      # the host did not resolve, or the request was never written (no connection, TLS failed)
    "sandbox_busy",
    "sandbox_rejected",      # the sandbox answered, and refused before it started or changed anything
    "sandbox_unreachable",   # no connection was made
    "outcome_unknown",       # the request may have been received, and no usable answer came back or the answer was that it failed
    "folder_full",           # the output folder has no room left
    "unsafe_path",           # the output path did not pass the folder check
    "timed_out",             # the work ran past its time cap
    "too_large",             # the output is over its size cap
    "handshake_failed",      # the server did not complete the handshake, so the call itself was never sent
})


class ActionResult(str):
    failure: Optional[str]
    effect: str

    def __new__(cls, text: str, failure: Optional[str] = None, effect: str = "done"):
        if effect not in EFFECTS:
            raise ValueError(f"unknown effect: {effect!r}")
        if failure is not None and failure not in REASONS:
            raise ValueError(f"unknown reason: {failure!r}")
        if (failure is None) != (effect == "done"):
            raise ValueError(f"reason {failure!r} does not fit effect {effect!r}")
        self = super().__new__(cls, text)
        self.failure, self.effect = failure, effect
        return self


def done(text: str) -> ActionResult:
    """The action took place, whatever it returned."""
    return ActionResult(text)


def not_run(text: str, reason: str) -> ActionResult:
    """It is certain that the action did not take place."""
    return ActionResult(text, reason, "not_run")


def unknown(text: str, reason: str) -> ActionResult:
    """The action may or may not have taken place."""
    return ActionResult(text, reason, "unknown")



def result_for_storage(action_type: str, result: str) -> str:
    """Keep the file tool summary, not the listing, file body or preview diff.

    Only use this for persistent logs/learning, never for returning the result
    to an authorised viewer. Read a typed result's effect before slicing it.
    """
    if action_type in ("list_files", "read_file", "preview_change"):
        return (result or "").split("\n", 1)[0]
    return result
