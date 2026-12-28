"""Upload handling: streaming save with size limit, content sniffing, hash dedup, versioning."""
import hashlib
import re
import shutil
import uuid
from datetime import date
from pathlib import Path
from typing import List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Document, DocumentVersion, IngestionJob
from app.roles import ACCESS_LEVELS
from app.services.parsing import UnsupportedFileType, detect_type
from app.settings import get_settings


def safe_filename(name: str) -> str:
    name = Path(name).name
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name).strip(" .")
    return name[:200] or "upload"


def _save_stream(fileobj, dest: Path, max_bytes: int) -> Tuple[str, int]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    size = 0
    with open(dest, "wb") as out:
        while chunk := fileobj.read(1024 * 1024):
            size += len(chunk)
            if size > max_bytes:
                out.close()
                dest.unlink(missing_ok=True)
                raise HTTPException(413, f"File exceeds {max_bytes // (1024 * 1024)} MB limit")
            h.update(chunk)
            out.write(chunk)
    if size == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "Empty file")
    return h.hexdigest(), size


def create_upload(
    db: Session,
    *,
    fileobj,
    filename: str,
    uploaded_by: str,
    access_level: Optional[str],
    title: Optional[str] = None,
    department: Optional[str] = None,
    tags: Optional[List[str]] = None,
    effective_date: Optional[date] = None,
    document_id: Optional[str] = None,
) -> Tuple[Document, DocumentVersion, IngestionJob]:
    s = get_settings()
    filename = safe_filename(filename)
    tmp = s.upload_dir / "tmp" / uuid.uuid4().hex
    digest, _size = _save_stream(fileobj, tmp, s.max_upload_bytes)
    try:
        try:
            _kind, mime = detect_type(tmp, filename)
        except UnsupportedFileType as exc:
            raise HTTPException(415, str(exc)) from exc

        existing = (
            db.query(DocumentVersion)
            .filter(DocumentVersion.content_hash == digest, DocumentVersion.status.in_(["pending", "active"]))
            .first()
        )
        if existing is not None:
            raise HTTPException(
                409,
                detail={"message": "Identical file already uploaded", "document_id": existing.document_id},
            )

        if document_id:
            doc = db.get(Document, document_id)
            if doc is None:
                raise HTTPException(404, "Document not found")
            if access_level:
                doc.access_level = access_level
            if title:
                doc.title = title
            if department is not None:
                doc.department = department
            if tags is not None:
                doc.tags = tags
            if effective_date is not None:
                doc.effective_date = effective_date
            doc.original_filename = filename
            doc.mime_type = mime
            next_version = max((v.version for v in doc.versions), default=0) + 1
        else:
            if access_level not in ACCESS_LEVELS:
                raise HTTPException(422, f"access_level must be one of {ACCESS_LEVELS}")
            doc = Document(
                title=title or Path(filename).stem,
                original_filename=filename,
                mime_type=mime,
                access_level=access_level,
                department=department,
                tags=tags or [],
                effective_date=effective_date,
                uploaded_by=uploaded_by,
            )
            db.add(doc)
            db.flush()
            next_version = 1

        dest = s.upload_dir / doc.id / f"v{next_version}" / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp), dest)

        ver = DocumentVersion(
            document_id=doc.id, version=next_version, content_hash=digest, storage_path=str(dest)
        )
        db.add(ver)
        db.flush()
        job = IngestionJob(document_id=doc.id, version_id=ver.id)
        db.add(job)
        db.commit()
        return doc, ver, job
    except Exception:
        db.rollback()
        tmp.unlink(missing_ok=True)
        raise
