from unittest.mock import AsyncMock

import jwt
import pytest
from app.services import generation, retrieval
from app.services.generation import GenerationResult
from app.services.retrieval import RetrievalResult
from app.services.vectorstore import RetrievedChunk
from app.settings import get_settings

from tests.conftest import login


def test_login_and_me(client):
    h = login(client, "admin", "admin-password-1")
    assert client.get("/auth/me", headers=h).json() == {"username": "admin", "role": "admin"}


def test_login_rejects_bad_password(client):
    r = client.post("/auth/login", data={"username": "admin", "password": "nope"})
    assert r.status_code == 401


def test_startup_seeds_demo_documents_when_enabled(db_engine, monkeypatch):
    import app.main as main
    from fastapi.testclient import TestClient

    accepted_by = []
    monkeypatch.setattr(get_settings(), "enable_dev_seed", True)
    monkeypatch.setattr(
        main, "seed_demo_documents", lambda db, uploaded_by: accepted_by.append(uploaded_by) or []
    )

    with TestClient(main.app):
        pass

    assert accepted_by == ["admin"]


def test_endpoints_require_token(client):
    assert client.post("/query", json={"question": "hi"}).status_code == 401
    assert client.get("/documents").status_code == 401
    assert client.get("/audit").status_code == 401


def test_expired_and_forged_tokens_rejected(client):
    s = get_settings()
    forged = jwt.encode({"sub": "x", "role": "admin"}, "wrong-secret-wrong-secret-wrong-secret", algorithm="HS256")
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401
    expired = jwt.encode({"sub": "x", "role": "admin", "exp": 1}, s.jwt_secret, algorithm=s.jwt_algorithm)
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    bad_role = jwt.encode({"sub": "x", "role": "root"}, s.jwt_secret, algorithm=s.jwt_algorithm)
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {bad_role}"}).status_code == 401


def test_admin_only_endpoints_forbidden_for_other_roles(client, make_user):
    eng = make_user("eng1", "engineering")
    assert client.get("/documents", headers=eng).status_code == 403
    assert client.post("/users", json={"username": "zzz", "password": "password-12345", "role": "admin"}, headers=eng).status_code == 403
    assert client.get("/audit", headers=eng).status_code == 403


def _chunk(level="public"):
    return RetrievedChunk(
        id="1", text="Employees must report incidents within 24 hours.", score=4.2, document_id="doc1",
        title="Incident Policy", version=1, page=3, section_path="Reporting", access_level=level, source="ip.pdf",
    )


def test_query_uses_role_from_token_not_body(client, make_user, monkeypatch):
    seen = {}

    def fake_retrieve(question, role, top_k=None):
        seen["role"] = role
        return RetrievalResult(chunks=[_chunk()], search_query=question)

    monkeypatch.setattr(retrieval, "retrieve", fake_retrieve)
    monkeypatch.setattr(
        generation, "generate",
        AsyncMock(return_value=GenerationResult(answer="Report incidents within 24 hours.", guardrail_reason=None)),
    )
    pub = make_user("pub1", "public")
    r = client.post("/query", json={"question": "incident reporting?", "role": "admin"}, headers=pub)
    assert r.status_code == 200
    body = r.json()
    assert seen["role"] == "public"  # body "role" is ignored
    assert body["role_used"] == "public"
    assert body["grounded"] is True
    assert body["citations"][0]["title"] == "Incident Policy" and body["citations"][0]["page"] == 3
    assert body["request_id"] and r.headers["x-request-id"] == body["request_id"]


def test_query_no_chunks_returns_not_found_without_calling_llm(client, make_user, monkeypatch):
    monkeypatch.setattr(retrieval, "retrieve", lambda q, role, k=None: RetrievalResult(chunks=[], search_query=q))
    gen = AsyncMock()
    monkeypatch.setattr(generation, "generate", gen)
    h = make_user("pub2", "public")
    body = client.post("/query", json={"question": "anything"}, headers=h).json()
    assert body["grounded"] is False and body["citations"] == []
    assert "cannot find" in body["answer"].lower()
    gen.assert_not_called()


def test_query_guardrail_reason_propagates_and_hides_citations(client, make_user, monkeypatch):
    monkeypatch.setattr(
        retrieval, "retrieve", lambda q, role, k=None: RetrievalResult(chunks=[_chunk()], search_query=q)
    )
    monkeypatch.setattr(
        generation, "generate",
        AsyncMock(return_value=GenerationResult(answer="blocked", guardrail_reason="ungrounded_answer")),
    )
    h = make_user("pub3", "public")
    body = client.post("/query", json={"question": "q"}, headers=h).json()
    assert body["guardrail_triggered"] is True and body["guardrail_reason"] == "ungrounded_answer"
    assert body["grounded"] is False and body["citations"] == []


def test_query_is_audited(client, make_user, admin_headers, monkeypatch):
    monkeypatch.setattr(
        retrieval, "retrieve", lambda q, role, k=None: RetrievalResult(chunks=[_chunk()], search_query=q)
    )
    monkeypatch.setattr(
        generation, "generate", AsyncMock(return_value=GenerationResult(answer="ok", guardrail_reason=None))
    )
    h = make_user("aud1", "engineering")
    client.post("/query", json={"question": "what?"}, headers=h)
    rows = client.get("/audit", params={"action": "query"}, headers=admin_headers).json()
    assert rows and rows[0]["username"] == "aud1" and rows[0]["details"]["document_ids"] == ["doc1"]


@pytest.fixture()
def no_queue(monkeypatch):
    from app.api import documents

    sent = []
    monkeypatch.setattr(documents, "_enqueue", lambda job_id: sent.append(job_id))
    return sent


def test_upload_dedup_validation_and_job(client, admin_headers, no_queue):
    files = {"file": ("policy.txt", b"# Security\n\nAll laptops must use disk encryption at all times.\n", "text/plain")}
    r = client.post("/documents", files=files, data={"access_level": "engineering", "title": "Sec"}, headers=admin_headers)
    assert r.status_code == 202, r.text
    doc_id, job_id = r.json()["document_id"], r.json()["job_id"]
    assert no_queue == [job_id]
    assert client.get(f"/jobs/{job_id}", headers=admin_headers).json()["status"] == "queued"

    dup = client.post("/documents", files=files, data={"access_level": "public"}, headers=admin_headers)
    assert dup.status_code == 409 and dup.json()["detail"]["document_id"] == doc_id

    bad = client.post("/documents", files={"file": ("x.exe", b"\x00\x01MZ", "application/octet-stream")},
                      data={"access_level": "public"}, headers=admin_headers)
    assert bad.status_code == 415
    missing = client.post("/documents", files={"file": ("a.txt", b"hello world policy text here", "text/plain")}, headers=admin_headers)
    assert missing.status_code == 422
    invalid = client.post("/documents", files={"file": ("b.txt", b"another policy text body", "text/plain")},
                          data={"access_level": "root"}, headers=admin_headers)
    assert invalid.status_code == 422


def test_upload_size_limit(client, admin_headers, no_queue, monkeypatch):
    monkeypatch.setattr(get_settings(), "max_upload_mb", 0)
    r = client.post("/documents", files={"file": ("a.txt", b"x" * 10, "text/plain")},
                    data={"access_level": "public"}, headers=admin_headers)
    assert r.status_code == 413


def test_health_and_metrics(client):
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/health").json()["rbac_roles"] == ["public", "engineering", "admin"]
    assert "policyguard_queries_total" in client.get("/metrics/").text
