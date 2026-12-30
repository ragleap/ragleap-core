"""Provider exceptions must not leak raw details into embedding logs."""

import logging

from ragleap.embedding import EmbeddingConfig, EmbeddingService


def _service():
    return EmbeddingService(
        EmbeddingConfig(
            provider="gemini",
            model="text-embedding-test",
            dimensions=3,
            api_key="test-key-not-used",
        )
    )


def test_single_embedding_failure_logs_only_provider_and_exception_type(caplog):
    service = _service()
    service._embed_gemini = lambda _text: (_ for _ in ()).throw(
        RuntimeError("private-response-token")
    )

    with caplog.at_level(logging.ERROR, logger="ragleap.embedding"):
        assert service.embed_text("private input text") is None

    assert "gemini" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "private-response-token" not in caplog.text
    assert "private input text" not in caplog.text


def test_batch_embedding_failure_logs_only_provider_and_exception_type(caplog):
    service = _service()
    service._embed_batch_gemini = lambda _texts: (_ for _ in ()).throw(
        RuntimeError("private-response-token")
    )

    with caplog.at_level(logging.ERROR, logger="ragleap.embedding"):
        assert service.embed_batch(["private input text"]) == [None]

    assert "gemini" in caplog.text
    assert "RuntimeError" in caplog.text
    assert "private-response-token" not in caplog.text
    assert "private input text" not in caplog.text
