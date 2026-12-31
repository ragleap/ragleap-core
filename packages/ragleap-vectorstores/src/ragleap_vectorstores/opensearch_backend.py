"""
OpenSearch-backed vector storage for ragleap-vectorstores (opensearch-knn).

Live-verified against the actually installed opensearch-py==3.2.0 package
and a real local OpenSearch 3.8.0 instance (Docker, single-node) - the
index-creation mapping, insert/search calls, and score semantics below
were introspected and exercised for real before being written here, not
assumed from tutorials or documentation. Two things that differ from what
most OpenSearch k-NN tutorials show:

- The `nmslib` k-NN engine shown in most tutorials/docs is deprecated and
  is REJECTED at index-creation time on OpenSearch 3.0+ - live-verified:
  attempting `method.engine: "nmslib"` on this OpenSearch 3.8.0 instance
  raised `mapper_parsing_exception` with the message "nmslib engine is
  deprecated in OpenSearch and cannot be used for new index creation in
  OpenSearch from 3.0.0." `engine: "lucene"` (OpenSearch's current
  built-in default, no extra plugin required) is used here instead, and
  was live-verified end-to-end: index creation, insert, k-NN search, and
  correct nearest-neighbor ordering all succeeded with it.
- `Indices` is NOT importable directly as `from opensearchpy.client import
  Indices` - live-verified via real introspection of the installed
  package. It's accessed as the `.indices` attribute on an OpenSearch
  client instance (an `IndicesClient`), which is how this module uses it
  throughout (`self._client.indices.create(...)`, etc.).
- The k-NN score returned for `space_type: "cosinesimil"` (with the
  `lucene` engine) is NOT raw cosine similarity - live-verified by
  computing actual cosine similarity for the smoke-test vectors used
  during development and comparing to the score OpenSearch returned:
  the real relationship is `score = (1 + cosine_similarity) / 2`, i.e.
  OpenSearch maps a similarity in [-1, 1] onto a score in [0, 1]. This
  mirrors Upstash's "already normalized, don't reconvert" case rather
  than Chroma/Redis's distance-based case (1 - distance / 2) - documented here so it isn't
  silently double-converted later.

Design notes:
- opensearch_url is REQUIRED (e.g. "http://localhost:9200"). No embedded/
  local mode exists for OpenSearch - callers must point this at a real
  running OpenSearch instance with the opensearch-knn plugin available
  (bundled by default in the official Docker image).
- Unlike RedisBackend (which needs a SQLite sidecar for the document
  registry because Redis HASHes have no native ORDER BY/LIMIT-OFFSET),
  OpenSearch's own query DSL handles sorting/paging natively - so the
  document registry is stored as a second real OpenSearch index
  (`<index_name>_documents`) rather than a sidecar. This is a genuine
  capability difference from Redis, not just a stylistic choice.
- Metadata filtering: metadata_filter is applied as a `bool.filter` of `term`
  queries, but only on indexed fields (document_id, document_name, tenant_id,
  chunk_index, token_count). Other caller metadata is stored as an unindexed
  JSON string, so any other filter key raises ValueError instead of silently
  matching nothing. tenant_id is also stored as a keyword field and mapped on
  existing indexes when they are opened.
- insert_chunk/insert_document/delete_document all pass refresh=True.
  This trades a little indexing throughput for immediate read-after-write
  consistency, which matters for tests and for RagLeap's own
  insert-then-search usage pattern. bulk_insert_chunks() is opt-in and
  lets callers batch chunks with an explicit refresh choice.
- supports_sparse() returns False. OpenSearch *does* support real
  full-text/BM25 search via `match` queries on text-mapped fields, and
  even hybrid dense+sparse search via search pipelines, but neither
  surface has been implemented or tested here - same "don't claim a
  capability that isn't there" rule as every other backend in this
  package (LanceDB's tantivy note, Redis's TFIDF/BM25 note, Upstash's
  hybrid-index note).

Known limitations (stated honestly, not silently ignored):
- delete_document() issues a delete_by_query against the chunks index
  plus a direct delete against the documents-registry index; like
  RedisBackend's manual scan-then-delete, this is two real requests
  rather than one atomic operation.
"""
import datetime
import json
import logging
from typing import Dict, Iterable, List, Optional

from ragleap.vectorstores.base import VectorBackend
from ._validation import validate_top_k

logger = logging.getLogger(__name__)
MAX_BULK_BATCH_SIZE = 1000


