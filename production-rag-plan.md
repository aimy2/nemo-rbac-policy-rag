# PolicyGuard RAG — Production Readiness Plan

## Top-Level Overview

**Goal:** Turn the current prototype (single `backend/main.py`, PyPDF + Chroma + MiniLM, simulated roles, NeMo self-check input/output rails, no frontend, no tests) into an industry-style, fully self-hosted RAG for **real internal company policies** (PDF/DOCX/HTML/scanned) uploaded by admins with a per-document access level.

**Constraints (confirmed with user):**
- Fully on-prem: Ollama (or vLLM) for LLM, local embeddings, no data leaves the company.
- Docker Compose with Postgres, Qdrant, Redis.
- Auth: self-contained JWT now, behind an interface so Keycloak/OIDC can be swapped in later.
- Background ingestion: Redis + Celery worker.
- Keep NeMo Guardrails (existing `self check input` / `self check output` flows in `backend/config/rails.co`, `prompts.yml`, `config.yml`) and extend them.
- Keep the existing 3-tier role model (`public` < `engineering` < `admin`, see `ROLE_HIERARCHY` in `backend/main.py:23`) as the baseline ACL semantics.
- Sample PDFs in `data/` are test fixtures only; the real workflow is upload-driven.

**Target architecture (summary):**
UI (Streamlit) -> FastAPI (JWT, rate limit, audit) -> Postgres (users, documents, versions, ACL, audit) + Redis queue -> Celery worker (parse/OCR -> section-aware chunk -> embed -> upsert) -> Qdrant (dense + sparse/BM25 vectors, ACL payload) -> query pipeline (NeMo input rail -> query rewrite -> hybrid retrieve with ACL filter -> cross-encoder rerank -> generate -> NeMo output rails) -> response with citations.

**Known existing defect to fix along the way:** in `backend/main.py:171` the LLM context is built from unfiltered `results` instead of `filtered_results`, so the distance threshold does not affect the prompt.

**Approach:** Refactor the monolith into a package first (so each later sub-task is small and reviewable), then add capabilities in order: infra/data model -> auth -> ingestion -> retrieval -> guardrails -> observability -> UI -> evaluation/tests/CI. Each sub-task is independently implementable and leaves the app runnable.

**Non-goals:** Multi-tenant SaaS, Kubernetes manifests, cloud LLM providers, fine-tuning models.

---

## Sub-Tasks

### 1. Restructure backend into a package + config management
- **Intent:** Break up the monolith so later work does not pile into `main.py`; centralize settings.
- **Expected Outcomes:** `backend/app/` package with routers/services/settings; app still starts and `/health`, `/query` behave as before (with the filtered-context bug fixed); all config via env (pydantic-settings), no hardcoded URLs.
- **Todo List:**
  1. Create package layout: `app/main.py`, `app/settings.py`, `app/api/` (routers), `app/services/` (retrieval, generation, guardrails), `app/models/` (schemas).
  2. Move `QueryRequest/Citation/QueryResponse`, `/health`, `/query` into routers/services without behavior change.
  3. Fix context building to use `filtered_results`; remove duplicate empty-results branch (`main.py:160-167`).
  4. Replace `print()` and env handling (`main.py:14-21`) with settings + `logging`.
  5. Make Ollama `base_url` in `config.yml` env-driven (currently toggled by comment, lines 6-7).
  6. Update `Dockerfile` (copies only `main.py`, line 7) to copy the package; pin/clean `requirements.txt`.
- **Relevant Context:** `backend/main.py`, `backend/config/config.yml`, `backend/Dockerfile`, `backend/requirements.txt`, `docker-compose.yml`.
- **Status:** [x] complete

### 2. Infrastructure: Postgres, Qdrant, Redis in Docker Compose + data model
- **Intent:** Replace file-system/Chroma state with proper stores and a document registry.
- **Expected Outcomes:** `docker-compose.yml` runs api, worker, postgres, qdrant, redis (with healthchecks, volumes, non-root users, secrets via `.env`); Alembic migrations create tables: `users`, `documents`, `document_versions`, `ingestion_jobs`, `audit_log`.
- **Todo List:**
  1. Add services + healthchecks + `.env.example` to compose; keep Ollama reachable via `host.docker.internal`.
  2. Add SQLAlchemy models + Alembic; define document fields: title, original filename, content hash (sha256), mime type, access_level, version, status, uploaded_by, timestamps, tags/department/effective date.
  3. Add Qdrant client wrapper: collection creation with dense vector + sparse vector, payload indexes on `access_level`, `document_id`, `version`.
  4. Stop tracking `chroma_db/` (it is modified in git status); add to `.gitignore`; note migration is by re-ingest.
