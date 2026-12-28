from typing import List, Optional

import httpx
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db import get_db, get_engine
from app.models import AuditLog
from app.roles import ROLE_HIERARCHY
from app.schemas import AuditOut
from app.security import Principal, require_admin
from app.services import vectorstore
from app.settings import get_settings

router = APIRouter(tags=["ops"])


@router.get("/health/live")
def live():
    return {"status": "ok"}


def _check_db():
    with get_engine().connect() as c:
        c.execute(text("SELECT 1"))


def _check_redis():
    import redis

    redis.Redis.from_url(get_settings().redis_url, socket_connect_timeout=2).ping()


def _check_ollama():
    httpx.get(f"{get_settings().ollama_url}/api/tags", timeout=3).raise_for_status()


@router.get("/health/ready")
def ready():
    checks = {"postgres": _check_db, "qdrant": vectorstore.ping, "redis": _check_redis, "llm": _check_ollama}
    results, ok = {}, True
    for name, fn in checks.items():
        try:
            fn()
            results[name] = "ok"
        except Exception as exc:
            results[name] = f"error: {type(exc).__name__}"
            ok = False
    return JSONResponse({"status": "ok" if ok else "degraded", "checks": results}, status_code=200 if ok else 503)


@router.get("/health")
def health():
    """Backwards-compatible summary endpoint."""
    return {
        "status": "ok",
        "mode": "100% Local / Offline",
        "guardrails": "NVIDIA NeMo Guardrails (PII + injection + self-check input; groundedness + self-check output)",
        "rbac_roles": list(ROLE_HIERARCHY.keys()),
    }


@router.get("/audit", response_model=List[AuditOut])
def list_audit(
    action: Optional[str] = None,
    limit: int = 100,
    db: Session = Depends(get_db),
    _: Principal = Depends(require_admin),
):
    q = db.query(AuditLog)
    if action:
        q = q.filter(AuditLog.action == action)
    return q.order_by(AuditLog.id.desc()).limit(min(limit, 500)).all()
