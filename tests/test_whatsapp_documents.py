"""Meta documents are tested using fake webhook requests and fake Graph responses only."""
import asyncio
import json
import threading
import uuid

from unittest.mock import patch

import pytest

from channels.whatsapp import documents as wd
from core import autonomy, channel_documents, channel_tenant, http_client, tenant
from test_whatsapp_meta import (TEST_BODY, _MetaJsonRequest, _call_post,
                                _meta_config, _route, _sign)

OWNER = "15551234567"
PHONE = "111222333"
MEDIA = "123456"
URL = "https://lookaside.fbsbx.com/whatsapp_business/attachments/?mid=123456"
GRAPH = "https://graph.facebook.com/v24.0/123456?phone_number_id=111222333"
DOC = {"from": OWNER, "type": "document", "document": {"id": MEDIA, "filename": "note.txt"}}


def Response(*, status=200, payload=None, parts=()):
    body = b"".join(parts) if parts else json.dumps(payload).encode()
    return http_client.Response(status, {}, body, URL, "93.184.216.34")


def _webhook(message, *, signed=True, phone=PHONE):
    body = json.loads(TEST_BODY)
    value = body["entry"][0]["changes"][0]["value"]
    value["messages"] = [message]
    value["metadata"]["phone_number_id"] = phone
    raw = json.dumps(body).encode()
    return _call_post({"x-hub-signature-256": _sign(raw)} if signed else {}, body=raw)


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setenv("CHANNEL_DOCUMENTS_ENABLED", "true")
    monkeypatch.setattr(autonomy, "get_autonomy_settings",
                        lambda: {"approval_channel": "whatsapp", "approval_target": "+1 555-123-4567"})


def test_signed_owner_document_reaches_shared_ingest(owner):
    metadata = Response(payload={"id": MEDIA, "file_size": "3", "url": URL})
    file = Response(parts=(b"a", b"bc"))
    with _meta_config(), patch.object(wd.http_client, "request", side_effect=[metadata, file]) as get, \
         patch.object(channel_documents, "add_document", return_value="Added note.txt") as add, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send, \
         patch("channels.whatsapp.router.handle_incoming_message") as ask:
        assert _webhook(DOC) == {"ok": True}
    assert get.call_count == 2
    headers = {"Authorization": "Bearer EAAG-test-access-token"}
    assert get.call_args_list[0].args == ("GET", GRAPH)
    assert get.call_args_list[0].kwargs == {
        "headers": headers, "timeout": 30, "total_timeout": 30, "max_bytes": 64 * 1024,
        "purpose": "whatsapp_media_metadata", "trust": "user_influenced", "enforce": True,
        "allow_http": False, "max_redirects": 0,
    }
    assert get.call_args_list[1].args == ("GET", URL)
    assert get.call_args_list[1].kwargs == {
        "headers": headers, "timeout": 60, "total_timeout": 60, "max_bytes": 3,
        "purpose": "whatsapp_media_download", "trust": "untrusted", "enforce": True,
        "allow_http": False, "max_redirects": 0,
    }
    add.assert_called_once_with("note.txt", b"abc")
    send.assert_called_once_with(OWNER, "Added note.txt")
    ask.assert_not_called()


def test_signed_document_ingest_keeps_webhook_event_loop_responsive(owner):
    """A pending synchronous ingest must not block another coroutine."""
    body = json.loads(TEST_BODY)
    body["entry"][0]["changes"][0]["value"]["messages"] = [DOC]
    raw = json.dumps(body).encode()
    request = _MetaJsonRequest(raw, {"x-hub-signature-256": _sign(raw)})
    metadata = Response(payload={"id": MEDIA, "file_size": 3, "url": URL})
    file = Response(parts=(b"abc",))

    async def exercise():
        loop = asyncio.get_running_loop()
        loop_thread = threading.get_ident()
        started = asyncio.Event()
        release = threading.Event()

        def ingest(name, data):
            assert threading.get_ident() != loop_thread
            assert tenant.current_tenant() == "test-tenant"
            assert (name, data) == ("note.txt", b"abc")
            loop.call_soon_threadsafe(started.set)
            assert release.wait(timeout=5), "event loop failed to release ingestion"
            return "Added note.txt"

        with tenant.use_tenant("test-tenant"), _meta_config(), \
             patch.object(wd.http_client, "request", side_effect=[metadata, file]), \
             patch.object(channel_documents, "add_document", side_effect=ingest) as add, \
             patch("channels.whatsapp.router.send_whatsapp_message") as send, \
             patch("channels.whatsapp.router.handle_incoming_message") as ask:
            task = asyncio.create_task(_route("POST")(request))
            try:
                # This coroutine can progress while ingestion is waiting in a worker.
                await asyncio.wait_for(started.wait(), timeout=5)
                assert not task.done()
                send.assert_not_called()
            finally:
                release.set()
                result = await task
            assert result == {"ok": True}
            add.assert_called_once_with("note.txt", b"abc")
            send.assert_called_once_with(OWNER, "Added note.txt")
            ask.assert_not_called()
            assert tenant.current_tenant() == "test-tenant"

    asyncio.run(exercise())