- **Relevant Context:** `docker-compose.yml`, `.gitignore`, `chroma_db/`.
- **Status:** [x] complete

### 3. Authentication, authorization, rate limiting
- **Intent:** Replace the client-supplied `role` field (README states it must be backed by trusted identity in production) with verified identity.
- **Expected Outcomes:** `/auth/login` issues JWT (role claim); `/query` and upload endpoints derive role from token, not request body; admin-only endpoints enforced; per-user/IP rate limits; auth provider hidden behind an interface so an OIDC/Keycloak validator can replace it.
- **Todo List:**
  1. Define `AuthProvider` interface + local JWT implementation (bcrypt, expiry, secret from env).
  2. FastAPI dependency `get_current_user` and `require_role(...)`; map role -> allowed `access_level`s using existing hierarchy.
  3. Remove `role` from `QueryRequest`; keep `role_used` in response from token.
  4. Seed admin user via CLI/env on startup; user create endpoint (admin).
  5. Rate limiting (e.g. slowapi with Redis backend); CORS configuration.
- **Relevant Context:** `ROLE_HIERARCHY` in `backend/main.py:23`; README security note.
- **Status:** [x] complete

### 4. Document ingestion pipeline (upload, parse, OCR, chunk, embed, index)
- **Intent:** Real-document ingestion as in industry: async, idempotent, versioned, with rich metadata and OCR.
- **Expected Outcomes:** Admin uploads a file via `POST /documents` with `access_level` + metadata; API stores file, creates document/job records, returns job id; Celery worker parses (PDF, DOCX, HTML, scanned via OCR), chunks by section/heading, embeds, upserts to Qdrant; duplicates (same hash) skipped; re-upload creates a new version and retires old chunks; `GET /jobs/{id}`, `GET /documents`, `DELETE /documents/{id}` work; the `/ingest` folder scan is replaced (optionally kept as a dev-only seed for `data/`).
- **Todo List:**
  1. File storage on a volume (upload size/type validation, mime sniffing, virus-scan hook placeholder not required).
  2. Parsers: choose a layout-aware parser (e.g. Docling or unstructured) for PDF/DOCX/HTML + Tesseract/OCR fallback for scanned pages; preserve page numbers and heading path.
  3. Section-aware chunking with token-based sizes, overlap, and metadata (`document_id`, `version`, `page`, `section_path`, `access_level`, `chunk_index`).
  4. Celery task with retries, status transitions (queued/parsing/embedding/indexed/failed), error recording.
  5. Content-hash dedup and versioning; delete-by-document in Qdrant on retire/delete.
  6. PII detection pass at ingestion (flag/mask policy configurable) — feeds guardrails task.
  7. Update Dockerfile(s) with OCR system deps; worker uses same image.
- **Relevant Context:** `/ingest` in `backend/main.py:76-120`; `data/` sample PDFs for smoke testing; chunk settings `main.py:103-107`.
- **Status:** [x] complete

### 5. Retrieval quality: embeddings, hybrid search, reranker, query rewriting
- **Intent:** Improve answer quality over the MiniLM + pure dense + raw-distance-threshold approach.
- **Expected Outcomes:** Stronger local embedding model (e.g. bge/e5 family, configurable); hybrid dense + sparse (BM25/SPLADE) retrieval in Qdrant with fusion (RRF); cross-encoder reranker over top-N; optional query rewrite/expansion; thresholds applied on reranker scores; ACL filter always applied in the Qdrant query (not post-filter); citations include document title, version, page, section.
- **Todo List:**
  1. Embedding service abstraction, model name in settings; document re-index requirement when changed (store `embedding_model` in payload/collection name).
  2. Hybrid query with Qdrant prefetch + fusion and `access_level` payload filter.
  3. Reranker service (sentence-transformers CrossEncoder, local) with top-N -> top-k.
  4. Query rewrite step using the local LLM (guarded by setting; skip for short/clear queries).
  5. Context assembly with token budget; extend `Citation` model (title, version, section, score).
  6. Replace `MAX_DISTANCE = 1.35` (`main.py:145`) with calibrated reranker threshold from settings.
- **Relevant Context:** `backend/main.py:29-31, 132-191`.
- **Status:** [x] complete

