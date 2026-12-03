"""Telegram side of documents through a channel (#737). Used by handle_update when CHANNEL_DOCUMENTS_ENABLED=true.

Only the owner's private chat is served: the same check the approvals use (autonomy.is_owner_sender, a private chat, the sender is the
chat). Everyone else gets exactly what they got before: nothing here runs for them, no file is downloaded and no list is shown.
"""
import logging
import os
import re

import requests

from core import channel_documents
from core import autonomy

logger = logging.getLogger(__name__)

_API = "https://api.telegram.org/bot{token}/getFile"
_FILE = "https://api.telegram.org/file/bot{token}/{path}"
_PATH_OK = re.compile(r"^[A-Za-z0-9_\-./]{1,200}$")


def _token():
    return os.environ.get("TELEGRAM_BOT_TOKEN") or ""


def download(file_id, limit=channel_documents.MAX_BYTES):
    """The bytes of a file the bot was sent, or None. Reads at most limit + 1 bytes. Never logs the token or the address."""
    token = _token()
    if not token or not isinstance(file_id, str) or not 1 <= len(file_id) <= 300:
        return None
    try:
        r = requests.get(_API.format(token=token), params={"file_id": file_id}, timeout=30)
        path = ((r.json() or {}).get("result") or {}).get("file_path") if r.status_code == 200 else None
        if not isinstance(path, str) or not _PATH_OK.match(path) or ".." in path:
            return None
        with requests.get(_FILE.format(token=token, path=path), timeout=60, stream=True) as f:
            if f.status_code != 200:
                return None
            data = bytearray()
            for part in f.iter_content(65536):
                data += part
                if len(data) > limit:
                    return None
            return bytes(data)
    except Exception:
        logger.warning("Telegram: a file could not be downloaded")
        return None


def _is_owner(message, chat_id, private):
    from_id = (message.get("from") or {}).get("id")
    return bool(private and chat_id and (from_id is None or str(from_id) == str(chat_id)) and autonomy.is_owner_sender("telegram", chat_id))


def handle(message, chat_id, private):
    """The reply to send, or None when this is not for this feature (then the message is handled as before)."""
    if not channel_documents.enabled() or not _is_owner(message, chat_id, private):
        return None
    doc = message.get("document")
    if isinstance(doc, dict):
        clean, why = channel_documents.check_file(doc.get("file_name"), doc.get("file_size"))
        if clean is None:
            return why
        raw = download(doc.get("file_id"))
        if raw is None:
            return "I could not get that file from Telegram, so I did not add it."
        return channel_documents.add_document(clean, raw)
    text = (message.get("text") or "").strip()
    head, _, rest = text.partition(" ")
    command = head.split("@", 1)[0].lower()
    if command == "/documents" and not rest.strip():
        return channel_documents.list_text()
    if command == "/delete_document":
        return channel_documents.propose_delete(rest)
    return None
