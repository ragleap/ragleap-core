"""ragleap-memory: durable, tenant-scoped long-term memory for LLM applications.

Needs SQLite with FTS5. Not independently audited. See docs/threat-model.md."""
from ragleap_memory.model import (CONSOLIDATION_SOURCE, KINDS, TRUSTS, ConsolidateResult, EmbedderError, EmbedResult,
                                  ImportResult, InvalidEntryError, MemoryEntry, MemoryStoreError, NotFoundError,
                                  QuotaExceededError, SearchHit, SummarizerError, estimate_tokens)
from ragleap_memory.review import DuplicateProposalError, Proposal, ReviewQueue, text_hash
from ragleap_memory.sharded import ShardedStore
from ragleap_memory.sqlite_store import SCHEMA_VERSION, SQLiteStore

__version__ = "0.5.0"

__all__ = [
    "CONSOLIDATION_SOURCE", "ConsolidateResult", "EmbedResult", "EmbedderError", "ImportResult", "InvalidEntryError", "KINDS", "MemoryEntry", "MemoryStoreError", "NotFoundError", "QuotaExceededError",
    "SCHEMA_VERSION", "SQLiteStore", "SearchHit", "ShardedStore", "SummarizerError", "TRUSTS", "__version__", "estimate_tokens",
    "DuplicateProposalError", "Proposal", "ReviewQueue", "text_hash",
]
