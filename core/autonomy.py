"""
Autonomous Loop for RagLeap Core.
Single-tenant port of production's api/autonomy_engine.py — no
workspace_id, plain SQL instead of Django ORM, no multi-tenant channel
senders (uses this repo's own channels/*/router.py functions instead).

Modes:
  off  - owner-initiated only (default)
  semi - AI proposes an action, owner approves via a "YES <id>" / "NO <id>"
         reply, action executes only on approval
  full - AI executes directly, logs everything

Two independent allowlist gates - allowed actions, allowed channels - are
checked before mode even matters, so even in "full" mode nothing fires
outside what the owner explicitly permitted. This mirrors production's
safety design exactly; see RFC discussion #171 for the full scoping.

Safety note: "semi" is the strongly recommended default for anything
acting on sensitive data (health, financial, legal contexts) until
there is a real track record - the approval step is the actual safety
mechanism here, not a formality.

Sensitive-role enforcement: if a caller passes a `role` that's listed
in core.employees.defaults.SENSITIVE_DOMAIN_ROLES, execute_or_request()
forces that single call down to "semi" even when the owner's general
mode is "full" -- this is the actual enforcement of the guardrail
documented in defaults.py's SENSITIVE_DOMAIN_ROLES comment, which
previously existed only as a convention nothing in code checked. It
only ever forces full->semi, never semi/off->something looser, and
role is optional throughout (existing callers with no role context
keep working exactly as before).
"""
import hmac
import json
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional

from core import gate_budget, gate_registry, tool_rules
from core.action_result import ActionResult, result_for_storage
from core.employees._db import get_connection
from core.employees import learning as employee_learning

logger = logging.getLogger(__name__)


class SettingsUnreadable(Exception):
    """The autonomy settings could not be read. Only raised when the caller asked for strict reading."""


def get_autonomy_settings() -> Dict:
    """Get current autonomy config. Single-tenant: one row, created on first access. On a read error the safe default is returned
    (mode off, nothing allowed) and marked with "_unreadable": True, so that a caller that must not mistake the default for the
    real settings (the approval digest, see _settings_for_digest) can tell."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT mode, channels, actions, approval_channel, approval_target FROM autonomy_settings LIMIT 1"
        )
        row = cur.fetchone()
        if not row:
            cur.execute(
                "INSERT INTO autonomy_settings (mode, channels, actions, approval_channel, approval_target) "
                "VALUES ('off', '[]', '[]', 'telegram', '') "
                "RETURNING mode, channels, actions, approval_channel, approval_target"
            )
            row = cur.fetchone()
            conn.commit()
        cur.close()
        return {
            "mode": row[0],
            "channels": row[1] if isinstance(row[1], list) else json.loads(row[1] or "[]"),
            "actions": row[2] if isinstance(row[2], list) else json.loads(row[2] or "[]"),
            "approval_channel": row[3],
            "approval_target": row[4],
        }
    except Exception as e:
        logger.error(f"get_autonomy_settings error: {e}")
        return {"mode": "off", "channels": [], "actions": [], "approval_channel": "telegram", "approval_target": "", "_unreadable": True}
    finally:
        conn.close()


def _settings_for_digest() -> Dict:
    """The settings for the approval digest, read STRICTLY: if they cannot be read (the read failed, or fell back to the marked safe
    default) this raises SettingsUnreadable. A default read at proposal time and again at approval time would match itself and let
    the action through."""
    try:
        s = get_autonomy_settings()
    except Exception as e:
        raise SettingsUnreadable(str(e)) from e
    if s.get("_unreadable"):
        raise SettingsUnreadable("the autonomy settings fell back to the safe default")
    return s


def set_autonomy(mode: str, channels: Optional[List[str]] = None,
                  actions: Optional[List[str]] = None,
                  approval_channel: str = "telegram",
                  approval_target: str = "") -> bool:
    """Update autonomy settings (single-tenant: updates the one row)."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT id FROM autonomy_settings LIMIT 1")
        row = cur.fetchone()
        if row:
            cur.execute(
                "UPDATE autonomy_settings SET mode=%s, channels=%s, actions=%s, "
                "approval_channel=%s, approval_target=%s, updated_at=now() WHERE id=%s",
                (mode, json.dumps(channels or []), json.dumps(actions or []),
                 approval_channel, approval_target, row[0]),
            )
        else:
            cur.execute(
                "INSERT INTO autonomy_settings (mode, channels, actions, approval_channel, approval_target) "
                "VALUES (%s, %s, %s, %s, %s)",
                (mode, json.dumps(channels or []), json.dumps(actions or []),
                 approval_channel, approval_target),
            )
        conn.commit()
        cur.close()
        return True
    except Exception as e:
        logger.error(f"set_autonomy error: {e}")
        return False
    finally:
        conn.close()


def sha256_text(text: str) -> str:
    import hashlib
    return hashlib.sha256((text or "").encode("utf-8", "replace")).hexdigest()


def _audit_event(event: str, **fields) -> None:
    """Emit one structured audit log line (core/audit.emit). Never raises."""
    try:
        from core import audit
        audit.emit(event, **fields)
    except Exception:
        pass


_FAILED_SEND_RE = re.compile(r": failed$")


def result_failed(result) -> Optional[str]:
    """One reason code when the result of an action does not count as done, else None. An ActionResult (code and shell runs,
    page fetches, office files, file tools, MCP calls) says so itself, and its text is never read: it can hold program output, page
    text, file content or an MCP server's answer. For any other result the text is read, and only the failure forms that are known
    and fixed are recognised: the ': failed' ending of the notification, CRM and calendar senders, the generic send error, an
    unsupported channel, a notification with no owner target, and the 'ERROR' prefix. NOT covered: the free-text refusals of the
    owner's document delete; those stay reported as before until they return a typed result (CS-004 in the 2026-11-29 package). A
    result outside these forms is not proof that it worked."""
    if isinstance(result, ActionResult):
        return result.failure
    r = (str(result) if result is not None else "").strip()
    if r.startswith("ERROR"):
        return "action_error"
    if r == "Send error; see server logs.":
        return "send_error"
    if r.startswith("Unsupported channel"):
        return "unsupported_channel"
    if r.startswith("notify_owner skipped"):
        return "no_owner_target"
    if _FAILED_SEND_RE.search(r):
        return "send_failed"
    return None


def log_autonomous_action(action_type: str, channel: str, target: str,
                           content: str, result: str, approved: bool = True,
                           role: Optional[str] = None, decided_by: Optional[Dict] = None,
                           action_id: Optional[str] = None, run_id: Optional[str] = None) -> None:
    """Log an autonomous action. Table keeps unbounded history; callers
    wanting production's "last 200" behavior should query with LIMIT.
    role is optional and nullable -- older callers/rows keep working.
    decided_by is the person (or the owner's chat) who approved or rejected it, as
    {"name", "role", "kind", "user_id"}; an action that ran on its own has none."""
    _typed = result if isinstance(result, ActionResult) else None      # cutting the text below loses the type
    result = result_for_storage(action_type, result)
    _r = result or ""
    _why = result_failed(_r if _typed is None else _typed) if approved else None
    _outcome = "rejected" if not approved else ("error" if _why else "executed")
    _d = decided_by or {}
    _audit_event("action_" + _outcome, content=content, action_id=action_id, run_id=run_id, action_type=action_type,
                 channel=channel, target=target, role=role, outcome=_outcome, reason=_why,
                 effect=_typed.effect if _why and _typed is not None else None,
                 autonomous=bool(approved and not decided_by), approver=_d.get("name"),
                 approver_role=_d.get("role"), approver_kind=_d.get("kind"), result_sha256=sha256_text(_r))
    conn = get_connection()
    try:
        cur = conn.cursor()
        base = (action_type, channel, target, _log_content(channel, content)[:2000], result[:2000], approved, role)
        if decided_by:
            try:
                cur.execute(
                    "INSERT INTO autonomy_log (action_type, channel, target, content, result, approved, role, "
                    "decided_by, decided_by_role, decided_by_user, decided_kind) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    base + (str(decided_by.get("name") or "")[:120] or None, decided_by.get("role"),
                            decided_by.get("user_id"), decided_by.get("kind")),
                )
            except Exception as e:
                if e.__class__.__name__ != "UndefinedColumn":
                    raise
                conn.rollback()      # db/schema.sql is not applied yet: keep the entry, without the person
                decided_by = None
        if not decided_by:
            cur.execute(
                "INSERT INTO autonomy_log (action_type, channel, target, content, result, approved, role) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)", base)
        conn.commit()
        cur.close()
    except Exception as e:
        logger.warning(f"log_autonomous_action error: {e}")
    finally:
        conn.close()


def _send_via_channel(channel: str, target: str, content: str) -> str:
    """
    Dispatch an approved/full-mode action to this repo's own single-tenant
    channel senders. Returns a human-readable result string; never raises.
    """
    try:
        if channel == "whatsapp":
            from channels.whatsapp.router import send_whatsapp_message
            ok = send_whatsapp_message(target, content)
            return f"WhatsApp to {target}: {'sent' if ok else 'failed'}"
        elif channel == "telegram":
            from channels.telegram.router import send_telegram_message
            ok = send_telegram_message(target, content)
            return f"Telegram to {target}: {'sent' if ok else 'failed'}"
        elif channel == "discord":
            from channels.discord.router import send_discord_message
            ok = send_discord_message(target, content)
            return f"Discord to {target}: {'sent' if ok else 'failed'}"
        elif channel == "webhook":
            from core.action_senders import send_webhook
            ok = send_webhook(target, content)
            return f"Webhook '{target}': {'sent' if ok else 'failed'}"
        elif channel == "slack":
            from core.action_senders import send_slack
            ok = send_slack(target, content)
            return f"Slack '{target}': {'sent' if ok else 'failed'}"
        elif channel == "email":
            from core.action_senders import send_email
            ok = send_email(target, content)
            return f"Email to {target}: {'sent' if ok else 'failed'}"
        elif channel == "crm":
            from core.action_senders import send_crm_update
            ok = send_crm_update(target, content)
            return f"CRM record update: {'updated' if ok else 'failed'}"
        elif channel == "calendar":
            from core.action_senders import send_calendar_event
            ok = send_calendar_event(target, content)
            return f"Calendar event: {'scheduled' if ok else 'failed'}"
        elif channel == "task":
            from core import tasks as core_tasks
            title = (content.splitlines()[0] if content else "Untitled task")[:200]
            t = core_tasks.create_task(title=title, description=content, creator=target or "employee")
            return f"Task created: {t['id']}"
        elif channel == "notify_owner":
            # target is ignored on purpose: notify_owner always goes to the
            # configured owner, the same approval_channel/approval_target
            # request_approval() uses -- a model-supplied target is never
            # trusted for this, it would defeat the point of "notify owner".
            settings = get_autonomy_settings()
            owner_ch = settings["approval_channel"]
            owner_target = settings["approval_target"]
            if not owner_target:
                return "notify_owner skipped: no approval_target configured"
            return _send_via_channel(owner_ch, owner_target, content)
        elif channel == "mcp":
            from core.mcp_client import call_tool
            return call_tool(target, content)
        elif channel == "code":
            from core.code_exec import run_code
            return run_code(content)
        elif channel == "shell":
            from core.code_exec import run_shell
            return run_shell(content)
        elif channel == "office_file":
            from core.office_files import create_office_file
            return create_office_file(content)
        elif channel == "document_delete":
            from core.channel_documents import delete_document_action
            return delete_document_action(target, content)
        elif channel == "fetch":
            from core.page_fetch import fetch_page
            return fetch_page(target)
        elif channel == "files_list":
            from core.file_access import list_files
            return list_files(target, content)
        elif channel == "files_read":
            from core.file_access import read_file
            return read_file(target, content)
        elif channel == "files_preview":
            from core.file_access import preview_change
            return preview_change(target, content)
        elif channel == "files_write":
            from core.file_access import write_file
            return write_file(target, content)
        elif channel == "files_delete":
            from core.file_access import delete_file
            return delete_file(target, content)
        elif channel == "files_request":
            from core.file_access import access_request_text
            return access_request_text(target)
        else:
            return f"Unsupported channel for autonomous send: {channel} (voice has no discrete send - see RFC #171)"
    except Exception as e:
        logger.error(f"Autonomous send failed on {channel}: {e}")
        return "Send error; see server logs."


