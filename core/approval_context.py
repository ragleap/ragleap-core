"""What else an approval is given under, besides the owner's settings: WHERE this action goes and the declared rules of its
tool. The approval stores one digest over the settings and this; if any of them differs when the action is about to run, it
is refused and has to be proposed again. Only a digest is stored. The log gets the host name and a short fingerprint, never a
full address: a webhook path is a credential."""
import hashlib
import json
from typing import Optional
import os
from urllib.parse import urlsplit

from core import action_senders, gate_registry


def _env(*names) -> list:
    return [os.environ.get(n, "").strip() for n in names]


def destination(action_type: str, target: str):
    """(values that identify where the action goes, a host name safe to log). The recipient or target itself is already part
    of the action's own hash; this is what the settings behind it point to."""
    if action_type == "send_webhook":
        url = action_senders._webhook_targets().get(target, "")
        return [url], urlsplit(url).hostname or ""
    if action_type == "send_slack":
        url = _env("SLACK_WEBHOOK_URL")[0]
        return [url], urlsplit(url).hostname or ""
    if action_type == "send_email":
        values = _env("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_FROM")
        return values, values[0]
    if action_type == "update_crm_record":
        return _env(*action_senders.CRM_ENV_KEYS), "api.hubapi.com"
    if action_type == "schedule_event":
        return _env(*action_senders.CALENDAR_ENV_KEYS), "www.googleapis.com"
    if action_type == "mcp_call":
        return _env("MCP_SERVERS"), ""
    return [], ""


def digest(settings_digest: str, action_type: str, target: str, rules: Optional[str] = None) -> str:
    """`rules` puts an earlier rule hash into the same input, to test whether the rules are what changed. Raises when the rules of a built-in tool cannot be read."""
    values, _ = destination(action_type, target)
    body = json.dumps({"v": 4, "settings": settings_digest, "destination": values,
                       "rules": gate_registry.rules_hash(action_type) if rules is None else rules}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8", "surrogatepass")).hexdigest()


def log_line(action_type: str, target: str) -> str:
    values, host = destination(action_type, target)
    if not any(values):
        return ""
    print_ = hashlib.sha256(json.dumps(values).encode("utf-8", "surrogatepass")).hexdigest()[:12]
    return "destination %s fingerprint %s" % (host or "(not named)", print_)
