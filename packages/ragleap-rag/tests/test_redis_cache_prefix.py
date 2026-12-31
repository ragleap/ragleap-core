"""Redis cache namespaces must be literal and bounded."""

import pytest

from ragleap.cache import RedisQueryEmbeddingCache


@pytest.mark.parametrize(
    "key_prefix",
    [
        "",
        "*",
        "tenant:*",
        "tenant:?",
        "tenant:[ab]",
        r"tenant\\*",
        "has space:",
        "x" * 129,
        None,
        5,
    ],
)
def test_unsafe_cache_prefix_is_rejected_before_redis_import(key_prefix):
    with pytest.raises(ValueError, match="key_prefix must be 1-128 ASCII"):
        RedisQueryEmbeddingCache("redis://localhost", key_prefix=key_prefix)
