"""Ingestion service against a real (sqlite) DB with the vector store mocked."""
import pytest
from app.db import SessionLocal
from app.models import Document
from app.services import ingestion, uploads, vectorstore


class FakeStore:
    def __init__(self):
        self.points = []
        self.deleted = []

    def install(self, monkeypatch):
        monkeypatch.setattr(vectorstore, "ensure_collection", lambda: None)
        monkeypatch.setattr(vectorstore, "upsert_chunks", lambda pts: self.points.extend(pts))
        monkeypatch.setattr(
            vectorstore, "delete_document_points", lambda doc_id, except_version=None: self.deleted.append((doc_id, except_version))
        )


def _upload(db, content: bytes, name="p.md", **kw):
    import io

    return uploads.create_upload(
        db, fileobj=io.BytesIO(content), filename=name, uploaded_by="admin",
        access_level=kw.pop("access_level", "engineering"), **kw
    )


def test_ingest_versioning_retires_old_chunks(db_engine, monkeypatch):
    store = FakeStore()
    store.install(monkeypatch)
    db = SessionLocal()

    doc, v1, job1 = _upload(db, b"# Access\n\nUsers must use MFA for all remote access sessions. Contact a@b.com", title="Access")
    ingestion.run_ingestion(db, job1.id)
    db.refresh(doc)
    assert doc.status == "indexed" and doc.current_version == 1
    assert store.points and store.points[0]["payload"]["access_level"] == "engineering"
    assert store.points[0]["payload"]["section_path"] == "Access"
    assert v1.pii_flags == {"email": 1}

    doc2, v2, job2 = _upload(db, b"# Access\n\nUsers must use hardware MFA tokens for every remote session.", document_id=doc.id)
    assert doc2.id == doc.id and v2.version == 2
    ingestion.run_ingestion(db, job2.id)
    db.refresh(doc)
    db.refresh(v1)
    assert doc.current_version == 2 and v1.status == "retired" and v2.status == "active"
    assert store.deleted[-1] == (doc.id, 2)
    db.close()


def test_unparseable_file_marks_job_failed(db_engine, monkeypatch):
    from app.services.parsing import ParseError

    FakeStore().install(monkeypatch)
    db = SessionLocal()
    doc, ver, job = _upload(db, b"   \n\n  ", name="empty.md") if False else _upload(db, b"#\n", name="e.md")
    with pytest.raises(ParseError):
        ingestion.run_ingestion(db, job.id)
    ingestion.mark_failed(db, job.id, "ParseError: no text")
    db.refresh(job)
    db.refresh(doc)
    assert job.status == "failed" and doc.status == "failed"
    db.close()


def test_acl_change_endpoint_updates_vector_payload(client, admin_headers, monkeypatch):
    from app.api import documents

    monkeypatch.setattr(documents, "_enqueue", lambda j: None)
    calls = []
    monkeypatch.setattr(vectorstore, "set_document_payload", lambda doc_id, payload: calls.append((doc_id, payload)))
    r = client.post("/documents", files={"file": ("a.txt", b"Internal salary bands are confidential.", "text/plain")},
                    data={"access_level": "admin"}, headers=admin_headers)
    doc_id = r.json()["document_id"]
    db = SessionLocal()
    d = db.get(Document, doc_id)
    d.current_version = 1  # pretend it is indexed
    db.commit()
    db.close()
    p = client.patch(f"/documents/{doc_id}", json={"access_level": "public"}, headers=admin_headers)
    assert p.status_code == 200 and calls == [(doc_id, {"access_level": "public"})]
    assert client.patch(f"/documents/{doc_id}", json={"access_level": "root"}, headers=admin_headers).status_code == 422
