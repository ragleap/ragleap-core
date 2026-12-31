"""Provider exceptions must not leak raw details into embedding logs."""

import logging

from ragleap.embedding import EmbeddingConfig, EmbeddingService

_REAL_EMBED_TEXT = EmbeddingService.embed_text
_REAL_EMBED_BATCH = EmbeddingService.embed_batch


def _service():
    return EmbeddingService(
        EmbeddingConfig(
            provider="gemini",
            model="text-embedding-test",
            dimensions=3,
            api_key="test-key-not-used",
        )
    )


def test_single_embedding_failure_logs_only_provider_and_exception_type(caplog, monkeypatch):
    service = _service()

    def fail(_text):
        raise RuntimeError("private-response-token")

    monkeypatch.setattr(service, "_embed_gemini", fail)

    with caplog.at_level(logging.ERROR, logger="ragleap.embedding"):
        assert _REAL_EMBED_TEXT(service, "private input text") is None

    assert "gemini" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "private-response-token" not in caplog.text
    assert "private input text" not in caplog.text


def test_batch_embedding_failure_logs_only_provider_and_exception_type(caplog, monkeypatch):
    service = _service()

    def fail(_texts):
        raise RuntimeError("private-response-token")

    monkeypatch.setattr(service, "_embed_batch_gemini", fail)

    with caplog.at_level(logging.ERROR, logger="ragleap.embedding"):
        assert _REAL_EMBED_BATCH(service, ["private input text"]) == [None]

    assert "gemini" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "private-response-token" not in caplog.text
    assert "private input text" not in caplog.text