def _write_bundle(content: str):
    """The bound JSON of a write_file action as a dict, or None when content is not that."""
    try:
        d = json.loads(content)
    except Exception:
        return None
    return d if isinstance(d, dict) and isinstance(d.get("path"), str) and isinstance(d.get("new"), str) else None


def _approval_preview(channel: str, content: str, limit: int = 300) -> str:
    """What a person reads before approving. Normal channels: the start of the content. A file write: grant-less
    summary with path, what it replaces, lines changed, short hashes and the start of the real diff."""
    if channel == "document_delete":
        try:
            dd = json.loads(content)
            return "Delete document: %s (%d parts). This cannot be undone." % (str(dd.get("filename"))[:120], int(dd.get("chunks") or 0))
        except Exception:
            return content[:limit]
    if channel == "files_delete":
        dd = _delete_bundle(content)
        if dd is not None:
            head = ["Delete file: %s (it is moved to the trash, not erased; the owner can put it back)" % str(dd.get("path"))[:200],
                    "%s bytes, sha256 %s" % (int(dd.get("size") or 0), str(dd.get("sha"))[:16])]
            if dd.get("binary"):
                return "\n".join(head) + "\n(a binary file; its content is not shown)"
            return "\n".join(head) + "\n--- the start of the file ---\n" + str(dd.get("head") or "")[:300]
    d = _write_bundle(content) if channel == "files_write" else None
    if d is None:
        return content[:limit]
    base = str(d.get("base") or "-")
    kind = "replaces an existing file" if base != "-" else "creates a new file"
    head = [f"Write file: {str(d.get('path'))[:200]} ({kind})",
            f"{int(d.get('added') or 0)} lines added, {int(d.get('removed') or 0)} removed",
            f"old sha256 {base[:16]}, new sha256 {str(d.get('new'))[:16]}",
            "--- the change (diff, start) ---"]
    return "\n".join(head) + "\n" + str(d.get("diff") or "")[:800]


def _log_content(channel: str, content: str) -> str:
    """What the action log and the learning store keep. File previews keep only their path; writes keep path and hashes."""
    if channel == "files_preview":
        return (content or "").split("\n", 1)[0]
    if channel == "files_delete":
        dd = _delete_bundle(content)
        if dd is not None:
            return f"delete_file {str(dd.get('path'))[:200]} sha={str(dd.get('sha'))[:16]}"
    d = _write_bundle(content) if channel == "files_write" else None
    if d is None:
        return content
    return f"write_file {str(d.get('path'))[:200]} base={str(d.get('base'))[:16]} new={str(d.get('new'))[:16]}"


def _bind_file_write(target: str, content: str):
    """Bind a proposed write to the real preview. content is the path on line 1 and the whole new text after it.
    Returns (bound JSON string, None) or (None, why not). The runner is only asked for a read-only preview."""
    from core import file_access
    first, _, text = (content or "").partition("\n")
    prev, why = file_access.preview_raw(target, first.strip(), text)
    if prev is None:
        return None, f"write_file refused: {why}"
    if prev.get("identical"):
        return None, "write_file: the new text is identical to the file, nothing to change"
    bound = {"path": first.strip(), "base": prev.get("old_sha256") or "-", "new": prev["new_sha256"], "text": text,
             "exists": bool(prev.get("exists")), "added": int(prev.get("added") or 0), "removed": int(prev.get("removed") or 0),
             "diff": str(prev.get("diff") or "")}
    return json.dumps(bound), None


def _delete_bundle(content: str):
    """The bound JSON of a delete_file action as a dict, or None when content is not that."""
    try:
        d = json.loads(content)
    except Exception:
        return None
    return d if isinstance(d, dict) and isinstance(d.get("path"), str) and isinstance(d.get("sha"), str) else None


def _bind_file_delete(target: str, content: str):
    """Bind a proposed delete to what the runner reports about the file now (read-only). content is the path.
    Returns (bound JSON string, None) or (None, why not)."""
    from core import file_access
    path = (content or "").strip()
    st, why = file_access.stat_raw(target, path)
    if st is None:
        return None, f"delete_file refused: {why}"
    bound = {"path": path, "sha": st["sha256"], "size": int(st["size"]), "binary": bool(st.get("binary")),
             "head": "" if st.get("binary") else str(st.get("head") or "")[:300]}
    return json.dumps(bound), None


def list_pending(limit: int = 50) -> List[Dict]:
    """Actions waiting for owner approval (semi mode), newest first, with full content."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT action_id, action_type, channel, target, content, subject, role, created_at, action_hash "
            "FROM autonomy_pending ORDER BY created_at DESC LIMIT %s",
            (max(1, min(int(limit), 200)),),
        )
        rows = cur.fetchall()
        cur.close()
    finally:
        conn.close()
    keys = ("action_id", "action_type", "channel", "target", "content", "subject", "role", "created_at", "action_hash")
    out = []
    for r in rows:
        d = dict(zip(keys, r))
        d["action_hash"] = d.get("action_hash")
        d["ref"] = (d["action_hash"] or "")[:12] or None
        if d["created_at"] is not None:
            d["created_at"] = d["created_at"].isoformat()
        d["display"] = _approval_preview(d["channel"], d["content"], limit=10**6)
        out.append(d)
    return out


def _pending_exists(action_id: str) -> bool:
    """Exact lookup by id. The old check looked only inside the newest 200 rows, so an older pending action could not be
    rejected (for example by cancelling its run) and stayed approvable (CS-001 / LAB-15 in the 2026-11-29 package)."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM autonomy_pending WHERE action_id = %s", (action_id,))
        found = cur.fetchone() is not None
        cur.close()
    finally:
        conn.close()
    return found


def resolve_pending(action_id: str, approve: bool, decided_by: Optional[Dict] = None, action_hash: Optional[str] = None) -> Optional[str]:
    """
    Approve or reject one pending action through the SAME path as an owner chat
    reply ("YES/NO <id>"), so execution, logging and learning are identical.
    Returns the reply text, or None if no such pending action exists.
    """
    action_id = (action_id or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{8}", action_id):
        return None
    if not _pending_exists(action_id):
        return None
    if action_hash is not None and not re.fullmatch(r"[0-9a-fA-F]{12,64}", str(action_hash).strip()):
        return f"Action {action_id} was not run: the reference must be 12 to 64 hex characters (the Ref shown with the action)."
    return process_approval_response(f"{'YES' if approve else 'NO'} {action_id}", decided_by=decided_by, expected_hash=action_hash)


def record_cancel_rejection(action_id, action_type, channel, target, content, role, decided_by=None, run_id=None) -> None:
    """Log a pending action that was removed because its run was cancelled, as an owner rejection is logged."""
    log_autonomous_action(action_type, channel, target, content, "REJECTED by owner", approved=False, role=role,
                          decided_by=decided_by, action_id=action_id, run_id=run_id)
    employee_learning.learn_from_owner_approval(action_type, _log_content(channel, content), "REJECTED by owner",
                                                approved=False)


def _run_was_cancelled(cur, action_id: str) -> bool:
    """True when the run that waits for this action was cancelled."""
    cur.execute("SELECT 1 FROM agent_runs WHERE pending_action_id = %s AND (cancel_requested OR status = 'cancelled')",
                (action_id,))
    return cur.fetchone() is not None


def record_cancel_overlap(run_id, action_id, action_type=None, outcome="unknown", tenant_id=None) -> bool:
    """Record, exactly once, that an approved action ran on a run that was cancelled (#2339).

    Both sides of the race call this: the execution path after the outcome is known, and the cancel path when it finds
    the action already claimed (its pending row gone, so #2265 could not remove it). The audit stream has no unique
    key, so the gate is a conditional state change: one UPDATE flips agent_runs.cancel_overlap_action_id to this
    action, scoped to the run and its tenant, and only the caller whose update flips it (rowcount 1) emits
    action_executed_on_cancelled_run. The marker lives on the run row because the pending row is deleted at claim
    time, before the action runs; it holds the last recorded action, so a later action of the same run can still be
    recorded, while a retried resolve or a double cancel of the same action cannot emit twice. tenant_id comes from
    the run row server-side when the caller does not pass the one it read from that row; a caller naming another
    tenant flips nothing. Ids, type and outcome only: no content, result body or approver. The audit line is a log
    write and cannot join the marker transaction, so it is emitted right after the commit. Never raises; True when
    this call emitted the event."""
    if not run_id or not action_id:
        return False
    if outcome not in ("executed", "error", "unknown"):
        outcome = "unknown"
    try:
        conn = get_connection()
        try:
            if getattr(conn, "autocommit", False) is True:
                conn.autocommit = False
            cur = conn.cursor()
            if tenant_id is None:
                cur.execute("SELECT tenant_id FROM agent_runs WHERE id = %s", (str(run_id),))
                row = cur.fetchone()
                if row is None:
                    conn.rollback()
                    cur.close()
                    return False
                tenant_id = row[0]
            cur.execute(
                "UPDATE agent_runs SET cancel_overlap_action_id = %s "
                "WHERE id = %s AND tenant_id = %s AND cancel_overlap_action_id IS DISTINCT FROM %s",
                (action_id, str(run_id), tenant_id, action_id),
            )
            won = cur.rowcount == 1
            conn.commit()
            cur.close()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Could not record the cancel overlap for action %s on run %s (%s); "
                       "is db/schema.sql applied?", action_id, run_id, type(e).__name__)
        return False
    if won:
        _audit_event("action_executed_on_cancelled_run", run_id=str(run_id), action_id=action_id,
                     action_type=action_type, outcome=outcome, tenant_id=tenant_id)
    return won


