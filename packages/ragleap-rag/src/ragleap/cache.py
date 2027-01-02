"""
Query embedding cache for ragleap-rag.
Caches embeddings for repeated identical queries (e.g. an FAQ-style
bot getting the same question multiple times) to avoid a redundant
embedding API call. In-memory only, per RagLeap instance - no new
dependency, no external cache service required.

Deliberately does NOT cache full answers: with conversation memory,
identical questions can legitimately produce different answers
depending on session history, so answer-level caching risks returning
stale or wrong responses. Caching the embedding step is always safe,
since an embedding is a pure function of (text, model).
"""
import hashlib
import logging
import math
import re
import threading
from collections import OrderedDict
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)
_REDIS_PREFIX_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9:._-]{0,127}\Z")


def _validate_positive_integer(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")


def _validated_embedding(value) -> Optional[List[float]]:
    if not isinstance(value, list) or not value:
        return None
    normalized = []
    for coordinate in value:
        if isinstance(coordinate, bool) or not isinstance(coordinate, (int, float)):
            return None
        try:
            number = float(coordinate)
        except (OverflowError, ValueError):
            return None
        if not math.isfinite(number):
            return None
        normalized.append(number)
    return normalized


class QueryEmbeddingCache:
    """Simple in-memory LRU cache for query embeddings."""

    def __init__(self, max_size: int = 1000):
        _validate_positive_integer("max_size", max_size)
        self.max_size = max_size
        self._store: OrderedDict[Tuple[str, str], List[float]] = OrderedDict()
        self.hits = 0
        self.misses = 0
        self._lock = threading.RLock()

    def _key(self, query: str, model: str) -> Tuple[str, str]:
        return (model, query)

    def get(self, query: str, model: str) -> Optional[List[float]]:
        key = self._key(query, model)
        with self._lock:
            if key in self._store:
                self._store.move_to_end(key)  # mark as recently used
                self.hits += 1
                return list(self._store[key])
            self.misses += 1
            return None

    def set(self, query: str, model: str, embedding: List[float]) -> None:
        key = self._key(query, model)
        with self._lock:
            self._store[key] = list(embedding)
            self._store.move_to_end(key)
            if len(self._store) > self.max_size:
                self._store.popitem(last=False)  # evict least recently used
                logger.debug("Cache full; evicted the least recently used query embedding.")

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self.hits = 0
            self.misses = 0

    def stats(self) -> dict:
        with self._lock:
            total = self.hits + self.misses
            hit_rate = round(self.hits / total, 4) if total > 0 else 0.0
            return {"hits": self.hits, "misses": self.misses, "hit_rate": hit_rate, "size": len(self._store)}


class RedisQueryEmbeddingCache:
    """
    Redis-backed query embedding cache - same interface as
    QueryEmbeddingCache (get/set/clear/stats), so RagLeap can use
    either interchangeably. Unlike the in-memory cache, this survives
    process restarts and is shared across multiple worker processes
    or Celery workers, which was a real, named limitation of the
    in-memory-only cache. Requires the 'redis' extra:
    pip install ragleap-rag[redis]

    Note on stats: hits/misses are tracked per-instance (in-process
    counters), not shared across processes via Redis itself - each
    worker sees only its own hit/miss counts, even though the
    underlying cached embeddings ARE shared. This is a deliberate
    simplification, not an oversight - a fully distributed hit-rate
    counter would need its own Redis key with atomic increments,
    which adds complexity for a metric that is mainly useful for
    local debugging anyway.
    """

    def __init__(self, redis_url: str, max_size: int = 1000, ttl_seconds: int = 86400, key_prefix: str = "ragleap:embcache:"):
        if not isinstance(key_prefix, str) or _REDIS_PREFIX_RE.fullmatch(key_prefix) is None:
            raise ValueError(
                "key_prefix must be 1-128 ASCII letters, digits, ':', '.', '_' or '-' "
                "and start with a letter or digit"
            )
        _validate_positive_integer("max_size", max_size)
        _validate_positive_integer("ttl_seconds", ttl_seconds)
        try:
            import redis
        except ImportError as e:
            raise ValueError("Redis caching requires the 'redis' extra — pip install ragleap-rag[redis]") from e

        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        self.key_prefix = key_prefix
        self._client = redis.Redis.from_url(redis_url, decode_responses=False)
        self.hits = 0
        self.misses = 0

    def _key(self, query: str, model: str) -> str:
        model_bytes = model.encode("utf-8")
        query_bytes = query.encode("utf-8")
        payload = len(model_bytes).to_bytes(8, "big") + model_bytes + query_bytes
        digest = hashlib.sha256(payload).hexdigest()
        return f"{self.key_prefix}{digest}"

    def get(self, query: str, model: str) -> Optional[List[float]]:
        import json
        key = self._key(query, model)
        raw = self._client.get(key)
        if raw is not None:
            try:
                embedding = _validated_embedding(json.loads(raw))
            except (TypeError, ValueError, RecursionError):
                embedding = None
            if embedding is not None:
                self.hits += 1
                return embedding
            self._client.delete(key)
            self.misses += 1
            return None
        self.misses += 1
        return None

    def set(self, query: str, model: str, embedding: List[float]) -> None:
        import json
        key = self._key(query, model)
        normalized = _validated_embedding(embedding)
        if normalized is None:
            raise ValueError("embedding must be a non-empty list of finite numbers")
        self._client.set(key, json.dumps(normalized, allow_nan=False), ex=self.ttl_seconds)

    def clear(self) -> None:
        cursor = 0
        while True:
            cursor, keys = self._client.scan(cursor=cursor, match=f"{self.key_prefix}*", count=500)
            if keys:
                self._client.delete(*keys)
            if cursor == 0:
                break
        self.hits = 0
        self.misses = 0

    def stats(self) -> dict:
        total = self.hits + self.misses
        hit_rate = round(self.hits / total, 4) if total > 0 else 0.0
        size = 0
        cursor = 0
        while True:
            cursor, keys = self._client.scan(cursor=cursor, match=f"{self.key_prefix}*", count=500)
            size += len(keys)
            if cursor == 0:
                break
        return {"hits": self.hits, "misses": self.misses, "hit_rate": hit_rate, "size": size}
