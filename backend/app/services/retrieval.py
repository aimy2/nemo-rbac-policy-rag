"""Retrieval pipeline: (rewrite) -> hybrid search with ACL filter -> injection filter -> rerank -> cut-off."""
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from app.roles import allowed_levels
from app.services import injection, metrics, reranker, rewrite, vectorstore
from app.services.vectorstore import RetrievedChunk
from app.settings import get_settings

log = logging.getLogger(__name__)


@dataclass
class RetrievalResult:
    chunks: List[RetrievedChunk]
    search_query: str
    injected_dropped: int = 0
    timings: Dict[str, float] = field(default_factory=dict)


def select_chunks(
    chunks: List[RetrievedChunk], *, top_k: int, use_reranker: bool, min_score: float
) -> List[RetrievedChunk]:
    """Pure post-processing of a scored candidate list (separated for unit testing)."""
    if use_reranker:
        chunks = [c for c in chunks if c.score >= min_score]
    return chunks[:top_k]


def retrieve(question: str, role: str, top_k: Optional[int] = None) -> RetrievalResult:
    s = get_settings()
    top_k = top_k or s.retrieval_top_k
    timings: Dict[str, float] = {}

    with metrics.timed("rewrite", timings):
        query = rewrite.maybe_rewrite(question)

    with metrics.timed("search", timings):
        candidates = vectorstore.hybrid_search(query, allowed_levels(role), s.retrieval_top_n)

    safe = [c for c in candidates if not injection.looks_like_injection(c.text)]
    dropped = len(candidates) - len(safe)
    if dropped:
        log.warning("dropped %d retrieved chunks that look like prompt injection", dropped)

    if s.enable_reranker:
        with metrics.timed("rerank", timings):
            safe = reranker.rerank(query, safe)

    chosen = select_chunks(safe, top_k=top_k, use_reranker=s.enable_reranker, min_score=s.rerank_min_score)
    return RetrievalResult(chunks=chosen, search_query=query, injected_dropped=dropped, timings=timings)