def _mark_action_disposition(run_id, action_id, effect) -> None:
    """Remember how a run's pending action finally ended, on the run row (#2339 review).

    The pending row is deleted for every ending -- executed, not_run, rejected, expired and refused alike -- so its
    absence cannot tell the cancel path whether anything ran. This disposition can. Written before the agent loop is
    notified and before the execution side re-reads the run, so a cancel that lands after either still sees it.
    Never raises."""
    if not run_id or not action_id:
        return
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("UPDATE agent_runs SET last_resolved_action_id = %s, last_resolved_effect = %s WHERE id = %s",
                        (action_id, effect, str(run_id)))
            conn.commit()
            cur.close()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Could not mark the disposition of action %s on run %s (%s); is db/schema.sql applied?",
                       action_id, run_id, type(e).__name__)


def record_overlap_from_cancel(run_id, action_id) -> bool:
    """Cancel side of #2339: record the overlap only when the action's recorded disposition proves it ran.

    A missing pending row is not proof: it also disappears when the action was rejected, expired, refused or
    refused by a limit (not_run), and none of those may be reported as executed. When no disposition is recorded
    yet the action is still in flight; the execution side records the overlap after the outcome is known, because
    the cancel flag is already set by then. Never raises; True when this call emitted the event."""
    if not run_id or not action_id:
        return False
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT last_resolved_action_id, last_resolved_effect, tenant_id FROM agent_runs WHERE id = %s",
                        (str(run_id),))
            row = cur.fetchone()
            cur.close()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Could not read the disposition of action %s on run %s (%s); is db/schema.sql applied?",
                       action_id, run_id, type(e).__name__)
        return False
    if not row or row[0] != action_id or row[1] not in ("done", "error", "unknown"):
        return False
    outcome = {"done": "executed", "error": "error", "unknown": "unknown"}[row[1]]
    return record_cancel_overlap(run_id, action_id, outcome=outcome, tenant_id=row[2])


def _record_overlap_if_cancelled(run_id, action_id, action_type, result) -> None:
    """Execution side of #2339: after an approved action's outcome is known, re-read the run (by the id captured at
    claim time, before a cancel could clear the pending pointer); if it was cancelled while the action was in
    flight, try to record the overlap. The final outcome also stays on action_executed / action_error. A not_run
    result (for example a call-limit refusal) ran nothing, so it records no overlap at all."""
    if not run_id:
        return
    if isinstance(result, ActionResult) and result.effect == "not_run":
        return
    try:
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT cancel_requested, status, tenant_id FROM agent_runs WHERE id = %s", (str(run_id),))
            row = cur.fetchone()
            cur.close()
        finally:
            conn.close()
    except Exception as e:
        logger.warning("Could not re-read run %s after action %s (%s); a cancel overlap may be unrecorded",
                       run_id, action_id, type(e).__name__)
        return
    if not row or not (row[0] or row[1] == "cancelled"):
        return
    if isinstance(result, ActionResult) and result.effect == "unknown":
        outcome = "unknown"
    elif result_failed(result):
        outcome = "error"
    else:
        outcome = "executed"
    record_cancel_overlap(run_id, action_id, action_type=action_type, outcome=outcome, tenant_id=row[2])


def _decision_instructions(action_id: str) -> str:
    """
    How the owner answers an approval request. APPROVAL_REPLIES=off (for deployments whose app
    cannot receive chat replies, such as a localhost-only install) points to the approval inbox
    instead of telling the owner to reply.
    """
    import os
    if os.environ.get("APPROVAL_REPLIES", "").strip().lower() == "off":
        return (
            "Replies here are not connected to the server. Approve or reject in the approval inbox:\n"
            f"POST /autonomy/pending/{action_id}/approve\n"
            f"POST /autonomy/pending/{action_id}/reject\n"
            "(GET /autonomy/pending lists everything waiting)"
        )
    return f'Reply "YES {action_id}" to approve\nReply "NO {action_id}" to reject'


def action_hash(action_id, action_type, channel, target, content, subject, role) -> str:
    """SHA-256 of the canonical form of an action: id, type, channel, target, content, subject and role. Changing even one
    character of any of them changes the hash (P1-A)."""
    import hashlib

    def s(v):
        return "" if v is None else str(v)
    body = json.dumps({"v": 1, "id": s(action_id), "type": s(action_type), "channel": s(channel), "target": s(target),
                       "content": s(content), "subject": s(subject), "role": None if role is None else str(role)},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8", "surrogatepass")).hexdigest()


def _canonical_env_role_list(var: str) -> List[str]:
    """Canonical sorted, lowercased, deduplicated role list from an env override."""
    return sorted({x.strip().lower() for x in os.environ.get(var, "").split(",") if x.strip()})


def policy_digest(settings: Optional[Dict] = None) -> str:
    """SHA-256 of the autonomy settings an approval is given under: mode, allowed actions, allowed channels, the approval chat,
    the approval expiry hours (an approval's window must not be widened after the fact), and ONLY the two sensitive-role
    environment overrides (SENSITIVE_ROLES_EXTRA and SENSITIVE_ROLES_REVIEWED_SAFE). The built-in SENSITIVE_DOMAIN_ROLES list
    and custom roles stored in the database are NOT part of this digest, and neither is the capability registry's generation
    (which joins when the gate uses the registry in Phase 1). Digest version 3 means approvals already pending at deploy time
    are refused once (policy_changed). The settings are read STRICTLY (_settings_for_digest): if they cannot be read this
    raises SettingsUnreadable instead of using the safe default."""
    import hashlib
    s = settings if settings is not None else _settings_for_digest()
    body = json.dumps({"v": 3, "mode": s.get("mode"), "actions": sorted(str(a) for a in (s.get("actions") or [])),
                       "channels": sorted(str(c) for c in (s.get("channels") or [])),
                       "approval_channel": s.get("approval_channel"), "approval_target": s.get("approval_target"),
                       "expiry_hours": _approval_expiry_hours(),
                       "sensitive_roles_extra": _canonical_env_role_list("SENSITIVE_ROLES_EXTRA"),
                       "sensitive_roles_reviewed_safe": _canonical_env_role_list("SENSITIVE_ROLES_REVIEWED_SAFE")},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8", "surrogatepass")).hexdigest()


def approval_policy(action_type: str, target: str, settings_digest: Optional[str] = None) -> str:
    """The one digest an approval is given under: the settings, where this action goes and the tool's declared rules."""
    from core import approval_context        # lazy: it imports the senders
    return approval_context.digest(settings_digest or policy_digest(), action_type, target)


def mismatch_cause(action_id: str, action_type: str, target: str, stored_policy: Optional[str],
                   stored_sig: Optional[str] = None) -> Dict:
    """For the audit record of a "policy_changed" refusal: were the tool's declared rules the only thing that moved?

    The pending row's rules_hash column is deliberately NOT signed; do not add a signature and do not drop it as untrusted.
    It is believed only when the policy digest recomposed from it (same function, same canonical input as at the proposal)
    equals the approval's policy_hash, which the signature covers when a signing key is configured. A rewritten column cannot
    recompose it. Anything else is reported as not isolated: settings, destination and rules are not guessed at.
    `binding` says how much the answer is worth: "signed" (verify_approval checked the signature over the policy digest before
    it could report policy_changed) or "hash_only" (no signature: only as strong as the database). Never raises."""
    binding = "signed" if stored_sig else "hash_only"
    try:
        from core import approval_context
        conn = get_connection()
        try:
            cur = conn.cursor()
            cur.execute("SELECT rules_hash FROM autonomy_pending WHERE action_id = %s", (action_id,))
            row = cur.fetchone()
            cur.close()
        finally:
            conn.close()
        recorded = row[0] if row else None
        current = gate_registry.rules_hash(action_type)
        if recorded and recorded != current and stored_policy and \
                approval_context.digest(policy_digest(), action_type, target, rules=recorded) == stored_policy:
            return {"cause": "tool_rules_changed", "recorded_rules": recorded, "current_rules": current, "binding": binding}
    except Exception as e:
        logger.warning("The cause of a changed policy could not be checked (%s)", type(e).__name__)
    return {"cause": "not_isolated", "binding": binding}


def _approval_mac(key: bytes, key_id, action_id, ahash, policy, child_run_id=None) -> str:
    import hashlib
    msg = "|".join(("approval2", str(key_id), str(action_id), str(ahash), str(policy)))
    if child_run_id is not None:
        # A different domain prevents stripping the suffix to get an ordinary approval.
        msg = "child-approval1|" + str(uuid.UUID(child_run_id)) + "|" + msg
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).hexdigest()


def _approval_mac_v1(key: bytes, key_id, action_id, ahash) -> str:
    """The signature format of v0.13.10 and v0.13.11 (no settings digest). Used ONLY to tell an honest old row from a tampered one
    when reporting a refusal; a row signed this way is never run."""
    import hashlib
    msg = "|".join(("approval1", str(key_id), str(action_id), str(ahash)))
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).hexdigest()


def approval_binding(action_id, action_type, channel, target, content, subject, role, policy: Optional[str] = None,
                     *, child_run_id=None):
    """(hash, signature) stored with a proposed action; the signature covers the hash AND the policy digest. The signature is
    "<key id>:<hmac>", or None when no signing key is configured (then only the hash is stored, which catches a changed
    field but not a rewritten hash). New child approvals require a key and append
    the signed run UUID to the signature. The owner's action reference is unchanged."""
    h = action_hash(action_id, action_type, channel, target, content, subject, role)
    policy = policy or approval_policy(action_type, target)
    key_id, keys = _signing_keys()
    if key_id is None:
        if child_run_id is not None:
            raise ValueError("A delegated approval needs a signing key")
        return h, None
    mac = _approval_mac(keys[key_id], key_id, action_id, h, policy, child_run_id)
    suffix = f":{child_run_id}" if child_run_id is not None else ""
    return h, f"{key_id}:{mac}{suffix}"


def _approval_parts(signature):
    """Split the stored signature. Its fields are untrusted until verify_approval succeeds."""
    kid, _, signed = str(signature or "").partition(":")
    mac, sep, child = signed.partition(":")
    return kid, mac, child if sep else None


