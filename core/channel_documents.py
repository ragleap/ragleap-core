"""Documents through a chat channel (#737): the owner sends a file to add it, and lists or deletes documents by message.

Off by default (CHANNEL_DOCUMENTS_ENABLED=true). Only the owner's private chat may do any of this; the channel adapter checks that
before it calls anything here (see channels/telegram/documents.py). Adding uses the same text extraction and ingest as the upload route.
Deleting is never done by the message itself: it is proposed to the approval gate, which always asks the owner first (even in full mode),
and the delete runs only after the owner approves, bound to the document and file name that were shown.

All replies are fixed texts: no exception text and no file content is sent back.
"""
import json
import logging
import os
import re
import uuid

from core.action_result import ActionResult, done, not_run, unknown

logger = logging.getLogger("ragleap-core.channel_documents")

MAX_BYTES = 20 * 1024 * 1024        # the same limit as the upload route (Telegram itself lets a bot fetch files up to 20 MB)
MAX_NAME = 100
MAX_LIST = 15
SHORT_ID = 8
_NAME_BAD = re.compile(r"[^\w .()\-]")
_HEX = re.compile(r"^[0-9a-f]{6,36}$")


def enabled() -> bool:
    from core import settings
    return settings.flag("CHANNEL_DOCUMENTS_ENABLED", ("1", "true", "yes", "on"))


def _extensions():
    from core.parsers import SUPPORTED_EXTENSIONS
    return set(SUPPORTED_EXTENSIONS)


def safe_name(name) -> str:
    """The file name only (no folders), with odd characters replaced; empty when nothing usable is left."""
    base = os.path.basename(str(name or "").replace("\\", "/")).strip()
    base = _NAME_BAD.sub("_", base).strip(" .")
    return base[:MAX_NAME]


def check_file(name, size):
    """(clean name, None) or (None, fixed reason) before anything is downloaded."""
    clean = safe_name(name)
    ext = os.path.splitext(clean)[1].lower()
    if not clean or ext not in _extensions():
        return None, "I can only add these file types: " + ", ".join(sorted(_extensions())) + "."
    if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
        return None, "I could not tell how big that file is, so I did not add it."
    if size > MAX_BYTES:
        return None, "That file is too big. The limit is %d MB." % (MAX_BYTES // (1024 * 1024))
    return clean, None


def _ingest(filename, text):
    from core.ingest import ingest_document
    return ingest_document(filename, text)


def _extract(filename, raw):
    from core.parsers import extract_text
    return extract_text(filename, raw)


def add_document(name, raw: bytes) -> str:
    """Add a downloaded file. Returns the text to send back."""
    clean, why = check_file(name, len(raw) if isinstance(raw, (bytes, bytearray)) else 0)
    if clean is None:
        return why
    try:
        text = _extract(clean, bytes(raw))
        if not text or not text.strip():
            return "I could not read any text in that file, so I did not add it."
        result = _ingest(clean, text)
        return "Added %s (%d parts stored). Its id starts with %s." % (clean, int(result["chunks_stored"]), str(result["document_id"])[:SHORT_ID])
    except Exception:
        logger.exception("Adding a document from a channel failed")
        return "I could not add that file. See the server logs."


def _rows(limit=200):
    from core import document_store
    return document_store.list_documents(limit=limit)


def list_text() -> str:
    try:
        docs = _rows(MAX_LIST)
    except Exception:
        logger.exception("Listing documents from a channel failed")
        return "I could not list the documents. See the server logs."
    if not docs:
        return "There are no documents yet. Send me a file to add one."
    lines = ["%s  %s (%d parts)" % (d["id"][:SHORT_ID], safe_name(d["filename"]) or "(no name)", d["chunks"]) for d in docs]
    return "Newest documents (id, name):\n" + "\n".join(lines) + "\nTo delete one, send: /delete_document ID (I will ask you to approve first)."


def _find(prefix):
    """(document row, None) or (None, fixed reason)."""
    p = (prefix or "").strip().lower()
    if not _HEX.match(p):
        return None, "Send the id from the list, for example: /delete_document 1a2b3c4d"
    try:
        hits = [d for d in _rows(1000) if d["id"].lower().startswith(p)]
    except Exception:
        logger.exception("Finding a document from a channel failed")
        return None, "I could not look that up. See the server logs."
    if not hits:
        return None, "I found no document with that id."
    if len(hits) > 1:
        return None, "More than one document starts with that. Send more of the id."
    return hits[0], None


def propose_delete(prefix) -> str:
    """Ask the approval gate to delete one document. Nothing is deleted here."""
    doc, why = _find(prefix)
    if doc is None:
        return why
    bound = json.dumps({"id": doc["id"], "filename": safe_name(doc["filename"]), "chunks": doc["chunks"]}, separators=(",", ":"))
    from core import autonomy
    res = autonomy.execute_or_request("delete_document", "document_delete", doc["id"], bound)
    status = res.get("status")
    if status == "pending_approval":
        return "I asked for your approval to delete %s. Nothing is deleted until you approve." % (safe_name(doc["filename"]) or "that document")
    if status == "skipped":
        return "Autonomy is off or does not allow this, so nothing was done."
    return "I could not ask for approval, so nothing was deleted."


def delete_document_action(target: str, content: str) -> ActionResult:
    """Runs only after the owner approved (see autonomy._send_via_channel). Checks that the document is still the one that was shown."""
    try:
        bound = json.loads(content)
        if not isinstance(bound, dict):
            return not_run("delete_document refused: the approved action does not match.", "refused_input")
        doc_id = str(uuid.UUID(str(bound["id"])))
        filename, chunks = bound["filename"], bound["chunks"]
        if not isinstance(filename, str) or isinstance(chunks, bool) or not isinstance(chunks, int) or chunks < 0:
            return not_run("delete_document refused: the approved action does not match.", "refused_input")
    except Exception:
        return not_run("delete_document refused: the approved action does not match.", "refused_input")

    if str(target) != doc_id:
        return not_run("delete_document refused: the approved action does not match.", "refused_target")

    try:
        current = [d for d in _rows(1000) if d["id"] == doc_id]
        if not current:
            return done("delete_document: that document is already gone.")
        if safe_name(current[0]["filename"]) != filename or current[0]["chunks"] != chunks:
            return not_run("delete_document refused: the document changed after it was shown. Nothing was deleted.",
                           "refused_input")
        from core import document_store
    except Exception:
        logger.exception("Checking a document for deletion after approval failed")
        return not_run("delete_document failed; see server logs.", "action_error")

    try:
        if not document_store.delete_document(doc_id):
            return done("delete_document: that document is already gone.")
    except Exception:
        logger.exception("Deleting a document after approval failed")
        return unknown("delete_document failed; see server logs.", "outcome_unknown")

    try:
        document_store.delete_document_graph(doc_id)
        return done("Deleted document %s (%d parts)." % (filename, chunks))
    except Exception:
        logger.exception("Deleting a document after approval failed")
        return unknown("delete_document failed; see server logs.", "outcome_unknown")
