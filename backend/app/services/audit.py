import logging
from typing import Optional

from sqlalchemy.orm import Session

from app.logging_config import request_id_var
from app.models import AuditLog
from app.security import Principal

log = logging.getLogger(__name__)


def record(db: Session, principal: Optional[Principal], action: str, details: dict) -> None:
    """Best-effort audit write: never breaks the user request."""
    try:
        db.add(
            AuditLog(
                request_id=request_id_var.get(),
                user_id=principal.user_id if principal else None,
                username=principal.username if principal else None,
                role=principal.role if principal else None,
                action=action,
                details=details,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        log.exception("failed to write audit log")
