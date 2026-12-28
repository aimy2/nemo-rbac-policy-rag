import logging

from app.db import SessionLocal
from app.services import ingestion
from app.services.parsing import ParseError, UnsupportedFileType
from app.worker.celery_app import celery_app

log = logging.getLogger(__name__)

MAX_RETRIES = 3


@celery_app.task(bind=True, name="ingest_job", max_retries=MAX_RETRIES)
def ingest_job(self, job_id: str) -> str:
    db = SessionLocal()
    try:
        ingestion.run_ingestion(db, job_id)
        return "indexed"
    except (ParseError, UnsupportedFileType) as exc:
        db.rollback()
        ingestion.mark_failed(db, job_id, f"{type(exc).__name__}: {exc}")
        return "failed"
    except Exception as exc:
        db.rollback()
        log.exception("ingestion error (attempt %s)", self.request.retries + 1)
        if self.request.retries >= MAX_RETRIES:
            ingestion.mark_failed(db, job_id, f"{type(exc).__name__}: {exc}")
            return "failed"
        raise self.retry(exc=exc, countdown=15 * 2**self.request.retries) from exc
    finally:
        db.close()