def verify_approval(action_id, action_type, channel, target, content, subject, role, stored_hash, stored_sig,
                    stored_policy=None, current_policy=None):
    """(ok, reason): does the exact action about to run still match what was proposed, under the policy it was approved
    under? A row without a hash or without a policy digest (made before the binding existed, or written by hand) is refused,
    never run. The reason tells an honest old row from a tampered one ONLY where a signature exists to prove it: a signature with
    no hash is tamper; a row from v0.13.10 or v0.13.11 shows its old valid signature. A row with neither hash nor signature (a
    pre-hash row, or one whose hash AND signature were blanked) cannot be told apart: it is reported as old and still refused.
    Fails closed on any error."""
    try:
        if not stored_hash:
            return False, ("tampered_hash_missing" if stored_sig else "unbound_refused")
        if not stored_policy:
            if not hmac.compare_digest(action_hash(action_id, action_type, channel, target, content, subject, role), str(stored_hash)):
                return False, "hash_mismatch"
            if stored_sig:
                kid, _, mac = str(stored_sig).partition(":")
                old_key = _signing_keys()[1].get(kid)
                if old_key is None:
                    return False, "unknown_key"
                if not hmac.compare_digest(_approval_mac_v1(old_key, kid, action_id, str(stored_hash)), mac):
                    return False, "bad_signature"
            return False, "unbound_policy_refused"      # an honest row from v0.13.10 or v0.13.11 (or hash-only, with no key then)
        if not hmac.compare_digest(action_hash(action_id, action_type, channel, target, content, subject, role), str(stored_hash)):
            return False, "hash_mismatch"
        key_id, keys = _signing_keys()
        if stored_sig:
            kid, mac, child_id = _approval_parts(stored_sig)
            key = keys.get(kid)
            if key is None:
                return False, "unknown_key"
            if child_id is not None:
                try:
                    if str(uuid.UUID(child_id)) != child_id:
                        return False, "bad_signature"
                except ValueError:
                    return False, "bad_signature"
            expected = _approval_mac(key, kid, action_id, str(stored_hash), str(stored_policy), child_id)
            if not hmac.compare_digest(expected, mac):
                return False, "bad_signature"
            ok_reason = "ok"
        elif key_id is not None:
            return False, "signature_missing"      # a key is configured now: an unsigned row could be a downgrade
        else:
            ok_reason = "ok_hash_only"
        now = current_policy if current_policy is not None else approval_policy(action_type, target)
        if not hmac.compare_digest(str(now), str(stored_policy)):
            return False, "policy_changed"          # the autonomy settings are not the ones it was approved under
        return True, ok_reason
    except SettingsUnreadable:
        logger.error("Autonomy settings could not be read: the approved action was not run.")
        return False, "settings_unreadable"
    except Exception as e:
        logger.warning("Approval check failed, refusing: %s", e)
        return False, "check_failed"


_REFUSAL_TEXT = {
    "run_cancelled": "the run that asked for it was cancelled",
    "child_not_waiting_yet": "the child has not finished saving its approval request",
    "child_unavailable": "the original child is no longer available for this action",
    "child_wait_mismatch": "the child is not waiting for this action",
    "hash_mismatch": "it does not match what was proposed",
    "policy_changed": "your autonomy settings changed, or where it goes or the rules of the tool, after it was proposed",
    "unbound_refused": "it was created before approvals were bound to the exact action",
    "tampered_hash_missing": "its stored record was altered: the signature is there but the hash is gone",
    "settings_unreadable": "the autonomy settings could not be read just now",
    "unbound_policy_refused": "it was created before approvals were bound to your autonomy settings",
}

# Refusal reasons caused by a transient local failure (e.g. DB/settings read outage)
# rather than a tampered, expired, or policy-drifted row. For these, the pending row
# is rolled back and retained so the owner can retry once the outage clears.
_TRANSIENT_REFUSAL_REASONS = frozenset({"settings_unreadable", "check_failed", "child_not_waiting_yet"})


def _check_approval_child(cur, child_id, action_id, fields):
    """Recheck the signed start and the live wait before the pending row is consumed."""
    from core import agent_loop, subagents
    run = agent_loop.lock_child_for_approval(cur, child_id)
    if not run or run.get("cancel_requested") or run["role"] != fields.get("role"):
        return False, "child_unavailable"
    # A fast reply can arrive between request_approval and the loop saving its wait.
    if run["status"] == "running" and not run.get("pending_action_id"):
        return False, "child_not_waiting_yet"
    if run["status"] != "waiting_approval" or run["pending_action_id"] != action_id:
        return False, "child_wait_mismatch"
    tools = subagents.resolved_tools(run)
    ok, reason = check_spawn_record(run, tools)
    if not ok:
        return False, reason
    if fields["action_type"] not in tools:
        return False, "child_tool_unavailable"
    return True, "ok"


def _execute_approved(action_id: str, fields: Dict, stored_hash, stored_sig, stored_policy=None, *, before_send=None,
                      claim_cursor=None):
    """THE last step before an approved action runs: recompute the hash of the exact fields about to be executed and compare
    it with the one the owner approved, and check that the autonomy settings are still the ones it was approved under.
    Optional before_send hook runs only after verification passes and right before _send_via_channel (e.g. to DELETE/commit
    the pending row and release its FOR UPDATE lock before outbound I/O).
    Returns (True, result) or (False, reason); on False nothing was sent."""
    ok, why = verify_approval(action_id, fields.get("action_type"), fields.get("channel"), fields.get("target"), fields.get("content"),
                              fields.get("subject"), fields.get("role"), stored_hash, stored_sig, stored_policy)
    child_id = _approval_parts(stored_sig)[2] if ok else None
    if child_id:
        if claim_cursor is None or before_send is None:
            return False, "check_failed"
        ok, why = _check_approval_child(claim_cursor, child_id, action_id, fields)
    if ok and claim_cursor is not None and _run_was_cancelled(claim_cursor, action_id):
        ok, why = False, "run_cancelled"
    budget_run = gate_budget.run_of(claim_cursor, action_id) if ok and claim_cursor is not None else None
    if not ok:
        _audit_event("approval_mismatch", action_id=action_id, action_type=fields.get("action_type"), channel=fields.get("channel"),
                     child_run_id=child_id, reason=why,
                     **(mismatch_cause(action_id, fields.get("action_type"), fields.get("target"), stored_policy, stored_sig)
                        if why == "policy_changed" else {}))
        return False, why
    if before_send is not None:
        before_send()
    # Emit only after a successful claim. No response can grant permission.
    if child_id:
        trace = dict(action_id=action_id, child_run_id=child_id, attempt_id=str(uuid.uuid4()),
                     action_hash=stored_hash, policy_hash=stored_policy)
        _audit_event("child_dispatch_intent", **trace)
    try:
        with gate_budget.for_run(budget_run):
            result = gate_budget.counted(
                fields["action_type"], lambda: _send_via_channel(fields["channel"], fields["target"], fields["content"]),
                lambda why: _audit_event("action_budget_refused", reason=why, action_type=fields["action_type"],
                                         channel=fields["channel"], role=fields.get("role"), action_id=action_id))
    except Exception:
        if child_id:
            _audit_event("child_adapter_outcome", **trace, observation="unknown", reason="adapter_exception")
        raise
    if child_id:
        reason = result_failed(result)
        observation = "failure_reported" if reason else ("returned" if result else "unknown")
        _audit_event("child_adapter_outcome", **trace, observation=observation, reason=reason,
                     result_sha256=sha256_text(str(result)) if result else None)
    return True, result


def request_approval(action_type: str, channel: str, target: str,
                      content: str, action_id: str, role: Optional[str] = None, ref: Optional[str] = None) -> bool:
    """
    Send an approval request to the owner over the configured approval
    channel. Uses the same channel senders as _send_via_channel - approval
    requests themselves are just messages. role is shown to the owner
    when present so they know which AI Employee is asking.
    """
    settings = get_autonomy_settings()
    approval_ch = settings["approval_channel"]
    approval_target = settings["approval_target"]
    if not approval_target:
        logger.warning("No approval_target configured - cannot send approval request")
        return False

    role_line = f"Role: {role}\n" if role else ""
    ref_line = f"Ref: {str(ref)[:12]}\n" if ref else ""
    msg = (
        f"Approval Request\n\n"
        f"Action: {action_type}\n"
        f"{role_line}"
        f"Channel: {channel}\n"
        f"Target: {target}\n"
        f"{ref_line}\n"
        f"Message preview:\n{_approval_preview(channel, content)}\n\n"
        f"{_decision_instructions(action_id)}"
    )
    result = _send_via_channel(approval_ch, approval_target, msg)
    return "sent" in result


# File tools: the label (action_type) and the effect channel must always travel together.
_FILE_CHANNEL_FOR_ACTION = tool_rules.FILE_CHANNEL_FOR_ACTION
_FORCED_ACTION_TYPES = tuple(_FILE_CHANNEL_FOR_ACTION)
_FORCED_CHANNELS = tuple(_FILE_CHANNEL_FOR_ACTION.values())
# Owner commands that always need approval too (#737). They are not agent tools: no planner tool and no TOOL_HANDLERS entry
# exist for them, so only the owner's own chat command can propose one (tests/test_channel_documents.py checks that).
_OWNER_COMMAND_CHANNEL_FOR_ACTION = tool_rules.OWNER_COMMAND_CHANNEL_FOR_ACTION
_ALWAYS_ASK_ACTIONS = tool_rules.ALWAYS_ASK_ACTIONS      # core/tool_rules.py is the one source
_ALWAYS_ASK_CHANNELS = tool_rules.ALWAYS_ASK_CHANNELS


def file_pair_error(action_type: str, channel: str) -> Optional[str]:
    """Why this (action_type, channel) pair is refused, or None. A file label needs its own file channel and a
    file channel needs its own label, so a harmless label cannot carry a file effect past forced approval."""
    want = _FILE_CHANNEL_FOR_ACTION.get(action_type) or _OWNER_COMMAND_CHANNEL_FOR_ACTION.get(action_type)
    if want is not None and channel != want:
        return f"action_type {action_type} must use channel {want}"
    if want is None and channel in _ALWAYS_ASK_CHANNELS:
        return f"channel {channel} needs its own file action_type"
    return None


def _role_is_sensitive(role) -> bool:
    from core.employees.sensitivity import is_sensitive_role
    return bool(role) and bool(is_sensitive_role(role))


