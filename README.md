# PolicyGuard RAG — Enterprise Document Q&A

A **100% local, privacy-first RAG pipeline** built for AI Governance & Policy documents with:
- **Role-Based Access Control (RBAC)** enforced directly inside ChromaDB retrieval (`public`, `engineering`, `admin`)
- **NVIDIA NeMo Guardrails (0.25+)** input & output rails to block prompt injections and policy violations
- **Exact Source Citations** (filename, page number, access tier, and quoted snippet)
- **Containerized Deployment** via Docker Compose + local Ollama (`gemma4:e4b`)

## Architecture
`PDFs (by RBAC tier) → Chunking & Metadata Tagging → ChromaDB → Role Filter → NeMo Guardrails → Ollama gemma4:e4b → Cited Answer`

## Quick Start
1. Place PDFs in `data/public/`, `data/engineering/`, and `data/admin/`.
2. Pull the local model: `ollama pull gemma4:e4b`
3. Start the API: `docker compose up --build -d`
4. Launch the UI: `streamlit run frontend/app.py`
5. Click **Index Local PDFs (RBAC)** in the sidebar.

The current Ollama configuration disables GPU offload for Gemma because GPU initialization was failing; generation may be slower.