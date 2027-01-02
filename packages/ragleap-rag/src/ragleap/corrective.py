"""
Corrective retrieval: one retry when a caller-supplied grader rejects the retrieved chunks.

The grader is grader(query, chunks) -> bool. ragleap ships no grading model. Every step fails open: if the
grader, the rewrite or the second search fails, the first results are used.
"""
import logging
from typing import Callable, Dict, List, Optional, Tuple

from . import query_rewrite as _query_rewrite

logger = logging.getLogger(__name__)


def correct(
    query: str,
    chunks: List[Dict],
    grader: Callable[[str, List[Dict]], bool],
    generator,
    search: Callable[[str], Optional[List[Dict]]],
    top_k: int,
    record_cost: Callable[[Dict], None],
    override_provider=None,
) -> Tuple[List[Dict], Dict]:
    """Returns (chunks, info). search(text) retrieves for a rewritten text with the caller's filters."""
    info: Dict = {"triggered": False, "rewritten_query": None, "error": None}
    try:
        if grader(query, [dict(c) for c in chunks]):
            return chunks, info
    except Exception as e:
        logger.warning("Retrieval grader failed, keeping the first results (%s)", type(e).__name__)
        info["error"] = "grader_failed"
        return chunks, info

    info["triggered"] = True
    text, rewrite_result = _query_rewrite.hyde_document(generator, query, override_provider)
    if rewrite_result is not None:
        record_cost(rewrite_result)
    if not text or text == query:
        info["error"] = "rewrite_failed"
        return chunks, info
    info["rewritten_query"] = text

    try:
        second = search(text)
    except Exception as e:
        logger.warning("Corrective search failed, keeping the first results (%s)", type(e).__name__)
        second = None
    if second is None:
        info["error"] = "search_failed"
        return chunks, info
    return _query_rewrite.reciprocal_rank_fusion([chunks, second])[:top_k], info