def _live_chain_sensitive(run: Dict) -> bool:
    """True when a run above this one is a sensitive role, read from the run table each time. A missing, unreadable, looping
    or very long chain counts as sensitive."""
    try:
        from core import agent_loop
        seen, current = set(), run
        for _ in range(8):
            pid = current.get("parent_id")
            if not pid:
                return False
            if pid in seen:
                return True
            seen.add(pid)
            parent = agent_loop.get_run(pid)
            # A missing parent is refused HERE on purpose. Do not fold this into the check below or rely on the exception
            # handler: without this line current=None would raise and still fail closed, but only by accident.
            if parent is None:
                return True
            if _role_is_sensitive(parent.get("role")):
                return True
            current = parent
        return True
    except Exception as e:
        logger.warning("Sub-agent inheritance check failed, forcing approval: %s", e)
        return True


def inherited_force_semi(run: Dict) -> bool:
    """True when a run that another run started must have EVERY action approved because a run above it is a sensitive role.

    A child's own role does not matter here: the model picks it, and picking a different role must not lift a rule the
    parent is under. The answer is the recorded flag (written once, in the append-only start record, when the child started)
    OR the live parent chain, so pruning or editing the chain can only raise the restriction. A child with no start record at
    all counts as forced. Runs without a parent never touch the database."""
    if not (run or {}).get("parent_id"):
        return False
    try:
        from core import agent_loop
        rec = agent_loop.get_start_record(run.get("id")) if run.get("id") else None
        recorded = rec is None or rec.get("forced") is True
    except Exception as e:
        logger.warning("Sub-agent start record unreadable, forcing approval: %s", e)
        recorded = True
    return recorded or _live_chain_sensitive(run)


def _key_id(raw: str) -> str:
    import hashlib
    return hashlib.sha256(b"ragleap-spawn-key-id|" + raw.encode("utf-8")).hexdigest()[:12]


def _derive(raw: str) -> bytes:
    import hashlib
    return hashlib.sha256(b"ragleap-spawn-record-v1|" + raw.encode("utf-8")).digest()


def _signing_keys():
    """(id of the current key or None, {key id: key} for the current and the previous keys).

    The current key is SPAWN_SIGNING_KEY, else ADDON_ENCRYPTION_KEY. SPAWN_SIGNING_KEY_PREVIOUS may list older keys (comma
    separated) whose records still verify during a rotation. A key id is a short hash and never reveals the key."""
    cur = (os.environ.get("SPAWN_SIGNING_KEY") or os.environ.get("ADDON_ENCRYPTION_KEY") or "").strip()
    prev = [p.strip() for p in (os.environ.get("SPAWN_SIGNING_KEY_PREVIOUS") or "").split(",") if p.strip()]
    keys = {_key_id(r): _derive(r) for r in prev}
    if cur:
        keys[_key_id(cur)] = _derive(cur)
    return (_key_id(cur) if cur else None), keys


# Tool name -> the function that does the work (P1-F). The dispatcher (_send_via_channel) chooses a function by the channel string;
# this table is the second statement of the same fact, and tests/test_start_record.py parses the dispatcher and fails if the two
# ever disagree (and if a tool or an operation has no entry).
TOOL_HANDLERS = {
    "send_webhook": "core.action_senders:send_webhook",
    "send_slack": "core.action_senders:send_slack",
    "send_email": "core.action_senders:send_email",
    "update_crm_record": "core.action_senders:send_crm_update",
    "schedule_event": "core.action_senders:send_calendar_event",
    "create_task": "core.tasks:create_task",
    "notify_owner": "core.autonomy:_send_via_channel",
    "mcp_call": "core.mcp_client:call_tool",
    "run_code": "core.code_exec:run_code",
    "run_shell": "core.code_exec:run_shell",
    "create_office_file": "core.office_files:create_office_file",
    "fetch_page": "core.page_fetch:fetch_page",
    "list_files": "core.file_access:list_files",
    "read_file": "core.file_access:read_file",
    "preview_change": "core.file_access:preview_change",
    "write_file": "core.file_access:write_file",
    "delete_file": "core.file_access:delete_file",
    "request_access": "core.file_access:access_request_text",
    "delegate": "core.subagents:run_delegation",
}


def _handler_identity(name) -> str:
    """module:qualname of the function that currently does the work for a tool, read from the live function object (so a
    function that was replaced by a wrapper or by another one changes it). "unresolved..." when it cannot be found."""
    spec = TOOL_HANDLERS.get(str(name))
    if not spec:
        return "unresolved"
    try:
        import importlib
        mod, _, fn = spec.partition(":")
        f = getattr(importlib.import_module(mod), fn)
        return f"{f.__module__}:{f.__qualname__}"
    except Exception:
        return "unresolved:" + spec


def unresolved_tools(tools) -> list:
    """Names of tools whose handler cannot be identified. A child with such a tool is not started (fails closed)."""
    return sorted(str(k) for k in (tools or {}) if _handler_identity(k).startswith("unresolved"))


_KNOWN_EFFECTS = frozenset({"read", "write", "external_send", "execute"})    # the enum of the capability schema (a test compares them)


def undeclared_effects(tools) -> list:
    """Names of tools that have no declared effect class (or one the gate does not know). A child with such a tool is not started and
    a run with one is refused at verification: a digest over an invented class would bind nothing. It asks tools_digest itself, so
    the single place that reads the declarations (and the one allowed import of the connector host, pinned by a test) stays one."""
    bad = []
    for name in sorted(str(k) for k in (tools or {})):
        try:
            tools_digest({name: ""})
        except (KeyError, ValueError):
            bad.append(name)
    return bad


