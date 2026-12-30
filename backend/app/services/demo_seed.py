from typing import List

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.roles import ACCESS_LEVELS
from app.schemas import UploadAccepted
from app.services.uploads import create_upload
from app.settings import get_settings
from app.worker.celery_app import celery_app


def seed_demo_documents(db: Session, uploaded_by: str) -> List[UploadAccepted]:
    settings = get_settings()
    accepted: List[UploadAccepted] = []
    for level in ACCESS_LEVELS:
        folder = settings.data_dir / level
        if not folder.is_dir():
            continue
        for path in sorted(p for p in folder.iterdir() if p.is_file()):
            try:
                with open(path, "rb") as fileobj:
                    _, version, job = create_upload(
                        db,
                        fileobj=fileobj,
                        filename=path.name,
                        uploaded_by=uploaded_by,
                        access_level=level,
                    )
            except HTTPException as exc:
                if exc.status_code in (409, 415):
                    continue
                raise
            celery_app.send_task("ingest_job", args=[job.id])
            accepted.append(
                UploadAccepted(document_id=job.document_id, version=version.version, job_id=job.id)
            )
    return accepted
