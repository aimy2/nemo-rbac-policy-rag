"""Ingestion: parse -> chunk -> PII scan -> embed -> upsert -> retire older versions."""
import logging
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import Document, DocumentVersion, IngestionJob
from app.services import chunking, parsing, pii, vectorstore
from app.settings import get_settings

log = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def mark_failed(db: Session, job_id: str, error: str) -> None:
    job = db.get(IngestionJob, job_id)
    if job is None:
        return
    ver = db.get(DocumentVersion, job.version_id)
    doc = db.get(Document, job.document_id)
    job.status = "failed"
    job.error = error[:4000]
    job.finished_at = _now()
    if ver is not None:
        ver.status = "failed"
    if doc is not None and doc.current_version == 0:
        doc.status = "failed"
    db.commit()


def run_ingestion(db: Session, job_id: str) -> None:
    s = get_settings()
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise ValueError(f"Unknown job {job_id}")
    ver = db.get(DocumentVersion, job.version_id)
    doc = db.get(Document, job.document_id)
    if ver is None or doc is None:
        raise parsing.ParseError("Document was deleted before ingestion ran")

    job.status = "parsing"
    job.attempts += 1
    job.error = None
    db.commit()

    path = Path(ver.storage_path)
    kind, _mime = parsing.detect_type(path, doc.original_filename)
    parsed = parsing.parse_document(
        path,
        kind,
        ocr_enabled=s.ocr_enabled,
        ocr_min_chars=s.ocr_min_chars_per_page,
        ocr_dpi=s.ocr_dpi,
    )
    chunks = chunking.chunk_blocks(parsed.blocks, s.chunk_size, s.chunk_overlap)
    if not chunks:
        raise parsing.ParseError("Document produced no chunks")

    pii_totals: dict = {}
    for c in chunks:
        for k, n in pii.scan(c.text).items():
            pii_totals[k] = pii_totals.get(k, 0) + n

    job.status = "embedding"
    db.commit()

    vectorstore.ensure_collection()
    points = []
    for c in chunks:
        points.append(
            {
                "id": vectorstore.chunk_point_id(ver.id, c.index),
                "embed_text": f"{doc.title}\n{c.section_path}\n{c.text}".strip(),
                "payload": {
                    "text": c.text,
                    "document_id": doc.id,
                    "version": ver.version,
                    "title": doc.title,
                    "source": doc.original_filename,
                    "page": c.page,
                    "section_path": c.section_path,
                    "chunk_index": c.index,
                    "access_level": doc.access_level,
                    "department": doc.department,
                    "tags": doc.tags or [],
                    "effective_date": doc.effective_date.isoformat() if doc.effective_date else None,
                    "content_hash": ver.content_hash,
                    "embedding_model": s.embedding_model,
                },
            }
        )
    vectorstore.upsert_chunks(points)
    # Only after the new version is fully indexed do we drop older versions (no retrieval gap).
    vectorstore.delete_document_points(doc.id, except_version=ver.version)

    for old in doc.versions:
        if old.id != ver.id and old.status == "active":
            old.status = "retired"
    ver.status = "active"
    ver.chunk_count = len(chunks)
    ver.page_count = parsed.page_count
    ver.embedding_model = s.embedding_model
    ver.pii_flags = pii_totals
    doc.current_version = ver.version
    doc.status = "indexed"
    job.status = "indexed"
    job.finished_at = _now()
    db.commit()
    log.info(
        "ingested document",
        extra={"extra_fields": {"document_id": doc.id, "version": ver.version, "chunks": len(chunks),
                                "ocr_pages": parsed.ocr_pages, "pii": pii_totals}},
    )
