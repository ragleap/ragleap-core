"""In-process acceptance case for bounded /chat resilience (#1874)."""

import asyncio
import socket
from threading import Event

import httpx

from core import api, chat, db


def test_chat_retrieval_failure_isolated_and_recovers(monkeypatch, caplog):
    """A held dependency failure must not block unrelated requests or persist."""
    entered = Event()
    release = Event()
    fault_active = Event()
    fault_active.set()
    synthetic_status = "synthetic retrieval unavailable"
    docs = {"amber": ("amber.txt", "copper-inventory"),
            "teal": ("teal.txt", "linen-inventory")}

    outside_attempts = []

    def no_dial(*args, **kwargs):
        outside_attempts.append("outbound socket or database")
        raise AssertionError("disposable test attempted an outside dependency")

    def prepare(query, top_k, hybrid):
        if query == "amber" and fault_active.is_set():
            entered.set()
            if not release.wait(15):
                raise AssertionError("fault fixture did not release")
            raise RuntimeError(synthetic_status)
        source, answer = docs[query]
        return [{"document_name": source, "text": answer}], "en", False

    class FixtureGenerator:
        def generate_answer(self, query, chunks, **kwargs):
            source, answer = docs[query]
            assert chunks == [{"document_name": source, "text": answer}]
            return {"answer": answer, "sources": [source], "chunks_sent": 1}

    monkeypatch.setattr(socket.socket, "connect", no_dial)
    monkeypatch.setattr(socket.socket, "connect_ex", no_dial)
    monkeypatch.setattr(socket, "getaddrinfo", no_dial)
    monkeypatch.setattr(db, "connect", no_dial)
    monkeypatch.setattr(api, "RAGLEAP_API_KEY", "fixture-only")
    monkeypatch.setattr(api, "SHARED_KEY_DISABLED", False)
    monkeypatch.setattr(api.audit, "schedule", lambda *args: None)
    monkeypatch.setattr(chat.budget, "check_budget", lambda role: None)
    monkeypatch.setattr(chat, "_prepare", prepare)
    monkeypatch.setattr(chat, "GenerationService", FixtureGenerator)
    monkeypatch.setattr(chat, "record_trace", lambda **kwargs: None)

    def assert_grounded(response, query):
        assert response.status_code == 200
        payload = response.json()
        source, answer = docs[query]
        assert payload["sources"] == [source]
        assert payload["answer"] == answer
        assert payload["chunks_used"] == payload["chunks_sent"] == 1

    async def exercise():
        transport = httpx.ASGITransport(app=api.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test.invalid",
            headers={"X-API-Key": "fixture-only"},
        ) as client:
            async def ask(query):
                return await client.post("/chat", params={"question": query, "top_k": 1})

            in_flight = asyncio.create_task(ask("amber"))
            try:
                assert await asyncio.to_thread(entered.wait, 5)
                peer = await asyncio.wait_for(ask("teal"), timeout=5)
                assert_grounded(peer, "teal")
                health = await asyncio.wait_for(client.get("/health"), timeout=5)
                assert health.status_code == 200
                assert health.json() == {"status": "ok"}
                assert not in_flight.done()
            finally:
                release.set()
                failure = await asyncio.wait_for(in_flight, timeout=5)

            assert failure.status_code == 500
            assert failure.json() == {"detail": "Chat failed. See server logs for details."}
            assert synthetic_status not in failure.text
            fault_active.clear()
            assert_grounded(await asyncio.wait_for(ask("amber"), timeout=5), "amber")
            assert_grounded(await asyncio.wait_for(ask("teal"), timeout=5), "teal")

    asyncio.run(exercise())
    assert not outside_attempts
    assert any(synthetic_status in record.getMessage() for record in caplog.records)