@pytest.mark.parametrize("url", [
    "http://lookaside.fbsbx.com/file", "https://lookaside.fbsbx.com.evil.test/file",
    "https://evil.test@lookaside.fbsbx.com/file", "https://lookaside.fbsbx.com:443/file",
    "https://lookaside.fbsbx.com./file", "https://127.0.0.1/file",
    "https://lookaside.fbsbx.com\\@evil.test/file", "https://lookaside.fbsbx.com/file#fragment",
    "https://lookaside.fbsbx.com/file\n", "https://sub.lookaside.fbsbx.com/file",
    "https://graph.facebook.com/file", None,
])
def test_unapproved_download_url_never_receives_bearer_token(owner, url):
    with _meta_config(), patch.object(wd.http_client, "request", return_value=Response(payload={
            "id": MEDIA, "file_size": 3, "url": url})) as get, \
         patch.object(channel_documents, "add_document") as add, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send:
        assert _webhook(DOC) == {"ok": True}
    assert get.call_count == 1
    add.assert_not_called()
    send.assert_called_once_with(OWNER, wd._DOWNLOAD_FAILED)


@pytest.mark.parametrize("size", [None, True, 0, -1, 1.5, 20 * 1024 * 1024 + 1])
def test_invalid_advertised_size_stops_before_download(owner, size):
    with _meta_config(), patch.object(wd.http_client, "request", return_value=Response(payload={
            "id": MEDIA, "file_size": size, "url": URL})) as get, \
         patch.object(channel_documents, "add_document") as add, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send:
        _webhook(DOC)
    assert get.call_count == 1
    add.assert_not_called()
    assert "file" in send.call_args.args[1]


@pytest.mark.parametrize("status,parts", [(302, ()), (200, (b"ab",)), (200, (b"abcd",)),
                                         (200, (b"ab", b"cd"))])
def test_download_rejects_redirect_or_size_mismatch(owner, status, parts):
    first = Response(payload={"id": MEDIA, "file_size": 3, "url": URL})
    second = Response(status=status, parts=parts)
    with _meta_config(), patch.object(wd.http_client, "request", side_effect=[first, second]) as get, \
         patch.object(channel_documents, "add_document") as add, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send:
        _webhook(DOC)
    assert get.call_count == 2
    add.assert_not_called()
    send.assert_called_once_with(OWNER, wd._DOWNLOAD_FAILED)


@pytest.mark.parametrize("change", [
    {"from": "15551234568"}, {"group_id": "group"}, {"recipient_type": "group"},
    {"from": ""}, {"from": "15551234567@g.us"}, {"type": "image"}, {"document": None},
])
def test_ineligible_messages_do_not_download(owner, change):
    with _meta_config(), patch.object(wd.http_client, "request") as get, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send:
        assert _webhook({**DOC, **change}) == {"ok": True}
    get.assert_not_called()
    send.assert_not_called()


def test_disabled_unsigned_wrong_phone_and_failed_tenant(monkeypatch):
    monkeypatch.setattr(autonomy, "get_autonomy_settings",
                        lambda: {"approval_channel": "whatsapp", "approval_target": OWNER})
    with _meta_config(), patch.object(wd.http_client, "request") as get, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send:
        _webhook(DOC)  # disabled by default
        monkeypatch.setenv("CHANNEL_DOCUMENTS_ENABLED", "true")
        monkeypatch.setenv("WHATSAPP_ALLOW_UNSIGNED", "true")
        _webhook(DOC, signed=False)
        _webhook(DOC, phone="999")
        with patch.object(channel_tenant, "for_sender", side_effect=channel_tenant.LookupFailed):
            _webhook(DOC)
    get.assert_not_called()
    send.assert_not_called()