def tools_digest(tools) -> str:
    """SHA-256 of what a run could DO: for every tool its name, the module:qualname of the function behind it and its declared
    effect class, sorted by name, with a version tag. Descriptions are not part of it on purpose (they embed the owner's own
    configuration). An empty list has a real digest like any other; refusing a run with no tools is a separate, explicit check
    (reason no_tools when starting, empty_tool_list when verifying). A tool with no declared effect (KeyError) or an unknown class (ValueError) raises here on purpose: the
    callers refuse it first (undeclared_effects), so no digest is ever made over an invented class."""
    import hashlib
    from core.connector_host.policy import BUILTIN_EFFECT
    entries = []
    for n in sorted(str(k) for k in (tools or {})):
        effect = BUILTIN_EFFECT[n]                       # KeyError: no declared effect
        if effect not in _KNOWN_EFFECTS:
            raise ValueError(f"unknown effect class {effect!r} for tool {n!r}")
        entries.append({"name": n, "handler": _handler_identity(n), "effect": effect})
    return hashlib.sha256(json.dumps({"v": 2, "tools": entries}, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def task_digest(role, query) -> str:
    """SHA-256 of a child's role and instruction text exactly as stored in its run row (P1-F): what the parent handed it."""
    import hashlib
    body = json.dumps({"v": 1, "role": "" if role is None else str(role), "query": "" if query is None else str(query)},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8", "surrogatepass")).hexdigest()


def _spawn_mac(key: bytes, key_id, spawn_id, run_id, parent_id, role, depth, forced, tools_hash, task_hash, tainted,
               rules_hash=None) -> str:
    # key_id is in the message on purpose even though a wrong key id already fails today (the key lookup and the key itself
    # differ). It binds a record to the key it names, so a later change that lets two ids share a key cannot let a record be
    # re-labelled. tests/test_subagents.py proves it directly; do not drop it as redundant.
    import hashlib
    import hmac
    # tools_hash binds what the child could do, task_hash what it was told, tainted the taint it started with (spawn4).
    msg = "|".join(("spawn4", str(key_id), str(spawn_id), str(run_id), str(parent_id), str(role), str(int(depth)), "1" if forced else "0",
                    str(tools_hash), str(task_hash), "1" if tainted else "0"))
    if rules_hash:                  # spawn5 also binds the rule set; a record without it keeps the spawn4 message
        msg = "spawn5" + msg[len("spawn4"):] + "|" + str(rules_hash)
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).hexdigest()


def current_rules_digest() -> Optional[str]:
    """The digest of the built-in rule set, or None when it cannot be read. For the record only: it never refuses anything."""
    try:
        return gate_registry.ruleset_digest()
    except Exception as e:
        logger.error("The rule set digest could not be computed (%s)", type(e).__name__)
        return None


def note_rules_change(run: Dict) -> None:
    """Called when a child goes on after waiting. When the rule set is not the one in its start record, or the record is older
    and holds none, one audit event says so. The child carries on: each action is still judged by the live rules. Never raises."""
    try:
        from core import agent_loop
        recorded = (agent_loop.get_start_record(run.get("id")) or {}).get("rules_hash")
        current = current_rules_digest()
        if not recorded or recorded != current:
            _audit_event("subagent_rules_at_resume", run_id=run.get("id"), parent_run=run.get("parent_id"),
                         recorded_rules=recorded, current_rules=current)
    except Exception as e:
        logger.warning("The rules of a resumed sub-agent could not be noted (%s)", type(e).__name__)


def spawn_record(spawn_id, run_id, parent_id, role, depth, forced, tools_hash, task_hash, tainted) -> Optional[Dict]:
    """The signed start record of a child, written once with its run (the table is append-only). None when it cannot be made."""
    key_id, keys = _signing_keys()
    if key_id is None or not spawn_id or not run_id or not parent_id or not tools_hash or not task_hash:
        return None
    rules = current_rules_digest()
    return {"rules_hash": rules, "spawn_id": spawn_id, "run_id": run_id, "parent_id": parent_id, "role": role, "depth": int(depth), "forced": bool(forced),
            "tools_hash": tools_hash, "task_hash": task_hash, "tainted": bool(tainted), "key_id": key_id,
            "sig": _spawn_mac(keys[key_id], key_id, spawn_id, run_id, parent_id, role, depth, forced, tools_hash, task_hash, tainted, rules)}


def check_spawn_record(run: Dict, tools=None):
    """(ok, reason). ok only when the run has a start record in the append-only table; its parent, role and depth are the live
    row's; the tool list the run is about to use (`tools`, else subagents.resolved_tools) is not empty and has the recorded
    digest; the role and instruction text in the row hash to the recorded digest; the run's taint is not lower than the taint it
    started with; and the key is still configured (current or previous) and the signature matches. The reason names the first
    failing check (no_run, no_record, field_mismatch, empty_tool_list, old_record_format, unknown_tool_handler, undeclared_effect, tools_changed, task_changed,
    taint_lowered, unknown_key, bad_signature, check_failed) so the audit says what really happened."""
    try:
        import hmac
        from core import agent_loop
        run = run or {}
        rid = run.get("id")
        if not rid or not run.get("parent_id"):
            return False, "no_run"
        rec = agent_loop.get_start_record(rid)
        if rec is None:
            return False, "no_record"
        if (str(rec["run_id"]), str(rec["parent_id"]), rec.get("role"), int(rec["depth"])) != \
                (str(rid), str(run["parent_id"]), run.get("role"), int(run.get("depth") or 0)):
            return False, "field_mismatch"
        if tools is None:
            from core import subagents
            tools = subagents.resolved_tools(run)
        if not tools:
            return False, "empty_tool_list"
        recorded_tools, recorded_task = rec.get("tools_hash"), rec.get("task_hash")
        if not recorded_tools or not recorded_task or rec.get("tainted") is None:
            return False, "old_record_format"        # a record written before spawn4
        if unresolved_tools(tools):
            return False, "unknown_tool_handler"      # a handler that no longer resolves is its own cause, not a changed list
        if undeclared_effects(tools):
            return False, "undeclared_effect"
        if not hmac.compare_digest(str(tools_digest(tools)), str(recorded_tools)):
            return False, "tools_changed"
        if not hmac.compare_digest(str(task_digest(run.get("role"), run.get("query"))), str(recorded_task)):
            return False, "task_changed"
        if rec["tainted"] and not run.get("tainted"):
            return False, "taint_lowered"            # a child may become more tainted while it runs, never less than it started
        key = _signing_keys()[1].get(rec["key_id"])
        if key is None:
            return False, "unknown_key"
        # The recorded digests equal the recomputed ones here (the compares above refused otherwise), so signing over either gives
        # the same MAC: a mutation that swaps them is equivalent, not a test gap.
        want = _spawn_mac(key, rec["key_id"], rec["spawn_id"], rec["run_id"], rec["parent_id"], rec.get("role"), rec["depth"], rec["forced"],
                          recorded_tools, recorded_task, rec["tainted"], rec.get("rules_hash"))
        if not hmac.compare_digest(want, str(rec["sig"])):
            return False, "bad_signature"
        return True, "ok"
    except Exception:
        return False, "check_failed"


def verify_spawn_record(run: Dict, tools=None) -> bool:
    """True only when check_spawn_record says ok."""
    return check_spawn_record(run, tools)[0]


def _grant_mac(key: bytes, key_id, spawn_id, parent_id, target, forced) -> str:
    import hashlib
    import hmac
    msg = "|".join(("grant1", str(key_id), str(spawn_id), str(parent_id or ""), str(target), "1" if forced else "0"))
    return hmac.new(key, msg.encode("utf-8", "surrogatepass"), hashlib.sha256).hexdigest()


def spawn_grant(spawn_id, parent_id, target, forced) -> Optional[str]:
    """The proof that authorize_spawn said yes: 'key_id:mac' over the spawn id, the parent, the target role and the forced-approval
    flag. run_delegation checks it, so a made-up decision dict is a failed check and not a started child (a forged
    {"allowed": True} has no valid grant). None when no signing key is configured. LIMIT: it is evidence against a forged or
    altered decision, not against code that runs in this process and can call authorize_spawn itself or read the key; the
    boundary scan and the tripwire tests remain the control for that."""
    key_id, keys = _signing_keys()
    if key_id is None or not spawn_id:
        return None
    return f"{key_id}:{_grant_mac(keys[key_id], key_id, spawn_id, parent_id, target, forced)}"


def check_spawn_grant(auth, parent: Dict, target: str):
    """(ok, reason) for the decision a caller hands to run_delegation. Reasons, one per cause: no_grant (missing or not a decision),
    unknown_key (the key that signed it is no longer configured), bad_grant (the signature does not match this spawn, parent, target
    and forced flag), grant_check_failed (the check itself raised)."""
    try:
        import hmac
        if not isinstance(auth, dict) or auth.get("allowed") is not True or not auth.get("spawn_id") or not auth.get("grant"):
            return False, "no_grant"
        kid, _, mac = str(auth["grant"]).partition(":")
        key = _signing_keys()[1].get(kid)
        if key is None:
            return False, "unknown_key"
        want = _grant_mac(key, kid, auth["spawn_id"], (parent or {}).get("id"), target, bool(auth.get("force_approval")))
        return (True, "ok") if hmac.compare_digest(want, mac) else (False, "bad_grant")
    except Exception as e:
        logger.warning("Spawn grant check failed, refusing: %s", e)
        return False, "grant_check_failed"


def authorize_spawn(parent: Dict, target_role: str) -> Dict:
    """THE decision to start a sub-agent (Phase 0, P0-H). execute_delegation (below) starts a child only after this said yes.

    Checks the owner's switch, the depth, the number of children, and tells whether the child will be forced to ask for
    approval for every action (a sensitive role at or above the parent). Every decision is audited. Fails closed."""
    allowed, reason, force, spawn_id = False, "check_failed", True, None
    try:
        import uuid
        from core import subagents
        parent = parent or {}
        if not subagents.enabled():
            reason = "sub_agents_off"
        elif int(parent.get("depth") or 0) >= subagents.MAX_DEPTH:
            reason = "depth_limit"
        elif parent.get("id") and subagents._count_children(parent["id"]) >= subagents.max_children():
            reason = "child_limit"
        elif _signing_keys()[0] is None:
            reason = "no_signing_key"                 # a start record cannot be signed, so no child starts
        else:
            allowed, reason, spawn_id = True, "ok", str(uuid.uuid4())
        force = _role_is_sensitive(parent.get("role")) or inherited_force_semi(parent)
    except Exception as e:
        allowed, reason, force, spawn_id = False, "check_failed", True, None
        logger.warning("Sub-agent authorization failed, refusing: %s", e)
    grant = None
    if allowed:                                          # the grant is made BEFORE the audit, so the audit never says "authorized" for a refusal
        try:
            grant = spawn_grant(spawn_id, (parent or {}).get("id"), str(target_role), force)
        except Exception as e:
            logger.warning("Sub-agent grant could not be made, refusing: %s", e)
        if grant is None:
            allowed, reason, spawn_id = False, "grant_unavailable", None
    from core import subagents as _sub
    _audit_event("subagent_authorized" if allowed else "subagent_denied", parent_run=str((parent or {}).get("id")),
                 role=str(target_role), reason=reason, force_approval=force, spawn_id=spawn_id, decided=reason not in _sub.UNDECIDED)
    return {"allowed": allowed, "reason": reason, "force_approval": force, "spawn_id": spawn_id if allowed else None, "grant": grant}


def execute_delegation(parent: Dict, plan: Dict, service, role: Optional[str]) -> Optional[Dict]:
    """THE ONE way a sub-agent is started (P1-C). The agent loop calls this and nothing else; it asks authorize_spawn and only
    on a yes hands over to subagents.run_delegation (the boundary scan and a tripwire test pin both facts).

    There is no separate owner prompt for the spawn itself: a spawn has no effect on the outside world, and every action a
    child takes goes through execute_or_request on its own (modes, taint, sensitive roles, forced approval). Returns None when
    the parent should go on, or an outcome dict when it must stop."""
    from core import agent_loop, subagents
    if agent_loop._cancelled(parent):
        return agent_loop._finish(parent, None, role, "cancelled", "Stopped: cancelled by the owner.")
    target = str((plan or {}).get("target", "")).strip()
    task = str((plan or {}).get("content", "")).strip()
    try:
        plan_ok = bool(task) and len(task) <= subagents.TASK_CAP and target in subagents._active_roles()
    except Exception as e:                                    # fail closed WITH a reason: the parent finishes, it does not just raise
        logger.warning("Sub-agent plan check failed, refusing: %s", e)
        subagents._emit("subagent_denied", parent_run=str(parent.get("id")), role=target, reason="plan_check_failed", decided=False)
        return agent_loop._finish(parent, None, role, "failed", "Stopped: the sub-agent plan could not be checked (reason: plan_check_failed).")
    if not plan_ok:
        return agent_loop._finish(parent, service, role, "done", "The proposed sub-agent task was not allowed.")
    auth = authorize_spawn(parent, target)                   # the decision; nothing below runs without its yes
    if not auth["allowed"]:
        if auth["reason"] in subagents.UNDECIDED:            # the gate could not decide: a FAILED parent, never one that reads like a refusal
            return agent_loop._finish(parent, None, role, "failed", f"Stopped: the gate could not decide whether the sub-agent may start (reason: {auth['reason']}).")
        if auth["reason"] == "child_limit":                  # the same text and reason code as the budget path in run_delegation
            return agent_loop._finish(parent, service, role, "done", subagents._refusal_text("child_limit", {"max_children": subagents.max_children()}))
        return agent_loop._finish(parent, service, role, "done", "The proposed sub-agent task was not allowed.")
    return subagents.run_delegation(parent, service, role, target, task, auth)


def execute_or_request(action_type: str, channel: str, target: str,
                        content: str, execute_fn: Optional[Callable] = None,
                        subject: str = "", role: Optional[str] = None,
                        force_semi: bool = False, *, child_run_id: Optional[str] = None,
                        run_id: Optional[str] = None) -> Dict:
    """
    Core autonomy dispatcher.
    - off mode: skip
    - allowlist gates (actions, channels) checked before mode matters
    - full mode: execute directly (via execute_fn if given, else the
      default channel sender), log
    - semi mode: store pending, request approval, wait for owner reply

    role (optional): when provided and present in
    core.employees.defaults.SENSITIVE_DOMAIN_ROLES, this single call is
    forced from "full" down to "semi" regardless of the owner's general
    autonomy mode -- the actual enforcement of the guardrail documented
    in defaults.py. Only ever tightens (full->semi), never loosens.

    Returns: {"status": "executed"|"pending_approval"|"skipped"|"error", ...}
    """
    run_id = run_id or child_run_id     # the run this action belongs to, for the audit events (#2339)
    settings = get_autonomy_settings()
    mode = settings["mode"]
    actions = settings["actions"]
    channels = settings["channels"]

    bad_pair = file_pair_error(action_type, channel)
    if bad_pair:
        _audit_event("action_skipped", content=content, reason="action_type and channel do not match", action_type=action_type, channel=channel, role=role, run_id=run_id)
        return {"status": "error", "result": bad_pair}

    if mode == "off":
        _audit_event("action_skipped", content=content, reason="autonomy off", action_type=action_type, channel=channel, role=role, run_id=run_id)
        return {"status": "skipped", "result": "autonomy off"}

    if actions and action_type not in actions:
        _audit_event("action_skipped", content=content, reason="action not allowed", action_type=action_type, channel=channel, role=role, run_id=run_id)
        return {"status": "skipped", "result": f"{action_type} not in allowed actions"}

    if channels and channel not in channels:
        _audit_event("action_skipped", content=content, reason="channel not allowed", action_type=action_type, channel=channel, role=role, run_id=run_id)
        return {"status": "skipped", "result": f"{channel} not in allowed channels"}

    if channel == "files_write":
        # Bind the write to the real preview first (read-only). A refused or identical preview creates nothing.
        content, why = _bind_file_write(target, content)
        if content is None:
            _audit_event("action_skipped", content=why, reason="write not possible", action_type=action_type, channel=channel, role=role, run_id=run_id)
            return {"status": "skipped", "result": why}

    if channel == "files_delete":
        # Bind the delete to the real file (read-only stat). A missing or refused file creates nothing.
        content, why = _bind_file_delete(target, content)
        if content is None:
            _audit_event("action_skipped", content=why, reason="delete not possible", action_type=action_type, channel=channel, role=role, run_id=run_id)
            return {"status": "skipped", "result": why}

    if mode == "full" and (force_semi or action_type in _ALWAYS_ASK_ACTIONS or channel in _ALWAYS_ASK_CHANNELS):
        # caller (e.g. a run that has read untrusted web/MCP content) requires approval for this call
        logger.info(f"force_semi: {action_type} forced full->semi")
        _audit_event("action_forced_approval", content=content, reason="untrusted input, request_access, write_file or delete_file", action_type=action_type, channel=channel, role=role)
        mode = "semi"

    if mode == "full" and gate_registry.asks_owner(action_type):
        # the sealed registry can only make the gate stricter (core/gate_registry.py)
        _audit_event("action_forced_approval", content=content, reason="the declared rules of the tool ask for approval", action_type=action_type, channel=channel, role=role)
        mode = "semi"

    if mode == "full" and role:
        try:
            from core.employees.sensitivity import is_sensitive_role
            if is_sensitive_role(role):
                logger.info(
                    f"Sensitive-domain role '{role}' forced full->semi for "
                    f"action_type={action_type} (SENSITIVE_DOMAIN_ROLES guardrail)"
                )
                mode = "semi"
        except Exception as e:
            logger.warning(
                f"SENSITIVE_DOMAIN_ROLES check failed for role '{role}' "
                f"(failing closed: degrading full->semi for action_type={action_type}): {e}"
            )
            _audit_event(
                "action_forced_approval",
                content=content,
                reason="sensitive_role_check_failed",
                action_type=action_type,
                channel=channel,
                role=role,
            )
            mode = "semi"

    if mode == "full":
        try:
            result = gate_budget.counted(
                action_type, execute_fn or (lambda: _send_via_channel(channel, target, content)),
                lambda why: _audit_event("action_budget_refused", reason=why, action_type=action_type, channel=channel, role=role))
            log_autonomous_action(action_type, channel, target, content, result if isinstance(result, str) else str(result),
                                  approved=True, role=role, run_id=run_id)
            why = result_failed(result)
            if why:
                failed = {"status": "error", "reason": why, "result": result}
                if isinstance(result, ActionResult):
                    failed["effect"] = result.effect
                return failed
            return {"status": "executed", "result": result}
        except Exception as e:
            log_autonomous_action(action_type, channel, target, content, f"ERROR: {e}", approved=True, role=role, run_id=run_id)
            logger.error(f"Autonomous action {action_type} failed: {e}")
            return {"status": "error", "result": "action failed; see server logs"}

    elif mode == "semi":
        subject = subject or ""
        stored, ahash = None, None
        try:
            pdigest = approval_policy(action_type, target)   # what this approval is given under
            rules = gate_registry.rules_hash(action_type)    # kept to name the cause of a later mismatch (mismatch_cause)
        except Exception as e:
            why = "settings_unreadable" if isinstance(e, SettingsUnreadable) else "rules_unreadable"
            what = "the autonomy settings" if why == "settings_unreadable" else "the rules of this tool"
            logger.error("%s could not be read (%s): no action was proposed and no approval message was sent.", what, type(e).__name__)
            _audit_event("action_not_stored", action_type=action_type, channel=channel, target=target, role=role, reason=why)
            return {"status": "error", "result": "%s could not be read; nothing was proposed or sent" % what}
        conn = get_connection()
        try:
            cur = conn.cursor()
            for _ in range(6):                      # a clash on the short id draws a new id; the prompt is only sent for a stored action
                candidate = str(uuid.uuid4())[:8].upper()
                h, sig = approval_binding(candidate, action_type, channel, target, content, subject, role, policy=pdigest,
                                          child_run_id=child_run_id)
                cur.execute(
                    "INSERT INTO autonomy_pending (action_id, action_type, channel, target, content, subject, role, action_hash, action_sig, "
                    "policy_hash, rules_hash) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (tenant_id, action_id) DO NOTHING RETURNING action_id",
                    (candidate, action_type, channel, target, content, subject, role, h, sig, pdigest, rules),
                )
                if cur.fetchone():
                    stored, ahash = candidate, h
                    break
            conn.commit()
            cur.close()
        except Exception as e:
            stored, ahash = None, None
            logger.warning(f"failed to store pending action: {e}")
        finally:
            conn.close()
        if not stored:
            _audit_event("action_not_stored", action_type=action_type, channel=channel, target=target, role=role)
            return {"status": "error", "result": "could not store the action for approval; nothing was sent"}
        action_id = stored
        try:
            from core import approval_context
            where = approval_context.log_line(action_type, target)
            if where:
                _audit_event("action_destination", action_type=action_type, channel=channel, role=role, reason=where)
        except Exception as e:                  # the record must not break the request
            logger.warning("The destination of %s was not logged (%s)", action_id, type(e).__name__)

        _audit_event("action_proposed", content=content, action_id=action_id, run_id=run_id, action_type=action_type, channel=channel, target=target, role=role,
                     action_hash=ahash, child_run_id=child_run_id)
        sent = request_approval(action_type, channel, target, content, action_id, role=role, ref=ahash)
        return {"status": "pending_approval", "action_id": action_id, "approval_sent": sent}

    return {"status": "skipped", "result": "unknown mode"}


def _notify_agent_loop(action_id: str, approved: bool, result: str, action_type: str) -> None:
    """Let a waiting agent-loop run (if this pending action belongs to one) resume or end."""
    try:
        from core import agent_loop
        agent_loop.on_resolved(action_id, approved, result, action_type)
    except Exception as e:
        logger.warning(f"agent loop notification failed (non-fatal): {e}")


def _approval_expiry_hours() -> int:
    """How long a pending action may wait for an answer. APPROVAL_EXPIRY_HOURS, default 168 (7 days); 0 turns it off."""
    try:
        h = int(os.environ.get("APPROVAL_EXPIRY_HOURS", "168"))
    except ValueError:
        h = 168
    return h if h > 0 else 876000


def process_approval_response(message: str, decided_by: Optional[Dict] = None, expected_hash: Optional[str] = None) -> Optional[str]:
    """
    Process an owner reply of the form "YES ABC123" or "NO ABC123".
    Returns a human-readable reply, or None if the message isn't an
    approval response at all (caller should fall through to normal chat).
    """
    msg = message.strip().upper()
    m = re.match(r"^(YES|NO)\s+([A-Z0-9]{8})$", msg)
    if not m:
        return None

    approved = m.group(1) == "YES"
    action_id = m.group(2)

    eh = (expected_hash or "").strip().lower() or None
    conn = None
    cur = None
    closed = False
    claimed = False

    def _close_db():
        nonlocal closed
        if closed:
            return
        closed = True
        try:
            if cur is not None:
                cur.close()
        finally:
            if conn is not None:
                conn.close()

    def _rollback_and_close():
        if not closed:
            try:
                if conn is not None and hasattr(conn, "rollback"):
                    try:
                        conn.rollback()
                    except Exception:
                        pass
            finally:
                _close_db()

    def _claim_and_release():
        nonlocal claimed
        if not claimed:
            cur.execute("DELETE FROM autonomy_pending WHERE action_id = %s", (action_id,))
            # The run that waits on this action is not abandoned while its approved effect runs: the claim is the moment its own clock
            # restarts (same transaction), so "no pending row" together with "old save" cannot mean "being resolved" (P1-H, #1601 review).
            cur.execute("UPDATE agent_runs SET updated_at = now() WHERE pending_action_id = %s AND status = 'waiting_approval'", (action_id,))
            conn.commit()
            claimed = True
        _close_db()

    try:
        conn = get_connection()
        if getattr(conn, "autocommit", False) is True:
            conn.autocommit = False
        cur = conn.cursor()
        # Lock the pending row with SELECT ... FOR UPDATE without deleting yet. Verification runs
        # while the lock is held; the row is only deleted (releasing the lock) right before sending,
        # on reject/expiry, or on a permanent integrity refusal. Transient local failures roll back
        # so the row stays pending for retry.
        cur.execute(
            "SELECT action_type, channel, target, content, subject, role, "
            "(created_at < now() - make_interval(hours => %s)), action_hash, action_sig, policy_hash "
            "FROM autonomy_pending WHERE action_id = %s FOR UPDATE",
            (_approval_expiry_hours(), action_id),
        )
        row = cur.fetchone()
        if not row:
            _rollback_and_close()
            if eh:
                return f"Action {action_id} was not run: not found, already processed, or the reference does not match."
            return f"Action {action_id} not found or already processed."

        action_type, channel, target, content, subject, role, expired, ahash, asig, apol = row
        # Take the run id now, while the pending row is locked: a cancel can clear the run's
        # pending pointer before the outcome is known, and the audit events still have to join to the run (#2339).
        cur.execute("SELECT id FROM agent_runs WHERE pending_action_id = %s LIMIT 1", (action_id,))
        _run_row = cur.fetchone()
        run_id = str(_run_row[0]) if _run_row else None
        if eh is not None:
            stored = (ahash or "").lower()
            if not stored or len(stored) < len(eh) or not hmac.compare_digest(stored[:len(eh)].encode("utf-8"), eh.encode("utf-8")):
                _rollback_and_close()
                return f"Action {action_id} was not run: not found, already processed, or the reference does not match."

        if not approved:
            _claim_and_release()
            _mark_action_disposition(run_id, action_id, "rejected")
            log_autonomous_action(action_type, channel, target, content, "REJECTED by owner", approved=False, role=role,
                                  decided_by=decided_by, action_id=action_id, run_id=run_id)
            employee_learning.learn_from_owner_approval(
                action_type, _log_content(channel, content), "REJECTED by owner", approved=False
            )
            _notify_agent_loop(action_id, False, "", action_type)
            return f"Action {action_id} rejected and cancelled."

        if expired:
            _claim_and_release()
            _mark_action_disposition(run_id, action_id, "expired")
            # An old request is not a current decision: the situation may have changed since it was asked.
            log_autonomous_action(action_type, channel, target, content, "EXPIRED: not run", approved=False, role=role,
                                  decided_by=decided_by, action_id=action_id, run_id=run_id)
            _notify_agent_loop(action_id, False, "", action_type)
            return (f"Action {action_id} expired (it waited longer than {_approval_expiry_hours()} hours) and was not run. "
                    "Ask for it again if you still want it.")

        fields = {
            "action_type": action_type,
            "channel": channel,
            "target": target,
            "content": content,
            "subject": subject,
            "role": role,
        }
        try:
            ran, result = _execute_approved(
                action_id,
                fields,
                ahash,
                asig,
                apol,
                before_send=_claim_and_release,
                claim_cursor=cur,
            )
        except Exception:
            if claimed:
                # The send was claimed and may have gone out before it raised, so its outcome is unknown:
                # record that disposition, and the cancel overlap when a cancel landed while it ran (#2339).
                _mark_action_disposition(run_id, action_id, "unknown")
                _record_overlap_if_cancelled(run_id, action_id, action_type,
                                             ActionResult("send raised", "outcome_unknown", "unknown"))
            raise
        if not ran:
            text = _REFUSAL_TEXT.get(result, "its integrity check failed")
            if result in _TRANSIENT_REFUSAL_REASONS:
                _rollback_and_close()
                log_autonomous_action(action_type, channel, target, content, f"REFUSED: {text} ({result})",
                                      approved=False, role=role, decided_by=decided_by, action_id=action_id, run_id=run_id)
                # Intentionally do NOT call _notify_agent_loop here: the pending row was rolled back
                # and kept active for owner retry once the transient outage clears, so notifying the
                # agent loop as rejected would prematurely terminate/unblock the waiting run.
                return f"Action {action_id} was NOT run: {text} ({result}). The request is still pending; retry once the issue is resolved."
            _claim_and_release()
            _mark_action_disposition(run_id, action_id, "refused")
            log_autonomous_action(action_type, channel, target, content, f"REFUSED: {text} ({result})",
                                  approved=False, role=role, decided_by=decided_by, action_id=action_id, run_id=run_id)
            _notify_agent_loop(action_id, False, "", action_type)
            return f"Action {action_id} was NOT run: {text} ({result}). Ask for it again."

        if not claimed:
            _claim_and_release()
    except Exception as e:
        logger.error(f"process_approval_response lookup error: {e}", exc_info=True)
        _rollback_and_close()
        return "Error processing approval; see server logs."
    finally:
        _close_db()

    _effect = result.effect if isinstance(result, ActionResult) else ("error" if result_failed(result) else "done")
    _mark_action_disposition(run_id, action_id, _effect)
    _record_overlap_if_cancelled(run_id, action_id, action_type, result)
    log_autonomous_action(action_type, channel, target, content, result, approved=True, role=role,
                          decided_by=decided_by, action_id=action_id, run_id=run_id)
    employee_learning.learn_from_owner_approval(
        action_type, _log_content(channel, content), result, approved=True
    )
    _notify_agent_loop(action_id, True, result, action_type)
    why = result_failed(result)
    effect = getattr(result, "effect", None)
    if effect == "not_run":
        return f"Action {action_id} was approved, but it was NOT run ({why}).\n{result}"
    if effect == "unknown":
        return (f"Action {action_id} was approved, but its outcome is unknown ({why}): it may have run. "
                f"Check before you ask for it again.\n{result}")
    if why:
        return f"Action {action_id} was approved, but it did NOT go through ({why}).\n{result}"
    return f"Action {action_id} approved and executed.\n{result}"


def _norm_sender(channel: str, value) -> str:
    """Comparable form of a sender id: whatsapp numbers lose the prefix, spaces, dashes and plus."""
    v = str(value if value is not None else "").strip()
    if channel == "whatsapp":
        v = v.replace("whatsapp:", "").replace(" ", "").replace("-", "").lstrip("+")
    return v.lower()


def is_owner_sender(channel: str, sender) -> bool:
    """True only when `sender` on `channel` is the owner configured as approval_channel /
    approval_target. Fails closed: no configured target, a different channel, or any error
    means False."""
    try:
        settings = get_autonomy_settings()
        target = _norm_sender(settings.get("approval_channel"), settings.get("approval_target"))
        if not target or settings.get("approval_channel") != channel:
            return False
        return hmac.compare_digest(_norm_sender(channel, sender).encode("utf-8"), target.encode("utf-8"))
    except Exception as e:
        logger.warning(f"Owner check failed (treating sender as not the owner): {e}")
        return False


def _linked_approver(channel: str, sender) -> Optional[Dict]:
    """A person whose chat is linked (core/users.py) and who may approve actions (operator or higher), else None.
    Fails closed: any error means nobody."""
    try:
        from core import permissions, users
        person = users.resolve_channel(channel, sender)
        if person and permissions.allows(person["role"], "operator"):
            return {"name": person["name"], "role": person["role"], "kind": "channel", "user_id": person["user_id"]}
    except Exception as e:
        logger.warning(f"Linked-chat check failed (treating sender as unknown): {e}")
    return None


def process_approval_from(channel: str, sender, message: str, private: bool = True, actor=None) -> Optional[str]:
    """Like process_approval_response, but only honours the reply when it comes from the
    configured owner or a person whose chat is linked and who may approve. Anyone else gets None (the message
    falls through to normal chat), so a
    stranger cannot approve or reject actions, or learn whether an action id exists."""
    # An approval counts only from a one-to-one conversation. In a group chat or a server channel the id
    # that arrives is the group's, so anyone in it would count as the owner (F-CORE-006). When the caller
    # also knows the person who wrote the message, that person must be the conversation's owner id.
    if not private or (actor is not None and _norm_sender(channel, actor) != _norm_sender(channel, sender)):
        if re.match(r"^\s*(YES|NO)\s+[A-Za-z0-9]{8}\s*$", message or "", re.IGNORECASE):
            logger.warning(f"Approval-style message on {channel} ignored: approvals are accepted only in a private chat")
        return None
    if not is_owner_sender(channel, sender):
        person = _linked_approver(channel, sender)
        if person is not None:
            return process_approval_response(message, decided_by=person)
        if re.match(r"^\s*(YES|NO)\s+[A-Za-z0-9]{8}\s*$", message or "", re.IGNORECASE):
            logger.warning(f"Approval-style message from a non-owner sender on {channel} ignored")
        return None
    return process_approval_response(message, decided_by={
        "name": f"the owner's {channel} chat", "role": "owner", "kind": "channel", "user_id": None})


def generate_autonomy_daily_report() -> str:
    """Generate a report of today's autonomous actions from autonomy_log."""
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT action_type, result FROM autonomy_log WHERE created_at >= CURRENT_DATE"
        )
        rows = cur.fetchall()
        cur.close()
    except Exception as e:
        logger.error(f"Autonomy report generation failed: {e}")
        return "Report generation error; see server logs."
    finally:
        conn.close()

    if not rows:
        return "Autonomy Report - No autonomous actions today."

    by_type: Dict[str, int] = {}
    failed = 0
    for action_type, result in rows:
        by_type[action_type] = by_type.get(action_type, 0) + 1
        if "ERROR" in str(result):
            failed += 1

    lines = [f"Autonomy Report - {datetime.now(timezone.utc).date().isoformat()}", ""]
    lines.append(f"Total actions: {len(rows)}")
    for t, count in by_type.items():
        lines.append(f"  - {t}: {count}")
    if failed:
        lines.append(f"\n{failed} failed actions - check logs")

    return "\n".join(lines)


def generate_rejection_pattern_report(min_days: int = 0) -> str:
    """
    Real, honest aggregation of owner rejections from autonomy_log -
    grouped by (action_type, channel, role), all-time (not just today,
    since generate_autonomy_daily_report() already covers today and
    rejections are rare enough that a daily window would almost always
    be empty). This is a report for a human to read, NOT a decision
    engine - it does not suggest or apply any config change itself.

    See suggest_autonomy_changes() below for why automated suggestions
    aren't built yet, and what real signal is needed before they can be.
    """
    conn = get_connection()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT action_type, channel, role FROM autonomy_log WHERE approved = false"
        )
        rows = cur.fetchall()
        cur.close()
    except Exception as e:
        logger.error(f"Rejection pattern report failed: {e}")
        return "Rejection pattern report error; see server logs."
    finally:
        conn.close()

    if not rows:
        return "Rejection Pattern Report - No rejections recorded yet."

    by_group: Dict[tuple, int] = {}
    for action_type, channel, role in rows:
        key = (action_type, channel, role or "(no role)")
        by_group[key] = by_group.get(key, 0) + 1

    lines = ["Rejection Pattern Report", "", f"Total rejections: {len(rows)}", ""]
    for (action_type, channel, role), count in sorted(by_group.items(), key=lambda kv: -kv[1]):
        lines.append(f"  - {action_type} via {channel} (role: {role}): {count} rejection(s)")

    return "\n".join(lines)


