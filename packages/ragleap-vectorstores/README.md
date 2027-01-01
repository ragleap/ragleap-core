# ragleap-vectorstores

Pluggable vector backends beyond [ragleap-rag](https://pypi.org/project/ragleap-rag/)'s
built-in 6 (PgVector, FAISS, Pinecone, Weaviate, Qdrant, Milvus).

This package is under active development - more backends will be added
over time. See the
[roadmap](https://github.com/ragleap/ragleap-core/wiki/Roadmap) for status.

## Security notice: orjson (December 2026)

`orjson` has critical vulnerabilities with no fixed release ([details](https://blog.trailofbits.com/2026/12/10/unpatched-critical-vulnerabilities-in-orjson/)). The `chroma` extra installs it, because `chromadb` depends on it, and upgrading does not help. If your application handles data from people you do not trust, consider another backend until `chromadb` or `orjson` fixes this.

## Available backends

| Backend | Extra | Notes |
|---|---|---|
| Chroma | `chroma` | Embedded/local via chromadb's PersistentClient - no server required. No native sparse/keyword search (`supports_sparse()` is `False`); hybrid search falls back to dense-only. |
| LanceDB | `lancedb` | Embedded/local via a directory path - no server required. Real upsert semantics via `merge_insert()`. No native sparse/keyword search enabled yet (`supports_sparse()` is `False`); hybrid search falls back to dense-only. Opt-in late interaction (multi-vector, MaxSim): `init_multivector_schema()`, `insert_chunk_multivector()` and `search_multivector()` on a separate table, with token vectors you supply. |
| Redis | `redis` | Requires a real running server - Redis Stack, or plain Redis with the RediSearch module loaded (no embedded/local mode). `init_schema()` checks for the module and raises a clear error if it's missing. Metadata filtering only supports `document_id` (RediSearch requires predeclared schema fields). No native sparse/keyword search enabled yet (`supports_sparse()` is `False`); hybrid search falls back to dense-only. |
| Upstash Vector | `upstash` | Managed serverless REST API - no embedded/local mode at all, and the index (fixed dimension, dense-vs-hybrid type) must already exist, created via the Upstash console; `init_schema()` verifies compatibility via `info()` rather than creating anything. Metadata filtering supports arbitrary multi-key filters natively (real SQL-like `filter=` string over a genuine JSON dict) - more flexible than Redis here. No native sparse/keyword search enabled yet (`supports_sparse()` is `False`); hybrid search falls back to dense-only. |
| OpenSearch | `opensearch` | Requires a real running OpenSearch instance (no embedded/local mode); uses OpenSearch's native k-NN vector search with the `lucene` engine (the `nmslib` engine is rejected on OpenSearch 3.0+). The document registry is a second OpenSearch index. Metadata filtering supports arbitrary term/range filters over any mapped field. No native sparse/keyword search enabled yet (`supports_sparse()` is `False`); hybrid search falls back to dense-only. |

## Design

Every backend here implements ragleap-rag's `VectorBackend` interface, so it
can be passed directly to `RagLeap(vector_backend=...)`. Each backend's real
client SDK is an optional extra - installing `ragleap-vectorstores` alone
pulls in no heavy dependencies beyond `ragleap-rag` itself.

## Install

```bash
pip install ragleap-vectorstores[chroma]
# or, with uv
uv add ragleap-vectorstores[chroma]

pip install ragleap-vectorstores[lancedb]
# or, with uv
uv add ragleap-vectorstores[lancedb]

pip install ragleap-vectorstores[opensearch]
# or, with uv
uv add ragleap-vectorstores[opensearch]
```

## Usage

```python
from ragleap_vectorstores import ChromaBackend

backend = ChromaBackend(persist_directory="./chroma_data")
```

```python
from ragleap_vectorstores import LanceDBBackend

backend = LanceDBBackend(uri="./lancedb_data")
```

```python
from ragleap_vectorstores import RedisBackend

# Requires a real Redis Stack instance (or plain Redis + the RediSearch
# module) - plain Redis alone has no vector search.
backend = RedisBackend(redis_url="redis://localhost:6379/0")
```

```python
from ragleap_vectorstores import UpstashBackend

# Requires a real Upstash Vector index, created via the Upstash console
# (console.upstash.com) as a pure DENSE index - no embedded/local mode.
backend = UpstashBackend(url="https://...upstash.io", token="...")
```

```python
from ragleap_vectorstores import OpenSearchBackend

# Requires a real running OpenSearch instance (e.g. http://localhost:9200) -
# no embedded/local mode. Pass http_auth=("user", "password") and
# use_ssl=True for a secured cluster.
backend = OpenSearchBackend(opensearch_url="http://localhost:9200")
```

For large ingestion jobs, `OpenSearchBackend.bulk_insert_chunks()` accepts an
iterable of chunk dictionaries with the same fields as `insert_chunk()`. It
uses bounded batches (default 500, maximum 1,000), returns an indexed count
and item-level failures with document/chunk identifiers, and defaults to
`refresh=False` for throughput. Pass `refresh=True` when the bulk-written
chunks must be searchable immediately. The existing `insert_chunk()` method
continues to refresh each write for read-after-write behavior. Input is
validated as it is consumed; if a later chunk is invalid after an earlier
batch was sent, that earlier batch may already be indexed because this method
is not atomic.

### Live OpenSearch bulk integration

The dedicated OpenSearch bulk integration workflow exercises representative
2.x (2.19.9) and 3.x (3.8.0) official server images with the same
`opensearch-py==3.2.0` client. The tests use the real backend and server,
covering successful indexing across batches, a server-rejected item among
successful items, immediate search visibility with `refresh=True`, and
explicit refresh after default unrefreshed writes. The matrix does not claim
coverage for every patch release, OpenSearch 1.x, future major versions, or
authenticated/managed clusters.

The ordinary test suite skips these tests unless explicitly enabled. To run
the live test locally, start an official OpenSearch image on a disposable
single-node development instance; **never use a production instance**.
From the repository root (Linux Docker; select either matrix version):

```bash
version=2.19.9
docker run --rm --name ragleap-opensearch-bulk -d \
  -p 127.0.0.1:9200:9200 \
  -e discovery.type=single-node \
  -e DISABLE_INSTALL_DEMO_CONFIG=true \
  -e DISABLE_SECURITY_PLUGIN=true \
  -e 'OPENSEARCH_JAVA_OPTS=-Xms1g -Xmx1g' \
  "opensearchproject/opensearch:$version"
# Wait for the local cluster to report yellow or green health.
curl --fail --max-time 5 'http://127.0.0.1:9200/_cluster/health?wait_for_status=yellow&timeout=3s'
python -m pip install -e packages/ragleap-rag -e 'packages/ragleap-vectorstores[test,opensearch]' 'opensearch-py==3.2.0'
RAGLEAP_OPENSEARCH_BULK_LIVE=1 RAGLEAP_OPENSEARCH_EXPECTED_VERSION="$version" \
  python -m pytest packages/ragleap-vectorstores/tests/test_opensearch_bulk_live.py -v
docker rm -f -v ragleap-opensearch-bulk
```

The live suite targets only loopback, validates the exact server version,
uses unique synthetic index names, and deletes only its own test indexes.
The CI workflow additionally bounds startup, request, and job durations and
removes its disposable container even on test failure. See the official
[Docker setup](https://docs.opensearch.org/latest/install-and-configure/install-opensearch/docker/)
for host prerequisites (including Linux `vm.max_map_count`).
