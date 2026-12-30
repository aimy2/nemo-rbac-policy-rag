
# PolicyGuard RAG

A self-hosted, production-style RAG system for **internal company policy documents**. Admins upload PDF, DOCX, HTML, TXT or scanned files with a per-document access level. Employees ask questions and get grounded, cited answers. Access control is enforced inside the vector search, and NVIDIA NeMo Guardrails check every request. Nothing leaves your network: the LLM runs on Ollama (or any compatible local server) and all models run locally.

## Screenshots

<img width="1812" height="793" alt="PolicyGuard interface" src="https://github.com/user-attachments/assets/2a08e748-829a-4b59-ab1c-096e7d2a6744" />

<img width="1791" height="515" alt="PolicyGuard interface" src="https://github.com/user-attachments/assets/60eb4431-20e6-43bc-97ad-59274c523359" />

## Architecture

```text
                    ┌────────────┐   JWT    ┌──────────────────────────────────────────┐
  Streamlit UI ───▶ │  FastAPI   │ ───────▶ │ Postgres: users, documents, versions,    │
                    │  (api)     │          │ ingestion jobs, audit log                │
                    └─────┬──────┘          └──────────────────────────────────────────┘
          upload          │ query
              ┌───────────┴──────────────┐
              ▼                          ▼
        Redis queue               Retrieval pipeline
              │                   (query rewrite*) → Qdrant hybrid search (dense + BM25, RRF)
              ▼                   with ACL payload filter → injection filter → cross-encoder rerank
      Celery worker                       │
  parse (PDF/DOCX/HTML/TXT, OCR)          ▼
  → section-aware chunking        NeMo Guardrails + Ollama
  → PII scan → embed → Qdrant       input:  PII check, prompt-injection check, self-check input
                                  output: groundedness check, self-check output
                                          │
                                          ▼  cited answer, audit row, metrics
```
`*` optional, off by default.

| Concern | Implementation |
| --- | --- |
| API | FastAPI, JWT auth (`app/security.py`), slowapi rate limits (Redis), request-id middleware |
| Auth | Local users + JWT behind an `AuthProvider` interface, so Keycloak/OIDC can replace it by implementing `verify_token` |
| Metadata / registry | Postgres + Alembic migrations |
| Vector store | Qdrant, with dense and sparse (BM25) vectors, fused with RRF |
| Embeddings | `BAAI/bge-small-en-v1.5` via fastembed (ONNX, no PyTorch). Configurable. |
| Reranker | Cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2` via fastembed. Configurable. |
| Parsing | PyMuPDF (heading detection, header/footer removal), Tesseract OCR for scanned pages, python-docx, BeautifulSoup |
| Chunking | Section-aware (never crosses a heading); each chunk keeps page and section path |
| Guardrails | NeMo Guardrails plus direct PII and prompt-injection prechecks: `check pii input`, `check prompt injection`, `self check input`, `check groundedness`, `self check output` (`backend/config`) |
| LLM | Ollama, default `gemma4:e4b` (`LLM_MODEL`, `OLLAMA_URL`) |
| Observability | JSON logs, `/metrics` (Prometheus), `/health/live`, `/health/ready`, `audit_log` table and `GET /audit` |
| UI | Streamlit: login, chat with citations and guardrail badges, admin upload, documents, jobs, audit |

### Access control model
Roles are `public` < `engineering` < `admin`. A document's `access_level` is set at upload and can be changed later (the vector payload is updated in place). The user's role comes **only from the verified JWT**, never from the request body. The filter is applied inside the Qdrant query, not after it.

### Document lifecycle
1. `POST /documents` (admin): streamed to disk with a size limit, content-sniffed, SHA-256 deduplicated (409 on an identical file), then a job is queued (202).
2. The worker parses, chunks, scans for PII, embeds and upserts. Failures are retried with backoff for transient errors. Parse errors fail the job with the reason recorded.
3. Uploading again with `document_id` creates **version N+1**. Older chunks are removed only after the new version is fully indexed, so there is no retrieval gap.
4. `DELETE /documents/{id}` removes the vectors, the registry rows and the stored files.

## Quick start

Requirements: Docker, and Ollama with the model pulled on the host (`ollama pull gemma4:e4b`) or the bundled `ollama` compose profile.

```bash
cp .env.example .env        # set POSTGRES_PASSWORD, JWT_SECRET (>=32 chars), BOOTSTRAP_ADMIN_PASSWORD
docker compose up --build
```
- UI: http://localhost:8501 (sign in as the bootstrap admin)
- API docs: http://localhost:8000/docs
- Metrics: http://localhost:8000/metrics

The first build downloads the models and bakes them into the image, so the running stack works offline.
With `ENABLE_DEV_SEED=true`, API startup automatically indexes the fictional Sakura documents in `data/{public,engineering,admin}/`; repeated restarts skip already-indexed files. This setting is enabled in `.env.example` for the local portfolio demo only. Set it to `false` in production. Queries still require the configured Ollama model to be available.

### Verified baseline

The current implementation has been verified with the local Compose stack and sample PDFs:

- the API, worker, frontend, Postgres, Qdrant and Redis services are healthy;
- the NIST AI RMF smoke query returns a grounded answer with citations;
- no-answer, PII and prompt-injection queries return their expected responses;
- the live ACL integration suite passes;
- the 30 backend unit tests and 4 evaluation metric tests pass.

These checks cover the sample corpus only. Retrieval thresholds and answer quality still need calibration with real internal documents and a 50+ question golden set.

Fully offline LLM in Compose: `docker compose --profile ollama up -d`, then set `OLLAMA_URL=http://ollama:11434` in `.env` and run `docker compose exec ollama ollama pull gemma4:e4b`.

