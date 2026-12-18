"""
Client for the isolated sandbox runner (see sandbox/runner.py): run_code
(Python) and run_shell (sh). Each is separately opt-in:
  CODE_EXEC_ENABLED=true  /  SHELL_EXEC_ENABLED=true   AND   SANDBOX_TOKEN set.
SANDBOX_URL defaults to the compose service. The model supplies only the
source/command text; it never chooses the URL, token or any container
option. Never raises: each answer is an ActionResult, which says whether the
program ran, did not run, or may have run.
"""
import logging
import os

import requests

from core.action_result import ActionResult, done, not_run, unknown

logger = logging.getLogger(__name__)

MAX_CODE_CHARS = 8000
MAX_RESULT_CHARS = 2000
HTTP_TIMEOUT = 45
REJECTED_STATUSES = (400, 401, 404, 413)     # the runner answers these before it starts anything


def _flag(name: str) -> bool:
    return (os.environ.get(name, "").strip().lower() == "true"
            and bool(os.environ.get("SANDBOX_TOKEN", "").strip()))


def enabled() -> bool:
    return _flag("CODE_EXEC_ENABLED")


def shell_enabled() -> bool:
    return _flag("SHELL_EXEC_ENABLED")


def _never_connected(e: Exception) -> bool:
    """True when the error proves that no connection was made, so nothing was sent. The classes are matched by name: a refused
    connection and a failed name lookup are both a ConnectTimeoutError of the HTTP library, wrapped as the `reason`."""
    if e.__class__.__name__ == "ConnectTimeout":
        return True
    reason = getattr(e.args[0], "reason", None) if e.args else None
    return any(c.__name__ == "ConnectTimeoutError" for c in type(reason).__mro__)


def _execute(label: str, key: str, text: str, is_enabled) -> ActionResult:
    try:
        text = (text or "").strip()
        if not text:
            return not_run(f"{label}: refused (empty)", "refused_input")
        if len(text) > MAX_CODE_CHARS:
            return not_run(f"{label}: refused (too long)", "refused_input")
        if "\x00" in text:
            return not_run(f"{label}: refused (invalid characters)", "refused_input")
        if not is_enabled():
            return not_run(f"{label}: refused (not enabled)", "not_enabled")
        url = os.environ.get("SANDBOX_URL", "http://sandbox:8099").strip().rstrip("/")
        resp = requests.post(
            url + "/run", json={key: text},
            headers={"Authorization": "Bearer " + os.environ["SANDBOX_TOKEN"].strip()},
            timeout=HTTP_TIMEOUT, allow_redirects=False,
        )
        if resp.status_code == 429:
            return not_run(f"{label}: sandbox busy, try again", "sandbox_busy")
        if resp.status_code in REJECTED_STATUSES:
            logger.error("%s sandbox rejected the request: HTTP %s", label, resp.status_code)
            return not_run(f"{label}: not run, the sandbox rejected the request (HTTP {resp.status_code}); see server logs.",
                           "sandbox_rejected")
        if resp.status_code != 200:
            raise ValueError(f"HTTP {resp.status_code}")
        d = resp.json()
        if not isinstance(d, dict) or "exit_code" not in d:
            raise ValueError("the answer is not a run result")
        head = f"{label}: exit {d.get('exit_code')}"
        if d.get("timed_out"):
            head += " (timed out)"
        if d.get("oom"):
            head += " (out of memory)"
        parts = [head]
        if d.get("stdout"):
            parts.append(f"stdout:\n{d['stdout']}")
        if d.get("stderr"):
            parts.append(f"stderr:\n{d['stderr']}")
        return done("\n".join(parts)[:MAX_RESULT_CHARS])
    except Exception as e:
        logger.error("%s sandbox call failed: %s", label, e)
        if _never_connected(e):
            return not_run(f"{label}: not run, the sandbox could not be reached; see server logs.", "sandbox_unreachable")
        return unknown(f"{label}: failed; it may or may not have run. See server logs.", "outcome_unknown")


def run_code(code: str) -> ActionResult:
    return _execute("Code run", "code", code, enabled)


def run_shell(command: str) -> ActionResult:
    return _execute("Shell run", "shell", command, shell_enabled)
