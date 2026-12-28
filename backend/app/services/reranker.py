"""Cross-encoder reranking (local, ONNX via fastembed)."""
from functools import lru_cache
from typing import List

from app.services.vectorstore import RetrievedChunk
from app.settings import get_settings


@lru_cache
def _model():
    from fastembed.rerank.cross_encoder import TextCrossEncoder

    return TextCrossEncoder(model_name=get_settings().reranker_model)


def rerank(query: str, chunks: List[RetrievedChunk]) -> List[RetrievedChunk]:
    """Return chunks sorted by cross-encoder score (descending); `score` is replaced by that score."""
    if not chunks:
        return []
    scores = list(_model().rerank(query, [c.text for c in chunks]))
    for c, sc in zip(chunks, scores):
        c.score = float(sc)
    return sorted(chunks, key=lambda c: c.score, reverse=True)