### Loading your documents
Use the **Upload** tab in the UI, or the API:
```bash
TOKEN=$(curl -s -d "username=admin&password=$ADMIN_PW" localhost:8000/auth/login | jq -r .access_token)
curl -H "Authorization: Bearer $TOKEN" -F file=@hr-policy.pdf -F access_level=engineering \
     -F department=HR -F tags=leave,benefits localhost:8000/documents
curl -H "Authorization: Bearer $TOKEN" localhost:8000/jobs      # watch ingestion
```
Create users with `POST /users` (admin) to test each role. The Sakura demo documents are explicitly fictional: public workplace policies are available to every role, engineering project plans and client proposals are available to engineering and admin, and the partnerships and compensation document is admin-only. Startup seeding can also be triggered manually with `POST /documents/seed` when `ENABLE_DEV_SEED=true`.

## Main API
| Endpoint | Role | Purpose |
| --- | --- | --- |
| `POST /auth/login` | – | OAuth2 password form, returns a JWT |
| `POST /query` | any | `{question, k?}` → answer, citations (title, version, page, section), `grounded`, `guardrail_triggered`, `guardrail_reason`, `request_id` |
| `POST /retrieve` | any | Retrieval only (no LLM), for debugging, evaluation and ACL tests |
| `POST/GET/PATCH/DELETE /documents` | admin | Upload, list, change metadata or access level, delete |
| `GET /jobs`, `GET /jobs/{id}` | admin | Ingestion status |
| `POST/GET /users` | admin | User management |
| `GET /audit` | admin | Audit trail (queries, uploads, logins, changes) |
| `GET /health/live`, `/health/ready`, `/metrics` | – | Probes and Prometheus |

