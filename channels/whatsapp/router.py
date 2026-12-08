"""
WhatsApp channel adapter for RagLeap Core.

Receives WhatsApp messages via Twilio or Gupshup webhooks, answers them
using the core RAG pipeline (core.chat.ask), and sends the response back.
Single-tenant: one bot, one document set, configured entirely via .env.
No workspace concept, no Manager AI, no lead capture — just document Q&A
over WhatsApp.
"""
import os
import hmac
import hashlib
import base64
import logging

import requests

from core.chat import ask
from core.workflows import call_n8n_workflows
from core.autonomy import process_approval_from
from core.employees.feedback import record_last_reply, get_last_reply, detect_feedback_command
from core.employees.tools import TOOL_REGISTRY
from core.employees.channel_roles import resolve_role

logger = logging.getLogger(__name__)

WHATSAPP_PROVIDER = os.environ.get("WHATSAPP_PROVIDER", "twilio").lower()

# Twilio config
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN")
TWILIO_WHATSAPP_NUMBER = os.environ.get("TWILIO_WHATSAPP_NUMBER")

# Gupshup config
GUPSHUP_API_KEY = os.environ.get("GUPSHUP_API_KEY")
GUPSHUP_APP_NAME = os.environ.get("GUPSHUP_APP_NAME")
GUPSHUP_SOURCE_NUMBER = os.environ.get("GUPSHUP_SOURCE_NUMBER")

# Meta WhatsApp Cloud API config
META_ACCESS_TOKEN = os.environ.get("META_ACCESS_TOKEN")
META_PHONE_NUMBER_ID = os.environ.get("META_PHONE_NUMBER_ID")
META_VERIFY_TOKEN = os.environ.get("META_VERIFY_TOKEN")
META_APP_SECRET = os.environ.get("META_APP_SECRET")

# Graph API version prefix for the messages endpoint (developers.facebook.com/docs/whatsapp/cloud-api)
META_API_VERSION = "v24.0"

MAX_WHATSAPP_MESSAGE_LENGTH = 4096


def _verify_twilio_signature(url: str, params: dict, signature: str) -> bool:
    """Verify a Twilio webhook request using HMAC-SHA1, per Twilio's official algorithm."""
    if not signature or not TWILIO_AUTH_TOKEN:
        return False

    full_url = url
    for key in sorted(params.keys()):
        full_url += key + params[key]

    computed = base64.b64encode(
        hmac.new(TWILIO_AUTH_TOKEN.encode("utf-8", "surrogatepass"), full_url.encode("utf-8"), hashlib.sha1).digest()
    )

    return hmac.compare_digest(computed, signature.encode("utf-8", "surrogatepass"))


def _verify_meta_webhook_token(mode: str, token: str) -> bool:
    """Verify Meta's webhook-verification GET (hub.mode=subscribe + hub.verify_token)."""
    if not mode or not token or not META_VERIFY_TOKEN:
        return False
    return mode == "subscribe" and hmac.compare_digest(
        token.encode("utf-8", "surrogatepass"), META_VERIFY_TOKEN.encode("utf-8", "surrogatepass"))


def _verify_meta_signature(signature: str, raw_body: bytes) -> bool:
    """Verify a Meta webhook request's X-Hub-Signature-256: HMAC-SHA256 of the raw body with the app secret."""
    if not signature or not META_APP_SECRET:
        return False

    expected = "sha256=" + hmac.new(META_APP_SECRET.encode("utf-8", "surrogatepass"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode("utf-8", "surrogatepass"), signature.encode("utf-8", "surrogatepass"))


def unsigned_allowed() -> bool:
    """Explicit local-testing opt-out: WHATSAPP_ALLOW_UNSIGNED=true accepts webhook requests without a provider signature (Twilio or Meta)."""
    return os.environ.get("WHATSAPP_ALLOW_UNSIGNED", "").strip().lower() == "true"


def send_whatsapp_message(to_phone: str, message_text: str) -> bool:
    """Send a WhatsApp message via the configured provider (Twilio, Gupshup or Meta)."""
    if len(message_text) > MAX_WHATSAPP_MESSAGE_LENGTH:
        message_text = message_text[:MAX_WHATSAPP_MESSAGE_LENGTH - 20] + "...\n(truncated)"

    if WHATSAPP_PROVIDER == "gupshup":
        return _send_via_gupshup(to_phone, message_text)
    if WHATSAPP_PROVIDER == "meta":
        return _send_via_meta(to_phone, message_text)
    return _send_via_twilio(to_phone, message_text)


def _send_via_twilio(to_phone: str, message_text: str) -> bool:
    if not all([TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_NUMBER]):
        logger.error("Twilio credentials not configured — set TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_NUMBER in .env")
        return False

    to_formatted = to_phone if to_phone.startswith("whatsapp:") else f"whatsapp:{to_phone}"
    from_formatted = TWILIO_WHATSAPP_NUMBER if TWILIO_WHATSAPP_NUMBER.startswith("whatsapp:") else f"whatsapp:{TWILIO_WHATSAPP_NUMBER}"

    url = f"https://api.twilio.com/2010-04-01/Accounts/{TWILIO_ACCOUNT_SID}/Messages.json"
    response = requests.post(
        url,
        data={"From": from_formatted, "To": to_formatted, "Body": message_text},
        auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN),
        timeout=30,
    )

    if response.status_code == 201:
        logger.info(f"Twilio: message sent to {to_phone}")
        return True

    logger.error(f"Twilio send failed: {response.status_code} {response.text}")
    return False


