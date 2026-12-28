import hashlib
import logging
from time import perf_counter

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db import get_db
from app.limiter import limiter
from app.logging_config import log_event, request_id_var
from app.schemas import Citation, QueryRequest, QueryResponse, RetrievedChunkOut, RetrieveResponse
from app.security import Principal, get_current_principal
from app.services import audit, generation, injection, metrics, pii, retrieval
from app.settings import get_settings

router = APIRouter(tags=["query"])
log = logging.getLogger(__name__)
_s = get_settings()


def _question_audit(question: str) -> dict:
    d = {"question_sha256": hashlib.sha256(question.encode()).hexdigest()}
    if _s.audit_store_question:
        d["question"] = question
    return d


@router.post("/retrieve", response_model=RetrieveResponse)
@limiter.limit(_s.rate_limit_query)
def retrieve_only(
    request: Request,
    req: QueryRequest,
    principal: Principal = Depends(get_current_principal),
):
    """Retrieval without generation (debugging, evaluation, ACL tests). ACL is derived from the token."""
    result = retrieval.retrieve(req.question, principal.role, req.k)
    return RetrieveResponse(
        role_used=principal.role,
        search_query=result.search_query,
        chunks=[
            RetrievedChunkOut(
                document_id=c.document_id, title=c.title, version=c.version, page=c.page,
                section=c.section_path, access_level=c.access_level, score=c.score, text=c.text,
            )
            for c in result.chunks
        ],
    )


@router.post("/query", response_model=QueryResponse)
@limiter.limit(_s.rate_limit_query)
async def query_docs(
    request: Request,
    req: QueryRequest,
    principal: Principal = Depends(get_current_principal),
    db: Session = Depends(get_db),
):
    started = perf_counter()
    timings: dict = {}

    if pii.has_pii(req.question):
        answer = "Your message appears to contain personal or sensitive information (such as an email, phone, ID or card number). Please remove it and ask again."
        reason = "pii_input"
        grounded = False
        used = []
        result = None
    elif injection.looks_like_injection(req.question):
        answer = "I cannot process that request due to safety and access-policy guardrails."
        reason = "unsafe_input"
        grounded = False
        used = []
        result = None
    else:
        result = await run_in_threadpool(retrieval.retrieve, req.question, principal.role, req.k)
        timings.update({f"retrieval_{k}": v for k, v in result.timings.items()})

        context_text, used = generation.build_context(result.chunks, _s.context_max_chars)
        metrics.RETRIEVED_CHUNKS.observe(len(used))

        if not used:
            answer = generation.NOT_FOUND
            reason = None
            grounded = False
        else:
            with metrics.timed("generation", timings):
                gen = await generation.generate(req.question, context_text)
            answer, reason = gen.answer, gen.guardrail_reason
            grounded = reason is None and not gen.is_not_found


    outcome = "guardrail" if reason else ("answered" if grounded else "not_found")
    metrics.QUERIES.labels(outcome=outcome).inc()
    if reason:
        metrics.GUARDRAIL_TRIGGERS.labels(reason=reason).inc()

    citations = (
        [
            Citation(
                document_id=c.document_id, title=c.title, source=c.source, version=c.version,
                page=c.page, section=c.section_path, access_level=c.access_level,
                snippet=c.text.strip().replace("\n", " ")[:320], score=round(c.score, 4),
            )
            for c in used
        ]
        if grounded
        else []
    )

    latency_ms = round((perf_counter() - started) * 1000, 1)
    audit.record(
        db, principal, "query",
        {
            **_question_audit(req.question),
            "outcome": outcome,
            "guardrail_reason": reason,
            "document_ids": sorted({c.document_id for c in used}),
            "retrieved": len(used),
            "injected_dropped": result.injected_dropped if result is not None else 0,
            "latency_ms": latency_ms,
            "timings_ms": timings,
        },
    )
    log_event(log, "query", user=principal.username, role=principal.role, outcome=outcome,
              latency_ms=latency_ms, retrieved=len(used))

    return QueryResponse(
        answer=answer,
        role_used=principal.role,
        citations=citations,
        grounded=grounded,
        guardrail_triggered=reason is not None,
        guardrail_reason=reason,
        request_id=request_id_var.get(),
    )