MIN_REJECTIONS_FOR_PATTERN_SUGGESTIONS = int(
    os.environ.get("MIN_REJECTIONS_FOR_PATTERN_SUGGESTIONS", "25")
)


def suggest_autonomy_changes() -> None:
    """
    Deliberately NOT implemented yet - this is the real, honest reason
    why, not a placeholder to quietly fill in later:

    Turning generate_rejection_pattern_report()'s raw counts into an
    actual suggestion ("action X via channel Y gets rejected often,
    consider removing it from your actions allowlist") requires a
    threshold for what counts as a real pattern versus noise. That
    threshold can only be chosen responsibly against real rejection
    volume - picking one now, with 1 total row in autonomy_log and 0
    real rejections at the time this was written, would mean guessing
    at a number with nothing to calibrate it against. A wrong threshold
    here is actively harmful: too low and it suggests locking down
    actions based on one or two unlucky misfires; too high and it never
    fires at all, giving false confidence that "no patterns" means
    "no problem."

    Before implementing this for real:
    1. Check actual volume: SELECT COUNT(*) FROM autonomy_log WHERE
       approved = false;
    2. Once MIN_REJECTIONS_FOR_PATTERN_SUGGESTIONS (default 25, override
       via env) real rejections exist, look at generate_rejection_pattern_
       report()'s actual output and choose a real per-group threshold
       informed by what real rejection clustering looks like - not a
       number invented in the abstract.
    3. This function should keep returning suggestions only (never apply
       a config change automatically) - the owner reviews and acts, same
       as every other autonomy decision in this codebase.
    """
    raise NotImplementedError(
        "Pattern-based suggestions need real rejection volume to "
        "calibrate against (see this function's docstring for why, and "
        "the exact query to check current volume). "
        "generate_rejection_pattern_report() is available now and shows "
        "the real, unfiltered counts - use that directly until this is "
        "implemented for real."
    )