def _send_via_gupshup(to_phone: str, message_text: str) -> bool:
    import json as _json

    if not all([GUPSHUP_API_KEY, GUPSHUP_APP_NAME, GUPSHUP_SOURCE_NUMBER]):
        logger.error("Gupshup credentials not configured — set GUPSHUP_API_KEY, GUPSHUP_APP_NAME, GUPSHUP_SOURCE_NUMBER in .env")
        return False

    clean_to = to_phone.replace("whatsapp:", "").replace("+", "")
    clean_from = GUPSHUP_SOURCE_NUMBER.replace("+", "")

    response = requests.post(
        "https://api.gupshup.io/wa/api/v1/msg",
        headers={"apikey": GUPSHUP_API_KEY, "Content-Type": "application/x-www-form-urlencoded"},
        data={
            "channel": "whatsapp",
            "source": clean_from,
            "destination": clean_to,
            "message": _json.dumps({"type": "text", "text": message_text}),
            "src.name": GUPSHUP_APP_NAME,
        },
        timeout=30,
    )

    if response.status_code == 200 and response.json().get("status") == "submitted":
        logger.info(f"Gupshup: message sent to {to_phone}")
        return True

    logger.error(f"Gupshup send failed: {response.status_code} {response.text}")
    return False


def _send_via_meta(to_phone: str, message_text: str) -> bool:
    """Send a WhatsApp message via the Meta WhatsApp Cloud API (Graph API)."""
    if not all([META_ACCESS_TOKEN, META_PHONE_NUMBER_ID]):
        logger.error("Meta credentials not configured — set META_ACCESS_TOKEN, META_PHONE_NUMBER_ID in .env")
        return False

    clean_to = to_phone.replace("whatsapp:", "").replace("+", "")

    response = requests.post(
        f"https://graph.facebook.com/{META_API_VERSION}/{META_PHONE_NUMBER_ID}/messages",
        headers={"Authorization": f"Bearer {META_ACCESS_TOKEN}", "Content-Type": "application/json"},
        json={
            "messaging_product": "whatsapp",
            "to": clean_to,
            "type": "text",
            "text": {"preview_url": False, "body": message_text},
        },
        timeout=30,
    )

    if response.status_code == 200:
        logger.info(f"Meta: message sent to {to_phone}")
        return True

    logger.error(f"Meta send failed: {response.status_code} {response.reason}")
    return False


def handle_incoming_message(from_phone: str, message_text: str) -> str:
    """
    Process an incoming WhatsApp message: ask the core RAG pipeline,
    send the answer back to the sender, and return the answer text.
    Multi-tenant mode: the message is handled as the tenant of the person whose number is linked (core/channel_tenant.py);
    if that cannot be found out it is ignored (no answer, empty text).
    """
    from core import channel_tenant
    try:
        with channel_tenant.for_sender("whatsapp", from_phone):
            return _handle_incoming_message(from_phone, message_text)
    except channel_tenant.LookupFailed:
        return ""


def _handle_incoming_message(from_phone: str, message_text: str) -> str:
    if not message_text or not message_text.strip():
        reply = "Please send a question and I'll do my best to answer from the documents I have."
        send_whatsapp_message(from_phone, reply)
        return reply

    try:
        approval_reply = process_approval_from("whatsapp", from_phone, message_text)
        if approval_reply is not None:
            send_whatsapp_message(from_phone, approval_reply)
            return approval_reply
    except Exception as e:
        logger.warning(f"WhatsApp: approval-check error: {e}")

    feedback = detect_feedback_command(message_text)
    if feedback is not None:
        last_ids = get_last_reply("whatsapp", from_phone)
        if last_ids:
            from core.employees.learning import record_role_memory_outcome
            record_role_memory_outcome(last_ids, success=feedback)
        reply = "Thanks for the feedback!" if feedback else "Thanks, I'll do better next time."
        send_whatsapp_message(from_phone, reply)
        return reply

    escalation = TOOL_REGISTRY["escalate_to_owner"].handler(
        channel="whatsapp", target=from_phone, message_text=message_text
    )
    if escalation and escalation.get("status") in ("executed", "pending_approval"):
        reply = "I've flagged this for a team member -- they'll follow up with you soon."
        send_whatsapp_message(from_phone, reply)
        return reply
    # else: escalation not configured for this action/channel -- fall through to a normal answer

    try:
        result = ask(message_text, role=resolve_role("whatsapp", message_text))
        answer = result.get("answer", "Sorry, I couldn't generate an answer.")
        record_last_reply("whatsapp", from_phone, result.get("role_memory_ids", []))
    except Exception as e:
        logger.error(f"WhatsApp: error answering message from {from_phone}: {e}", exc_info=True)
        answer = "Sorry, something went wrong answering your question. Please try again."

    send_whatsapp_message(from_phone, answer)

    try:
        call_n8n_workflows(channel="whatsapp", message=message_text, ai_reply=answer)
    except Exception as e:
        logger.warning(f"n8n workflow trigger failed (non-fatal): {e}")

    return answer
