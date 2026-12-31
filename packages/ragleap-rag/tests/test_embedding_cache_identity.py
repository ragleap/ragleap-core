"""Embedding cache identities include vector-affecting config, not secrets."""

from ragleap.embedding import EmbeddingConfig, EmbeddingService


def _service(provider="openai", dimensions=1536, base_url=None, api_key="example-api-key"):
    return EmbeddingService(
        EmbeddingConfig(
            provider=provider,
            model="same-model-label",
            dimensions=dimensions,
            base_url=base_url,
            api_key=api_key,
        )
    )


def test_identical_embedding_configs_have_the_same_cache_identity():
    first = _service(api_key="example-first-key")
    second = _service(api_key="example-second-key")

    assert first.cache_identity == second.cache_identity
    assert "example-first-key" not in first.cache_identity
    assert "example-second-key" not in second.cache_identity


def test_provider_dimensions_and_endpoint_change_cache_identity():
    baseline = _service()

    assert _service(provider="custom", base_url="https://embeddings.example.test/v1").cache_identity != baseline.cache_identity
    assert _service(dimensions=768).cache_identity != baseline.cache_identity
    assert _service(base_url="https://alternate.example.test/v1").cache_identity != baseline.cache_identity
