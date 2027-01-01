"""Meta Cloud API owner-only document commands; never used by other providers."""
import logging
import re
from urllib.parse import urlencode, urlsplit

from core import autonomy, channel_documents, channel_tenant
from core import http_client

logger = logging.getLogger(__name__)

_DOWNLOAD_HOSTS = frozenset({"lookaside.fbsbx.com"})
_DOWNLOAD_FAILED = "I could not get that file from WhatsApp, so I did not add it."
_MEDIA_ID = re.compile(r"[0-9]{1,64}")
_MAX_METADATA_BYTES = 64 * 1024


def _allowed_url(url):
    """Accept HTTPS on explicitly permitted Meta media hosts, without userinfo."""
    if not isinstance(url, str) or not url or not url.isascii():
        return False
    if any(ord(c) <= 32 or ord(c) == 127 or c == "\\" for c in url):
        return False
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https"
            and parsed.hostname in _DOWNLOAD_HOSTS
            and parsed.netloc.lower() == parsed.hostname
            and bool(parsed.path)
            and not parsed.fragment
        )
    except ValueError:
        return False


def _download_document(name, media_id, token, phone_id, version):
    """Resolve a media ID, validate its advertised size, then stream the file."""
    clean, why = channel_documents.check_file(name, 1)
    if clean is None:
        return why
    if not token or not phone_id or not isinstance(media_id, str) or not _MEDIA_ID.fullmatch(media_id):
        return _DOWNLOAD_FAILED

    headers = {"Authorization": f"Bearer {token}"}
    try:
        query = urlencode({"phone_number_id": phone_id})
        response = http_client.request(
            "GET", f"https://graph.facebook.com/{version}/{media_id}?{query}",
            headers=headers, timeout=30, total_timeout=30, max_bytes=_MAX_METADATA_BYTES,
            purpose="whatsapp_media_metadata", trust="user_influenced", enforce=True,
            allow_http=False, max_redirects=0,
        )
        if response.status != 200 or response.truncated:
            return _DOWNLOAD_FAILED
        metadata = response.json()
        if not isinstance(metadata, dict) or metadata.get("id") != media_id:
            return _DOWNLOAD_FAILED
        size = metadata.get("file_size")
        # Meta can represent an integer as a decimal string. Never accept bool or floats.
        if isinstance(size, str) and re.fullmatch(r"[0-9]{1,12}", size):
            size = int(size)
        _, why = channel_documents.check_file(clean, size)
        if why:
            return why
        url = metadata.get("url")
        if not _allowed_url(url):
            return _DOWNLOAD_FAILED
        # The shared client reads in bounded chunks, aborts oversize bodies (including
        # those without a Content-Length), checks each resolved address and refuses redirects.
        response = http_client.request(
            "GET", url, headers=headers, timeout=60, total_timeout=60,
            max_bytes=min(size, channel_documents.MAX_BYTES),
            purpose="whatsapp_media_download", trust="untrusted", enforce=True,
            allow_http=False, max_redirects=0,
        )
        if response.status != 200 or response.truncated:
            return _DOWNLOAD_FAILED
        raw = response.body
        if len(raw) != size:
            return _DOWNLOAD_FAILED
    except Exception:
        # The exception may contain a token-bearing URL or upstream body.
        logger.warning("WhatsApp: a file could not be downloaded")
        return _DOWNLOAD_FAILED
    return channel_documents.add_document(clean, raw)


def handle(message, metadata, *, signed):
    """Handle signed private Meta document commands in the sender's tenant.

    Return True if a reply was sent, False to leave normal message handling intact.
    """
    from channels.whatsapp import router

    if not signed or router.WHATSAPP_PROVIDER != "meta":
        return False
    sender = message.get("from")
    if (
        not isinstance(sender, str) or not _MEDIA_ID.fullmatch(sender)
        or not isinstance(metadata, dict)
        or not router.META_PHONE_NUMBER_ID
        or metadata.get("phone_number_id") != router.META_PHONE_NUMBER_ID
        or message.get("group_id") is not None
        or message.get("recipient_type", "individual") != "individual"
    ):
        return False
    kind = message.get("type")
    if kind == "document":
        doc = message.get("document")
        if not isinstance(doc, dict):
            return False
    elif kind == "text":
        body = message.get("text")
        if not isinstance(body, dict) or not isinstance(body.get("body"), str):
            return False
        head, _, rest = body["body"].strip().partition(" ")
        command = head.lower()
        if not ((command == "/documents" and not rest.strip()) or command == "/delete_document"):
            return False
    else:
        return False
    try:
        with channel_tenant.for_sender("whatsapp", sender):
            if not channel_documents.enabled() or not autonomy.is_owner_sender("whatsapp", sender):
                return False
            if kind == "document":
                reply = _download_document(
                    doc.get("filename"), doc.get("id"), router.META_ACCESS_TOKEN,
                    router.META_PHONE_NUMBER_ID, router.META_API_VERSION,
                )
            elif command == "/documents":
                reply = channel_documents.list_text()
            else:
                reply = channel_documents.propose_delete(rest)
            router.send_whatsapp_message(sender, reply)
            return True
    except channel_tenant.LookupFailed:
        # Do not fall back to the default tenant.
        return True
