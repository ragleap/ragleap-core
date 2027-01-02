"""Redis cache entries must be valid finite embedding vectors."""

import sys
from types import SimpleNamespace

import pytest

from ragleap.cache import RedisQueryEmbeddingCache


class _MemoryRedis:
    def __init__(self):
        self.values = {}

    @classmethod
    def from_url(cls, _url, decode_responses=False):
        return cls()

    def get(self, key):
        return self.values.get(key)

    def set(self, key, value, ex=None):
        self.values[key] = value

    def delete(self, key):
        self.values.pop(key, None)

    def scan(self, cursor=0, match=None, count=500):
        return 0, list(self.values)


def _cache(monkeypatch):
    monkeypatch.setitem(sys.modules, "redis", SimpleNamespace(Redis=_MemoryRedis))
    return RedisQueryEmbeddingCache("redis://localhost")


@pytest.mark.parametrize(
    "payload",
    [
        b"not-json",
        b'{"wrong":"shape"}',
        b"[]",
        b"[1,true]",
        b"[NaN]",
        b"[Infinity]",
        b'[1,"2"]',
    ],
)
def test_malformed_redis_entry_is_deleted_and_counted_as_miss(monkeypatch, payload):
    cache = _cache(monkeypatch)
    key = cache._key("query", "model")
    cache._client.values[key] = payload

    assert cache.get("query", "model") is None
    assert key not in cache._client.values
    assert cache.stats()["misses"] == 1
    assert cache.stats()["hits"] == 0


def test_valid_redis_entry_returns_finite_float_vector(monkeypatch):
    cache = _cache(monkeypatch)
    key = cache._key("query", "model")
    cache._client.values[key] = b"[1, 0.5]"

    assert cache.get("query", "model") == [1.0, 0.5]


@pytest.mark.parametrize("embedding", [[], [True], [float("nan")], [float("inf")], ["1"]])
def test_invalid_vector_is_not_written_to_redis(monkeypatch, embedding):
    cache = _cache(monkeypatch)

    with pytest.raises(ValueError, match="embedding must be a non-empty list of finite numbers"):
        cache.set("query", "model", embedding)