### 6. Extended NeMo Guardrails (keep existing rails)
- **Intent:** Preserve current input/output self-check rails and add retrieval-/RAG-specific rails.
- **Expected Outcomes:** Existing `self check input` and `self check output` still active; added rails for: jailbreak/prompt-injection (also on retrieved chunks), PII on input and output, groundedness/hallucination check of answer vs. retrieved context, off-topic handling; guardrail decisions returned in response (`guardrail_triggered`, reason) and logged to audit; replace brittle string matching for refusal detection (`main.py:203-207`) with explicit rail signals.
- **Todo List:**
  1. Review NeMo version features available (>=0.25 per requirements) and pick built-in rails vs custom Python actions.
  2. Add custom actions in `config/actions.py` (PII check, groundedness check using retrieved context).
  3. Update `rails.co`, `prompts.yml`, `config.yml` accordingly; use a lighter/separate model for self-check if latency requires.
  4. Pass retrieved context via rails context variables (`$relevant_chunks`) rather than a system message hack.
  5. Return structured guardrail result from the service layer.
- **Relevant Context:** `backend/config/rails.co`, `prompts.yml`, `config.yml`; `backend/main.py:193-210`.
- **Status:** [x] complete

### 7. Observability, audit trail, health
- **Intent:** Operability expected in production.
- **Expected Outcomes:** JSON structured logs with request id; audit_log rows for every query (user, role, question hash/text per policy, doc ids returned, guardrail outcomes, latency) and every upload/delete; Prometheus `/metrics` (latency per stage, retrieval counts, guardrail triggers, job status); `/health/live` and `/health/ready` checking Postgres, Qdrant, Redis, Ollama.
- **Todo List:**
  1. Logging config + request-id middleware.
  2. Audit writer service and admin `GET /audit` endpoint.
  3. Metrics instrumentation (prometheus-client) with stage timers.
  4. Readiness checks; update compose healthchecks.
- **Relevant Context:** current `/health` in `backend/main.py:66-73`.
- **Status:** [x] complete

### 8. Streamlit UI restored
- **Intent:** `frontend/app.py` was deleted (git status `D frontend/app.py`), but README still references it.
- **Expected Outcomes:** Login page, chat with citations and guardrail badges, admin pages for upload (with access level/metadata), document list/delete, ingestion job status; runs as a compose service.
- **Todo List:**
  1. Use `developing-with-streamlit` skill when implementing.
  2. Pages: login, chat, documents (admin), jobs (admin), audit (admin).
  3. API client with JWT in session state; Dockerfile + compose service.
- **Relevant Context:** README sections describing the UI; `docker-compose.yml`.
- **Status:** [x] complete

### 9. Evaluation harness
- **Intent:** Measure quality objectively on real documents rather than eyeballing.
- **Expected Outcomes:** `eval/` with golden-set format (question, expected doc/page, reference answer, role); script reporting retrieval metrics (hit@k, MRR, nDCG), RBAC leak test (lower roles never see higher-tier docs), and RAGAS-style generation metrics (faithfulness, answer relevancy, context precision/recall) using the local LLM as judge; results written to a report file.
- **Todo List:**
  1. Define golden-set schema + loader; user supplies Q&A from their real policies (template provided).
  2. Retrieval metric runner against the live API/service layer.
  3. RBAC/ACL leakage test cases.
  4. Generation metrics via RAGAS (or minimal custom equivalent if RAGAS conflicts with local-LLM setup).
  5. Report output + threshold gates usable in CI.
- **Relevant Context:** `data/` samples can seed a demo golden set.
- **Status:** [x] complete

### 10. Tests, CI, and documentation
- **Intent:** Safety net and reproducible build.
- **Expected Outcomes:** pytest unit tests (auth, ACL mapping, chunking, parsing, retrieval fusion with mocked stores) and integration tests (compose-backed or testcontainers) for upload -> index -> query -> ACL enforcement; GitHub Actions workflow running lint (ruff), type check, tests, and docker build; README rewritten for the new architecture, setup, and operations.
- **Todo List:**
  1. Test fixtures with small sample docs; mock LLM for unit tests.
  2. Integration test covering ACL leak scenario across roles.
  3. `.github/workflows/ci.yml`; ruff/mypy config.
  4. Update README (architecture, env vars, runbook, upgrade/re-index notes).
- **Relevant Context:** none exist today (no `tests/`, no CI); `README.md` is currently modified.
- **Status:** [x] complete