class OpenSearchBackend(VectorBackend):
    def __init__(
        self,
        opensearch_url: str,
        index_name: str = "ragleap_idx",
        documents_index_name: Optional[str] = None,
        use_ssl: bool = False,
        verify_certs: bool = False,
        http_auth: Optional[tuple] = None,
        **client_kwargs,
    ):
        try:
            from opensearchpy import OpenSearch  # noqa: F401
        except ImportError as e:
            raise ImportError(
                "OpenSearchBackend requires the 'opensearch' extra: "
                "pip install ragleap-vectorstores[opensearch]"
            ) from e

        if not opensearch_url:
            raise ValueError(
                "OpenSearchBackend requires opensearch_url= - e.g. "
                "'http://localhost:9200'. This must point at a real "
                "running OpenSearch instance - there is no embedded/local "
                "mode for OpenSearch, unlike Chroma/LanceDB."
            )

        self.opensearch_url = opensearch_url
        self.index_name = index_name
        self.documents_index_name = documents_index_name or f"{index_name}_documents"
        self._dimensions = None

        parsed_host, parsed_port = self._parse_url(opensearch_url)
        from opensearchpy import OpenSearch

        self._client = OpenSearch(
            hosts=[{"host": parsed_host, "port": parsed_port}],
            http_auth=http_auth,
            use_ssl=use_ssl,
            verify_certs=verify_certs,
            **client_kwargs,
        )

    @staticmethod
    def _parse_url(url: str):
        # Minimal, dependency-free host:port parse - avoids pulling in
        # urllib for what is always a simple "http(s)://host:port" value.
        stripped = url.split("://", 1)[-1]
        host_part = stripped.split("/", 1)[0]
        if ":" in host_part:
            host, port = host_part.split(":", 1)
            return host, int(port)
        return host_part, 9200

    def init_schema(self, dimensions: int) -> None:
        self._dimensions = dimensions

        if not self._client.indices.exists(index=self.index_name):
            mapping = {
                "settings": {"index": {"knn": True}},
                "mappings": {
                    "properties": {
                        "embedding": {
                            "type": "knn_vector",
                            "dimension": dimensions,
                            "method": {
                                "name": "hnsw",
                                # REAL, LIVE-VERIFIED: "nmslib" is rejected
                                # on index creation from OpenSearch 3.0.0
                                # onward. "lucene" is the working, built-in
                                # replacement - see module docstring.
                                "engine": "lucene",
                                "space_type": "cosinesimil",
                            },
                        },
                        "document_id": {"type": "keyword"},
                        "document_name": {"type": "keyword"},
                        "tenant_id": {"type": "keyword"},
                        "chunk_index": {"type": "integer"},
                        "token_count": {"type": "integer"},
                        "text": {"type": "text"},
                        "metadata": {"type": "object", "enabled": False},
                    }
                },
            }
            self._client.indices.create(index=self.index_name, body=mapping)
            logger.info(
                f"OpenSearchBackend: created index '{self.index_name}' "
                f"(dimensions={dimensions}) at {self.opensearch_url}"
            )
        else:
            existing = self._client.indices.get_mapping(index=self.index_name)
            existing_dim = (
                existing.get(self.index_name, {})
                .get("mappings", {})
                .get("properties", {})
                .get("embedding", {})
                .get("dimension")
            )
            if existing_dim is not None and existing_dim != dimensions:
                raise RuntimeError(
                    f"OpenSearchBackend: index '{self.index_name}' already "
                    f"exists with dimension {existing_dim}, but this call "
                    f"requested dimension {dimensions}. Use a different "
                    f"index_name or a matching dimension."
                )
            try:
                self._client.indices.put_mapping(
                    index=self.index_name, body={"properties": {"tenant_id": {"type": "keyword"}}}
                )
            except Exception as e:  # a filter on an unmapped field matches nothing, so this stays safe
                logger.warning(f"OpenSearchBackend: could not add the tenant_id mapping to '{self.index_name}': {e}")
            logger.info(f"OpenSearchBackend: index '{self.index_name}' already exists, reusing it")

        if not self._client.indices.exists(index=self.documents_index_name):
            self._client.indices.create(
                index=self.documents_index_name,
                body={
                    "mappings": {
                        "properties": {
                            "filename": {"type": "keyword"},
                            "metadata": {"type": "object", "enabled": False},
                            "uploaded_at": {"type": "date"},
                        }
                    }
                },
            )
            logger.info(
                f"OpenSearchBackend: created documents-registry index "
                f"'{self.documents_index_name}' at {self.opensearch_url}"
            )

    def insert_document(self, document_id: str, filename: str, metadata: Dict) -> None:
        self._client.index(
            index=self.documents_index_name,
            id=document_id,
            body={
                "filename": filename,
                "metadata": json.dumps(metadata or {}),
                # utcnow() is deprecated on Python 3.12+, and datetime.UTC only
                # exists on Python 3.11+ (this package supports 3.10), so use
                # timezone.utc, which works on every supported version.
                "uploaded_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            },
            refresh=True,
        )

    def insert_chunk(
        self, document_id: str, document_name: str, chunk_index: int,
        text: str, token_count: int, embedding: List[float], metadata: Dict,
    ) -> None:
        chunk_id = f"{document_id}:{chunk_index}"
        self._client.index(
            index=self.index_name,
            id=chunk_id,
            body={
                "embedding": embedding,
                "document_id": document_id,
                "document_name": document_name,
                "chunk_index": chunk_index,
                "token_count": token_count or 0,
                "text": text,
                "metadata": json.dumps(metadata or {}),
                **({"tenant_id": str(metadata["tenant_id"])} if metadata and metadata.get("tenant_id") is not None else {}),
            },
            refresh=True,
        )

    def bulk_insert_chunks(
        self,
        chunks: Iterable[Dict],
        *,
        batch_size: int = 500,
        refresh: bool = False,
    ) -> Dict:
        """Index chunks through OpenSearch's bulk API in bounded batches.

        Each item has the same fields as ``insert_chunk``:
        ``document_id``, ``document_name``, ``chunk_index``, ``text``,
        ``token_count``, ``embedding``, and optional ``metadata``.
        Existing single-item methods keep their read-after-write refresh
        behavior. This opt-in bulk method defaults to no refresh; pass
        ``refresh=True`` when callers need immediate search visibility.

        Returns counts of successfully indexed chunks and item-level
        failures. A failure includes the document and chunk identifiers,
        status, and error type, but not the raw server error message.
        Transport-level failures raise from the OpenSearch client.

        Input is validated as it is consumed, not materialized in advance.
        If a later chunk is invalid after an earlier batch was sent, the
        earlier batch may already be indexed; this operation is not atomic.
        """
        if isinstance(batch_size, bool) or not isinstance(batch_size, int):
            raise TypeError("batch_size must be an integer")
        if not 1 <= batch_size <= MAX_BULK_BATCH_SIZE:
            raise ValueError(
                f"batch_size must be between 1 and {MAX_BULK_BATCH_SIZE}"
            )

        indexed = 0
        failures = []
        batch = []

        def send_batch(items):
            nonlocal indexed
            body = []
            for chunk in items:
                document_id = str(chunk["document_id"])
                chunk_index = chunk["chunk_index"]
                body.extend((
                    {"index": {"_index": self.index_name, "_id": f"{document_id}:{chunk_index}"}},
                    {
                        "embedding": chunk["embedding"],
                        "document_id": document_id,
                        "document_name": chunk["document_name"],
                        "chunk_index": chunk_index,
                        "token_count": chunk.get("token_count") or 0,
                        "text": chunk["text"],
                        "metadata": json.dumps(chunk.get("metadata") or {}),
                        **(
                            {"tenant_id": str(chunk["metadata"]["tenant_id"])}
                            if chunk.get("metadata") and chunk["metadata"].get("tenant_id") is not None
                            else {}
                        ),
                    },
                ))

            response = self._client.bulk(body=body, refresh=refresh)
            items_response = response.get("items")
            if not isinstance(items_response, list) or len(items_response) != len(items):
                raise RuntimeError(
                    "OpenSearch bulk response did not include one result per chunk"
                )

            for chunk, item_result in zip(items, items_response):
                result = (
                    item_result.get("index")
                    if isinstance(item_result, dict) and set(item_result) == {"index"}
                    else None
                )
                if not isinstance(result, dict):
                    failures.append({
                        "document_id": str(chunk["document_id"]),
                        "chunk_index": chunk["chunk_index"],
                        "status": None,
                        "error_type": "malformed_bulk_item",
                    })
                    continue

                error = result.get("error")
                status = result.get("status")
                valid_status = (
                    type(status) is int and 200 <= status < 300
                )
                if error or not valid_status:
                    if isinstance(error, dict) and isinstance(error.get("type"), str):
                        error_type = error["type"]
                    elif error:
                        error_type = type(error).__name__
                    else:
                        error_type = "unexpected_status"
                    failures.append({
                        "document_id": str(chunk["document_id"]),
                        "chunk_index": chunk["chunk_index"],
                        "status": status if type(status) is int else None,
                        "error_type": error_type,
                    })
                else:
                    indexed += 1

        for chunk in chunks:
            if not isinstance(chunk, dict):
                raise TypeError("each chunk must be a dictionary")
            missing = {
                "document_id", "document_name", "chunk_index",
                "text", "token_count", "embedding",
            } - chunk.keys()
            if missing:
                raise ValueError(f"chunk is missing required fields: {sorted(missing)}")
            metadata = chunk.get("metadata")
            if metadata is not None and not isinstance(metadata, dict):
                raise TypeError("chunk metadata must be a dictionary")
            if isinstance(chunk["chunk_index"], bool) or not isinstance(chunk["chunk_index"], int):
                raise TypeError("chunk_index must be an integer")
            batch.append(chunk)
            if len(batch) == batch_size:
                send_batch(batch)
                batch = []

        if batch:
            send_batch(batch)

        return {"indexed": indexed, "failures": failures}

    def search_dense(self, embedding: List[float], top_k: int, metadata_filter: Optional[Dict] = None) -> List[Dict]:
        validate_top_k(top_k)
        if not embedding:
            return []

        knn_query = {"embedding": {"vector": embedding, "k": top_k}}

        if metadata_filter:
            # OpenSearch's query DSL supports arbitrary term filters over
            # any mapped field - unlike RedisBackend, every key passed in
            # metadata_filter is used, not just document_id.
            allowed = {"document_id", "document_name", "tenant_id", "chunk_index", "token_count"}
            unknown = sorted(set(metadata_filter) - allowed)
            if unknown:
                raise ValueError(
                    f"OpenSearchBackend can only filter by {sorted(allowed)}, got {unknown}: other metadata is "
                    "stored unindexed, so such a filter would silently match nothing"
                )
            filters = [{"term": {key: value}} for key, value in metadata_filter.items()]
            query_body = {
                "size": top_k,
                "query": {
                    "bool": {
                        "must": [{"knn": knn_query}],
                        "filter": filters,
                    }
                },
            }
        else:
            query_body = {"size": top_k, "query": {"knn": knn_query}}

        result = self._client.search(index=self.index_name, body=query_body)

        results = []
        for hit in result["hits"]["hits"]:
            src = hit["_source"]
            results.append({
                "chunk_id": hit["_id"],
                "text": src.get("text", ""),
                # REAL, LIVE-VERIFIED (derived from actual smoke-test
                # scores, not assumed from docs): the score for
                # space_type="cosinesimil" with engine="lucene" is
                # (1 + cosine_similarity) / 2, already normalized into
                # [0, 1] - used directly, same as Upstash, NOT converted
                # via "1 - distance / 2" the way Chroma/Redis are.
                "similarity_score": round(float(hit["_score"]), 4),
                "document_id": src.get("document_id"),
                "document_name": src.get("document_name"),
                "chunk_index": int(src.get("chunk_index", 0)),
            })
        return results

    def supports_sparse(self) -> bool:
        return False

    def list_documents(self, limit: int, offset: int) -> List[Dict]:
        query_body = {
            "size": limit,
            "from": offset,
            "sort": [{"uploaded_at": {"order": "desc"}}],
            "query": {"match_all": {}},
        }
        result = self._client.search(index=self.documents_index_name, body=query_body)

        results = []
        for hit in result["hits"]["hits"]:
            src = hit["_source"]
            doc_id = hit["_id"]
            count_result = self._client.count(
                index=self.index_name,
                body={"query": {"term": {"document_id": doc_id}}},
            )
            results.append({
                "document_id": doc_id,
                "filename": src.get("filename"),
                "uploaded_at": src.get("uploaded_at"),
                "metadata": json.loads(src.get("metadata", "{}")),
                "chunk_count": count_result.get("count", 0),
            })
        return results

    def delete_document(self, document_id: str) -> bool:
        self._client.delete_by_query(
            index=self.index_name,
            body={"query": {"term": {"document_id": document_id}}},
            refresh=True,
        )
        try:
            self._client.delete(index=self.documents_index_name, id=document_id, refresh=True)
            return True
        except Exception:
            return False

    def get_document_metadata(self, document_id: str) -> Optional[Dict]:
        try:
            result = self._client.get(index=self.documents_index_name, id=document_id)
            return json.loads(result["_source"].get("metadata") or "{}")
        except Exception:
            return None

    def get_document_filename(self, document_id: str) -> Optional[str]:
        try:
            result = self._client.get(index=self.documents_index_name, id=document_id)
            return result["_source"].get("filename")
        except Exception:
            return None
