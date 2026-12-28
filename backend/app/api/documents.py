import shutil
from datetime import date
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from sqlalchemy.orm import Session

from app.db import get_db
from app.limiter import limiter
from app.models import Document, IngestionJob
from app.roles import ACCESS_LEVELS
from app.schemas import DocumentDetail, DocumentOut, DocumentPatch, JobOut, UploadAccepted
from app.security import Principal, require_admin
from app.services import audit, metrics, uploads, vectorstore
from app.settings import get_settings
from app.worker.celery_app import celery_app

router = APIRouter(tags=["documents"])
_s = get_settings()


def _enqueue(job_id: str) -> None:
    celery_app.send_task("ingest_job", args=[job_id])


def _parse_tags(tags: Optional[str]) -> Optional[List[str]]:
    if tags is None:
        return None
    return [t.strip() for t in tags.split(",") if t.strip()]


@router.post("/documents", response_model=UploadAccepted, status_code=202)
@limiter.limit(_s.rate_limit_upload)
def upload_document(
    request: Request,
    file: UploadFile = File(...),
    access_level: Optional[str] = Form(None),
    title: Optional[str] = Form(None),
    department: Optional[str] = Form(None),
    tags: Optional[str] = Form(None, description="comma separated"),
    effective_date: Optional[date] = Form(None),
    document_id: Optional[str] = Form(None, description="set to upload a new version of this document"),
    db: Session = Depends(get_db),
    admin: Principal = Depends(require_admin),
):
    if access_level is not None and access_level not in ACCESS_LEVELS:
        raise HTTPException(422, f"access_level must be one of {ACCESS_LEVELS}")
    doc, ver, job = uploads.create_upload(
        db,
        fileobj=file.file,
        filename=file.filename or "upload",
        uploaded_by=admin.username,
        access_level=access_level,
        title=title,
        department=department,
        tags=_parse_tags(tags),
        effective_date=effective_date,
        document_id=document_id,
    )
    _enqueue(job.id)
    metrics.UPLOADS.inc()
    audit.record(
        db, admin, "document_upload",
        {"document_id": doc.id, "version": ver.version, "filename": doc.original_filename,
         "access_level": doc.access_level, "sha256": ver.content_hash},
    )
    return UploadAccepted(document_id=doc.id, version=ver.version, job_id=job.id)


@router.post("/documents/seed", response_model=List[UploadAccepted], status_code=202)
def seed_sample_documents(db: Session = Depends(get_db), admin: Principal = Depends(require_admin)):
    """Dev only: ingest data/{public,engineering,admin}/* using the folder name as access level."""
    if not _s.enable_dev_seed:
        raise HTTPException(404, "Seeding disabled (set ENABLE_DEV_SEED=true)")
    accepted: List[UploadAccepted] = []
    for level in ACCESS_LEVELS:
        folder = _s.data_dir / level
        if not folder.is_dir():
            continue
        for path in sorted(p for p in folder.iterdir() if p.is_file()):
            try:
                with open(path, "rb") as fh:
                    doc, ver, job = uploads.create_upload(
                        db, fileobj=fh, filename=path.name, uploaded_by=admin.username, access_level=level
                    )
            except HTTPException as exc:
                if exc.status_code in (409, 415):
                    continue  # already ingested / unsupported
                raise
            _enqueue(job.id)
            accepted.append(UploadAccepted(document_id=doc.id, version=ver.version, job_id=job.id))
    return accepted


@router.get("/documents", response_model=List[DocumentOut])
def list_documents(db: Session = Depends(get_db), _: Principal = Depends(require_admin)):
    return db.query(Document).order_by(Document.created_at.desc()).all()


@router.get("/documents/{document_id}", response_model=DocumentDetail)
def get_document(document_id: str, db: Session = Depends(get_db), _: Principal = Depends(require_admin)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    return doc


@router.patch("/documents/{document_id}", response_model=DocumentOut)
def patch_document(
    document_id: str,
    body: DocumentPatch,
    db: Session = Depends(get_db),
    admin: Principal = Depends(require_admin),
):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    changes = body.model_dump(exclude_unset=True)
    if "access_level" in changes and changes["access_level"] not in ACCESS_LEVELS:
        raise HTTPException(422, f"access_level must be one of {ACCESS_LEVELS}")
    for k, v in changes.items():
        setattr(doc, k, v)
    db.commit()
    payload = {}
    if "access_level" in changes:
        payload["access_level"] = doc.access_level
    if "title" in changes:
        payload["title"] = doc.title
    if "department" in changes:
        payload["department"] = doc.department
    if "tags" in changes:
        payload["tags"] = doc.tags
    if payload and doc.current_version:
        vectorstore.set_document_payload(doc.id, payload)
    audit.record(db, admin, "document_update", {"document_id": doc.id, "changes": {k: str(v) for k, v in changes.items()}})
    return doc


@router.delete("/documents/{document_id}", status_code=204)
def delete_document(document_id: str, db: Session = Depends(get_db), admin: Principal = Depends(require_admin)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "Document not found")
    vectorstore.ensure_collection()
    vectorstore.delete_document_points(doc.id)
    title = doc.title
    db.delete(doc)
    db.commit()
    shutil.rmtree(Path(_s.upload_dir) / document_id, ignore_errors=True)
    audit.record(db, admin, "document_delete", {"document_id": document_id, "title": title})


@router.get("/jobs", response_model=List[JobOut])
def list_jobs(
    status: Optional[str] = None,
    limit: int = 50,
    db: Session = Depends(get_db),
    _: Principal = Depends(require_admin),
):
    q = db.query(IngestionJob)
    if status:
        q = q.filter(IngestionJob.status == status)
    return q.order_by(IngestionJob.created_at.desc()).limit(min(limit, 200)).all()


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: str, db: Session = Depends(get_db), _: Principal = Depends(require_admin)):
    job = db.get(IngestionJob, job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job
