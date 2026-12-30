"""Query embedding cache limits must be valid before use."""

import sys
from types import SimpleNamespace

import pytest

from ragleap.cache import QueryEmbeddingCache, RedisQueryEmbeddingCache


@pytest.mark.parametrize("max_size", [0, -1, True, False, 1.5, None])
def test_memory_cache_rejects_invalid_capacity(max_size):
    with pytest.raises(ValueError, match="max_size must be a positive integer"):
        QueryEmbeddingCache(max_size=max_size)


@pytest.mark.parametrize("max_size", [0, -1, True, 1.5, None])
def test_redis_cache_rejects_invalid_capacity_before_import(max_size):
    with pytest.raises(ValueError, match="max_size must be a positive integer"):
        RedisQueryEmbeddingCache("redis://localhost", max_size=max_size)


@pytest.mark.parametrize("ttl_seconds", [0, -1, True, 1.5, None])
def test_redis_cache_rejects_invalid_ttl_before_import(ttl_seconds):
    with pytest.raises(ValueError, match="ttl_seconds must be a positive integer"):
        RedisQueryEmbeddingCache("redis://localhost", ttl_seconds=ttl_seconds)


def test_valid_redis_cache_limits_are_passed_to_client(monkeypatch):
    class FakeRedis:
        @classmethod
        def from_url(cls, _url, decode_responses=False):
            return cls()

    monkeypatch.setitem(sys.modules, "redis", SimpleNamespace(Redis=FakeRedis))
    cache = RedisQueryEmbeddingCache(
        "redis://localhost", max_size=20, ttl_seconds=3600, key_prefix="test:"
    )

    assert cache.max_size == 20
    assert cache.ttl_seconds == 3600
