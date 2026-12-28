# Handoff: current state and remaining work

Read `production-rag-plan.md` for the design and `README.md` for setup and operations.

## Completed and verified

- Rebuilt `policyguard-api:latest` and brought up the full Compose stack: API, worker, frontend, Postgres, Qdrant and Redis.
- `/health/ready` reports Postgres, Qdrant, Redis and the Ollama LLM as `ok`.
- Re-seeded the three sample PDFs through `POST /documents/seed`; all ingestion jobs reached `indexed`.
- Re-tested `gemma4:e4b` with "What are the four core functions of the NIST AI RMF?":
  - returned the four functions;
  - `grounded: true`;
  - included NIST citations;
  - `guardrail_triggered: false`;
  - `guardrail_reason: null`.
- Tested a no-answer question and received the exact not-found response.
- Added direct pre-retrieval PII and prompt-injection checks:
  - email-address input returns `pii_input`;
  - prompt-injection input returns `unsafe_input`.
- Live ACL integration suite: **4 passed**.
- Backend unit suite: **30 passed**, **4 integration tests deselected**.
- Evaluation metric suite: **4 passed**.
- Streamlit UI returned HTTP 200 at `http://localhost:8501`.
- `/metrics` returned HTTP 200 at `http://localhost:8000/metrics`.
- Ruff was run during the prior implementation pass; the latest Ruff package reports additional repository-wide style diagnostics, so CI lint configuration may need to be made consistent before it is enforced.

## Remaining work

Complete these in order:

1. **Perform a manual Streamlit acceptance pass**
   - sign in at `http://localhost:8501`;
   - chat and verify citations and guardrail badges;
   - test the admin Upload, Documents, Jobs and Audit tabs;
   - test access-level changes and document deletion;
   - verify the sidebar health status.

2. **Test the remaining live API paths**
   - upload a version 2 with the `document_id` form field; verify old chunks are removed and the old version is retired;
   - verify duplicate upload returns 409;
   - patch document access levels and verify lower roles cannot retrieve the document;
   - delete a document and verify vectors and files are removed;
   - verify login and query rate limits;
   - upload and ingest a scanned PDF, DOCX and HTML file;
   - stop Qdrant during ingestion and verify retry and failed-job behavior;
   - verify audit rows and `/metrics` for upload, query and delete operations.

3. **Calibrate retrieval for the real corpus**
   - supply internal policy documents;
   - create at least 50 questions in `eval/golden_set.jsonl`;
   - run `eval/run_eval.py --generate --judge-model gemma4:e4b`;
   - use `top_score_when_relevant_found` and `top_score_on_out_of_scope` to set `RERANK_MIN_SCORE`;
   - test whether `ENABLE_QUERY_REWRITE=true` improves results.

4. **Run CI end to end**
   - confirm `.github/workflows/ci.yml` on a real pull request or runner;
   - resolve any compose `--wait` or pytest `-m` issues;
   - ensure OCR system dependencies and the pinned test dependencies install correctly;
   - choose whether lint must pass with the repository's Ruff configuration or whether existing diagnostics must be cleaned up.

## Known gaps and risks

- The NeMo input and output self-check rails each make an LLM call. A query can make up to three LLM calls and may be slow on CPU.
- Keycloak/OIDC is only an `AuthProvider` seam; it has no OIDC implementation.
- Prompt-injection detection and PII detection are regex heuristics.
- Chunk size is character-based rather than token-based.
- ACLs are one access tier per document; there are no per-user or per-group ACLs.
- Uploaded files are stored unencrypted on a Docker volume. There is no antivirus scan.
- `ENV=prod` in Compose requires a strong `JWT_SECRET`; never commit `.env`.
- `chroma_db/` is no longer used and can be removed after confirming no data is needed.
- The old 10.7 GB `policyguard-rag-policyguard-api` image can be removed with `docker rmi`.
- Real document quality and retrieval thresholds cannot be finalized without a real internal corpus and golden set.
