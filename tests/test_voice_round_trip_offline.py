"""Offline Voice channel composition checks for the live-test work in #11.

Only the provider responses and application boundaries are fake. This does
not verify speech recognition, real RAG generation, speech quality or Twilio.
"""
import asyncio
import base64
import json
import struct
from unittest.mock import MagicMock, patch

import pytest
import requests

from channels.voice import audio as voice_audio
from channels.voice import router as voice_router
from test_voice_providers import (
    FakeWS, LOUD_FRAME, QUIET_FRAME, _assert_utterance_arrives, _mu_law_reference,
    _stt_events,
)


@pytest.mark.parametrize("stt_outcome", ["success", "empty", "http-error"])
def test_whisper_transcript_reaches_rag_and_openai_tts_media(stt_outcome):
    """Exercise the actual handler and both HTTP adapters, without live HTTP."""
    greeting, question, answer = (
        "Welcome to the synthetic test.",
        "What is the synthetic store number?",
        "The synthetic store number is seven.",
    )
    cfg = {
        "bot_name": "Fixture", "custom_greeting": greeting,
        "stt_provider": "whisper", "tts_provider": "openai",
        "stt_api_key": "example-test-key", "tts_api_key": "example-test-key",
        "tts_voice": "nova",
    }
    # Distinct, made-up waveforms at OpenAI's declared PCM sample rate. The
    # integer 3:1 sample grid and companded amplitude are independently checked.
    samples = {greeting: [2300] * 480, answer: [-6400] * 720}
    calls = []

    def post(url, **kwargs):
        assert kwargs["headers"]["Authorization"] == "Bearer example-test-key"
        response = MagicMock()
        if url == "https://api.openai.com/v1/audio/transcriptions":
            _assert_utterance_arrives(
                (url, kwargs), LOUD_FRAME * 20 + QUIET_FRAME * 20,
                "Whisper round-trip utterance",
            )
            assert kwargs["data"] == {"model": "whisper-1"}
            calls.append(("stt", None))
            response.json.return_value = {"text": question if stt_outcome == "success" else ""}
            if stt_outcome == "http-error":
                response.raise_for_status.side_effect = requests.HTTPError("synthetic error")
        elif url == "https://api.openai.com/v1/audio/speech":
            payload = kwargs["json"]
            assert payload["model"] == "tts-1"
            assert payload["response_format"] == "pcm"
            assert payload["voice"] == "nova"
            text = payload["input"]
            calls.append(("tts", text))
            pcm = samples[text]
            response.content = struct.pack(f"<{len(pcm)}h", *pcm)
        else:
            pytest.fail(f"unexpected offline provider URL: {url!r}")
        return response

    ws = FakeWS(_stt_events())
    escalation = MagicMock(return_value=None)
    tools = {"escalate_to_owner": MagicMock(handler=escalation)}
    with patch.object(voice_router, "get_voice_config", return_value=cfg), \
         patch.object(voice_router, "TOOL_REGISTRY", tools), \
         patch.object(voice_router, "resolve_role", return_value="support") as resolve, \
         patch.object(voice_router, "ask", return_value={"answer": answer, "role_memory_ids": []}) as ask, \
         patch.object(voice_router, "record_last_reply") as record, \
         patch.object(voice_router, "call_n8n_workflows") as workflows, \
         patch.object(voice_audio.requests, "post", side_effect=post):
        asyncio.run(voice_router.handle_call(ws))

    texts = [greeting]
    assert calls[:2] == [("tts", greeting), ("stt", None)]
    if stt_outcome == "success":
        texts.append(answer)
        assert calls[2:] == [("tts", answer)]
        escalation.assert_called_once_with(channel="voice", target="sid-stt", message_text=question)
        resolve.assert_called_once_with("voice", question)
        ask.assert_called_once_with(question, role="support")
        record.assert_called_once_with("voice", "sid-stt", [])
        workflows.assert_called_once_with(channel="voice", message=question, ai_reply=answer)
    else:
        assert len(calls) == 2
        for boundary in (escalation, resolve, ask, record, workflows):
            boundary.assert_not_called()

    messages = [json.loads(payload) for payload in ws.sent]
    assert [m["event"] for m in messages] == ["media", "mark"] * len(texts)
    assert all(m["streamSid"] == "sid-stt" for m in messages)
    assert all(m["mark"] == {"name": "reply-done"} for m in messages[1::2])
    table = _mu_law_reference()
    for message, text in zip(messages[::2], texts):
        data = base64.b64decode(message["media"]["payload"], validate=True)
        expected = samples[text][::3]
        assert len(data) == len(expected)
        decoded = [table[code] for code in data]
        assert all(abs(actual - wanted) <= 260 for actual, wanted in zip(decoded, expected))
    assert not ws.events
