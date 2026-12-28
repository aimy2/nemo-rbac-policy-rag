"""Local embedding models (fastembed / ONNX, no network after the first model download)."""
from functools import lru_cache
from typing import List, Tuple

from app.settings import get_settings

SparseVec = Tuple[List[int], List[float]]


@lru_cache
def _dense():
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=get_settings().embedding_model)


@lru_cache
def _sparse():
    from fastembed import SparseTextEmbedding

    return SparseTextEmbedding(model_name=get_settings().sparse_model)


def dense_dim() -> int:
    from fastembed import TextEmbedding

    name = get_settings().embedding_model
    for m in TextEmbedding.list_supported_models():
        if m["model"] == name:
            return int(m["dim"])
    return len(next(iter(_dense().embed(["probe"]))))


def embed_dense(texts: List[str]) -> List[List[float]]:
    return [v.tolist() for v in _dense().embed(texts)]


def embed_sparse(texts: List[str]) -> List[SparseVec]:
    return [(e.indices.tolist(), e.values.tolist()) for e in _sparse().embed(texts)]


def embed_query_dense(text: str) -> List[float]:
    return next(iter(_dense().query_embed(text))).tolist()


def embed_query_sparse(text: str) -> SparseVec:
    e = next(iter(_sparse().query_embed(text)))
    return e.indices.tolist(), e.values.tolist()
