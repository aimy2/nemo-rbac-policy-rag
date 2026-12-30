import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import make_asgi_app
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.api import auth, documents, ops, query
from app.db import SessionLocal
from app.limiter import limiter
from app.logging_config import log_event, new_request_id, request_id_var, setup_logging
from app.security import ensure_bootstrap_admin
from app.services.demo_seed import seed_demo_documents
from app.settings import get_settings

log = logging.getLogger("policyguard")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    setup_logging(s.log_level)
    s.upload_dir.mkdir(parents=True, exist_ok=True)
    db = SessionLocal()
    try:
        ensure_bootstrap_admin(db)
        if s.enable_dev_seed:
            accepted = seed_demo_documents(db, s.bootstrap_admin_username)
            log_event(log, "demo_seed", accepted=len(accepted))
    finally:
        db.close()
    log_event(log, "startup", env=s.env, llm=s.llm_model, embedding=s.embedding_model)
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="PolicyGuard RAG", version="2.0.0", lifespan=lifespan)

    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or new_request_id()
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["x-request-id"] = rid
        if request.url.path not in ("/health/live", "/metrics"):
            log_event(
                log, "request", method=request.method, path=request.url.path,
                status=response.status_code, ms=round((time.perf_counter() - start) * 1000, 1),
                request_id=rid,
            )
        return response

    app.include_router(ops.router)
    app.include_router(auth.router)
    app.include_router(documents.router)
    app.include_router(query.router)
    app.mount("/metrics", make_asgi_app())
    return app


app = create_app()
