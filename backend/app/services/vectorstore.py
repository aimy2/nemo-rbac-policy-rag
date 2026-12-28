"""Qdrant access: collection management, upserts, hybrid (dense + sparse BM25) search.

Access control is enforced inside the Qdrant query via a payload filter on `access_level`;
it is never applied as a post-filter.
"""
import uuid
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from qdrant_client import QdrantClient, models

from app.services import embeddings
from app.settings import get_settings

_client: Optional[QdrantClient] = None


def get_client() -> QdrantClient:
    global _client
    if _client is None:
        _client = QdrantClient(url=get_settings().qdrant_url, timeout=30)
    return _client


@dataclass
class RetrievedChunk:
    id: str
    text: str
    score: float
    document_id: str
    title: str
    version: int
    page: Optional[int]
    section_path: str
    access_level: str
    source: str


def ensure_collection() -> None:
    s = get_settings()
    client = get_client()
    dim = embeddings.dense_dim()
    if not client.collection_exists(s.qdrant_collection):
        client.create_collection(
            collection_name=s.qdrant_collection,
            vectors_config={"dense": models.VectorParams(size=dim, distance=models.Distance.COSINE)},
            sparse_vectors_config={"sparse": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        for field, schema in (
            ("access_level", models.PayloadSchemaType.KEYWORD),
            ("document_id", models.PayloadSchemaType.KEYWORD),
            ("version", models.PayloadSchemaType.INTEGER),
        ):
            client.create_payload_index(s.qdrant_collection, field, schema)
        return
    info = client.get_collection(s.qdrant_collection)
    existing = info.config.params.vectors["dense"].size  # type: ignore[index]
    if existing != dim:
        raise RuntimeError(
            f"Collection '{s.qdrant_collection}' has dim {existing} but embedding model "
            f"'{s.embedding_model}' has dim {dim}. Use a new QDRANT_COLLECTION and re-ingest."
        )


def chunk_point_id(version_id: str, index: int) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{version_id}:{index}"))


def upsert_chunks(points_data: List[Dict[str, Any]], batch: int = 64) -> None:
    """points_data items: {id, embed_text, payload}."""
    s = get_settings()
    client = get_client()
    for i in range(0, len(points_data), batch):
        part = points_data[i : i + batch]
        texts = [p["embed_text"] for p in part]
        dense = embeddings.embed_dense(texts)
        sparse = embeddings.embed_sparse(texts)
        client.upsert(
            collection_name=s.qdrant_collection,
            points=[
                models.PointStruct(
                    id=p["id"],
                    vector={
                        "dense": d,
                        "sparse": models.SparseVector(indices=sp[0], values=sp[1]),
                    },
                    payload=p["payload"],
                )
                for p, d, sp in zip(part, dense, sparse)
            ],
            wait=True,
        )


def _doc_filter(document_id: str, exclude_version: Optional[int] = None) -> models.Filter:
    must = [models.FieldCondition(key="document_id", match=models.MatchValue(value=document_id))]
    must_not = []
    if exclude_version is not None:
        must_not.append(models.FieldCondition(key="version", match=models.MatchValue(value=exclude_version)))
    return models.Filter(must=must, must_not=must_not or None)


def delete_document_points(document_id: str, except_version: Optional[int] = None) -> None:
    get_client().delete(
        collection_name=get_settings().qdrant_collection,
        points_selector=models.FilterSelector(filter=_doc_filter(document_id, except_version)),
        wait=True,
    )


def set_document_payload(document_id: str, payload: Dict[str, Any]) -> None:
    get_client().set_payload(
        collection_name=get_settings().qdrant_collection,
        payload=payload,
        points=models.FilterSelector(filter=_doc_filter(document_id)),
        wait=True,
    )


def hybrid_search(question: str, allowed_levels: List[str], limit: int) -> List[RetrievedChunk]:
    s = get_settings()
    flt = models.Filter(
        must=[models.FieldCondition(key="access_level", match=models.MatchAny(any=allowed_levels))]
    )
    d = embeddings.embed_query_dense(question)
    sp_idx, sp_val = embeddings.embed_query_sparse(question)
    res = get_client().query_points(
        collection_name=s.qdrant_collection,
        prefetch=[
            models.Prefetch(query=d, using="dense", filter=flt, limit=limit),
            models.Prefetch(
                query=models.SparseVector(indices=sp_idx, values=sp_val),
                using="sparse",
                filter=flt,
                limit=limit,
            ),
        ],
        query=models.FusionQuery(fusion=models.Fusion.RRF),
        query_filter=flt,
        limit=limit,
        with_payload=True,
    )
    out: List[RetrievedChunk] = []
    for p in res.points:
        pl = p.payload or {}
        out.append(
            RetrievedChunk(
                id=str(p.id),
                text=pl.get("text", ""),
                score=float(p.score),
                document_id=pl.get("document_id", ""),
                title=pl.get("title", ""),
                version=int(pl.get("version", 0)),
                page=pl.get("page"),
                section_path=pl.get("section_path", ""),
                access_level=pl.get("access_level", ""),
                source=pl.get("source", ""),
            )
        )
    return out


def ping() -> bool:
    get_client().get_collections()
    return True