## Guardrails
- **Input:** direct PII and prompt-injection checks run before retrieval. `check pii input` blocks messages containing an email, phone, SSN, card (Luhn-checked) or IBAN. `check prompt injection` blocks direct injection patterns. `self check input` remains the original LLM-based check for injection and harmful requests.
- **Retrieval:** chunks that look like prompt injection (indirect injection) are dropped before they reach the LLM. This is a regex heuristic.
- **Output:** `check groundedness` blocks answers whose content words are not supported by the retrieved context (lexical heuristic, threshold `GROUNDEDNESS_MIN_OVERLAP`). `self check output` is the original LLM-based check. PII in answers is masked (`MASK_PII_IN_OUTPUT`).
- The response reports which rail fired in `guardrail_reason`: `pii_input`, `unsafe_input`, `ungrounded_answer` or `unsafe_output`.

## Configuration
All settings are environment variables (see `backend/app/settings.py`). The important ones:

| Variable | Default | Notes |
| --- | --- | --- |
| `JWT_SECRET` | – | Required in prod, >= 32 chars |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Changing it requires a new `QDRANT_COLLECTION` and a re-ingest (the app refuses to start on a dimension mismatch) |
| `RETRIEVAL_TOP_N` / `RETRIEVAL_TOP_K` | 30 / 5 | Candidates before rerank / chunks passed to the LLM |
| `RERANK_MIN_SCORE` | -3.0 | Cross-encoder cut-off. **Calibrate with the eval harness.** |
| `ENABLE_QUERY_REWRITE` | false | Local-LLM expansion of short queries |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | 1000 / 150 | Characters |
| `OCR_ENABLED` | true | Tesseract on pages with almost no text layer |
| `RATE_LIMIT_QUERY` etc. | `30/minute` | Per user (or IP) |
| `AUDIT_STORE_QUESTION` | true | When false only a SHA-256 of the question is stored |

## Evaluation
`eval/run_eval.py` runs a golden set against the live API and reports hit@k, MRR, nDCG, context precision and recall, **ACL leak count**, refusal rate on out-of-scope questions, and (with `--generate --judge-model`) LLM-judged faithfulness, answer relevancy and correctness. It also prints the top reranker score for relevant versus out-of-scope questions, which you use to set `RERANK_MIN_SCORE`.

```bash
cp eval/golden_set.example.jsonl eval/golden_set.jsonl   # replace with questions from YOUR documents
python eval/run_eval.py --admin-password "$ADMIN_PW" --min-hit 0.8 --min-mrr 0.5
python eval/run_eval.py --admin-password "$ADMIN_PW" --generate --judge-model gemma4:e4b
```
The example set refers to the three sample PDFs. Write your own set from real policies (aim for 50+ questions, including questions that must be refused for lower roles). The script exits non-zero when a gate fails.

## Development and tests
```bash
cd backend && python -m pip install -r requirements-dev.txt
python -m pytest                                             # unit tests (SQLite, no services needed)
cd .. && ruff check backend eval frontend
# full-stack ACL test against a running compose stack:
cd backend
API_URL=http://localhost:8000 ADMIN_USER=admin ADMIN_PASSWORD=... python -m pytest -m integration tests/integration --noconftest
```
Running tests in Docker (no local Python needed):
```bash
docker build -t policyguard-api:dev backend
docker run --rm -v "${PWD}/backend/tests:/app/tests" -v "${PWD}/backend/pytest.ini:/app/pytest.ini" policyguard-api:dev sh -c "python -m pip install -q pytest && python -m pytest"
```
CI (`.github/workflows/ci.yml`) runs lint, unit tests, and the compose-based ACL integration test.

## Production notes
- Put a TLS-terminating reverse proxy in front of the API and UI. Set `CORS_ORIGINS` to the UI origin.
- Back up the `pg_data`, `qdrant_data` and `uploads` volumes. Qdrant can be rebuilt from `uploads` by re-ingesting.
- Scale ingestion by raising `WORKER_CONCURRENCY` or running more `worker` containers. The API is stateless and can be replicated.
- An LLM on CPU is slow, because every query makes up to three LLM calls (input check, answer, output check). Use a GPU host or vLLM for production latency.
- The previous prototype's `chroma_db/` is no longer used. Re-ingest your documents.