def test_list_and_delete_share_owner_gate_and_approval(owner):
    def text(body):
        return {"from": OWNER, "type": "text", "text": {"body": body}}
    with _meta_config(), patch.object(channel_documents, "list_text", return_value="list") as listing, \
         patch.object(channel_documents, "_rows", return_value=[{
             "id": "abcdef12-3456-1234-1234-123456789012", "filename": "note.txt", "chunks": 2,
         }]), patch.object(autonomy, "execute_or_request", return_value={"status": "pending_approval"}) as gate, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send, \
         patch("channels.whatsapp.router.handle_incoming_message") as ask:
        assert _webhook(text("/documents")) == {"ok": True}
        assert _webhook(text("/delete_document abcdef12")) == {"ok": True}
        assert _webhook({**text("/documents"), "from": "15551234568"}) == {"ok": True}
    listing.assert_called_once_with()
    assert gate.call_count == 1
    action, channel, target, content = gate.call_args.args
    assert (action, channel, target) == ("delete_document", "document_delete", "abcdef12-3456-1234-1234-123456789012")
    assert json.loads(content)["filename"] == "note.txt"
    assert send.call_args_list[0].args == (OWNER, "list")
    assert "Nothing is deleted until you approve." in send.call_args_list[1].args[1]
    ask.assert_called_once_with("15551234568", "/documents")


@pytest.mark.parametrize("document", [{"filename": "exe.exe", "id": MEDIA},
                                      {"filename": "note.txt", "id": "123/../../etc"},
                                      {"filename": "note.txt", "id": MEDIA + "?"}])
def test_invalid_name_or_media_id_is_rejected_without_graph_call(owner, document):
    with _meta_config(), patch.object(wd.http_client, "request") as get, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send:
        _webhook({**DOC, "document": document})
    get.assert_not_called()
    send.assert_called_once()


@pytest.mark.parametrize("metadata", [
    Response(status=302), Response(payload=None),
    Response(payload={"id": "999", "file_size": 3, "url": URL}),
])
def test_bad_graph_response_never_downloads(owner, metadata):
    with _meta_config(), patch.object(wd.http_client, "request", return_value=metadata) as get, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send:
        _webhook(DOC)
    assert get.call_count == 1
    send.assert_called_once_with(OWNER, wd._DOWNLOAD_FAILED)


def test_network_error_keeps_untrusted_url_and_token_out_of_reply_and_logs(owner, caplog):
    marker = uuid.uuid4().hex
    private_url = f"{URL}&private={marker}"
    error = RuntimeError(f"Bearer {marker}: {private_url}")
    with _meta_config(META_ACCESS_TOKEN=marker), patch.object(wd.http_client, "request", side_effect=error) as get, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send:
        _webhook(DOC)
    assert get.call_args.kwargs["headers"]["Authorization"] == f"Bearer {marker}"
    send.assert_called_once_with(OWNER, wd._DOWNLOAD_FAILED)
    assert marker not in caplog.text
    assert private_url not in caplog.text


def test_other_provider_cannot_use_meta_document_commands(owner):
    from channels.whatsapp import router
    with _meta_config(), patch.object(router, "WHATSAPP_PROVIDER", "twilio"), \
         patch.object(wd.http_client, "request") as get:
        assert wd.handle(DOC, {"phone_number_id": PHONE}, signed=True) is False
    get.assert_not_called()


@pytest.mark.parametrize("error", [http_client.Failed("too_large"),
                                   http_client.Failed("redirect_not_followed"),
                                   http_client.Refused("private_refused")])
def test_shared_http_client_refusal_prevents_ingest(owner, error):
    first = Response(payload={"id": MEDIA, "file_size": 3, "url": URL})
    with _meta_config(), patch.object(wd.http_client, "request", side_effect=[first, error]) as get, \
         patch.object(channel_documents, "add_document") as add, \
         patch("channels.whatsapp.router.send_whatsapp_message") as send:
        _webhook(DOC)
    assert get.call_count == 2
    add.assert_not_called()
    send.assert_called_once_with(OWNER, wd._DOWNLOAD_FAILED)
