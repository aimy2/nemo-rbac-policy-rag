
# PolicyGuard RAG

PolicyGuard RAG is a privacy-first, local document Q&A application for AI governance and policy documents. It combines role-based retrieval, NVIDIA NeMo Guardrails, and a local Ollama model in a FastAPI + Streamlit stack.

<img width="1812" height="793" alt="Screenshot 2026-12-23 213603" src="https://github.com/user-attachments/assets/2a08e748-829a-4b59-ab1c-096e7d2a6744" />
.
.
<img width="1791" height="515" alt="Screenshot 2026-12-23 213902" src="https://github.com/user-attachments/assets/60eb4431-20e6-43bc-97ad-59274c523359" />

## Features

- **Role-based access control:** Filters ChromaDB results by `public`, `engineering`, or `admin` access tiers.
- **Local inference:** Uses Ollama for model responses, with no cloud API required.
- **Input and output guardrails:** Applies NVIDIA NeMo Guardrails to prompt and response safety checks.
- **Page-level citations:** Returns the source PDF, page number, access tier, and a short text snippet.
- **Grounded answers:** Answers only from documents accessible to the active role.
- **Dockerized backend:** Runs the FastAPI service and persistent vector database through Docker Compose.
- **Streamlit UI:** Provides role selection, chat, ingestion, health status, and source citations.

## Architecture

```text
PDF documents
  -> tiered folders
  -> PyPDF loading and text chunking
  -> Hugging Face embeddings
  -> ChromaDB collection
  -> role-filtered retrieval
  -> NeMo input/output guardrails
  -> local Ollama model
  -> cited answer
```

| Component | Technology |
| --- | --- |
| Backend API | FastAPI, Uvicorn |
| Frontend | Streamlit |
| Vector database | ChromaDB |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` |
| LLM runtime | Ollama |
| Default model | `gemma4:e4b` |
| Safety layer | NVIDIA NeMo Guardrails |
| PDF processing | LangChain + PyPDF |
| Deployment | Docker Compose |

## Repository Layout

```text
backend/
  main.py                 # FastAPI application and RAG endpoints
  requirements.txt        # Backend Python dependencies
  Dockerfile              # Backend container image
  config/
    config.yml            # Ollama and guardrail configuration
    rails.co              # NeMo input/output rail flows
    prompts.yml           # Guardrail prompt definitions
frontend/
  app.py                  # Streamlit interface
data/
  public/                 # PDFs available to every role
  engineering/            # PDFs available to engineering and admin
  admin/                  # PDFs available only to admin
chroma_db/                # Persistent ChromaDB data
docker-compose.yml        # API container configuration
```

## Prerequisites

- Docker Desktop with Docker Compose
- Ollama running on the host
- Python 3.11+ for the Streamlit UI
- At least one of:
  - NVIDIA GPU support for Ollama, or
  - CPU-only execution

## Getting Started

### 1. Add documents

Place PDFs into the matching role folders:

```text
data/public/
data/engineering/
data/admin/
```

The included repository data contains one sample PDF in each tier.

### 2. Start Ollama and pull the model

```powershell
ollama serve
ollama pull gemma4:e4b
```

Keep Ollama running while using the application.

### 3. Start the backend

From the repository root:

```powershell
docker compose up --build -d
```

Verify the API:

```powershell
curl http://localhost:8000/health
```

### 4. Start the Streamlit UI

In a second terminal:

```powershell
py -m pip install streamlit requests
py -m streamlit run frontend/app.py
```

Open the URL printed by Streamlit, normally `http://localhost:8501`.

### 5. Index the PDFs

In the Streamlit sidebar, select **Index Local PDFs (RBAC)**. This loads the PDFs, creates role metadata, chunks the documents, and stores them in ChromaDB.

Re-run indexing after adding or replacing PDF files.

## Usage

1. Select a role in the Streamlit sidebar:
   - `public`
   - `engineering`
   - `admin`
2. Enter a governance or policy question in the chat box.
3. Review the answer and source citations.

Role access is hierarchical:

| Role | Accessible tiers |
| --- | --- |
| `public` | `public` |
| `engineering` | `public`, `engineering` |
| `admin` | `public`, `engineering`, `admin` |

The role in the UI is a simulated session role. For production use, replace it with authenticated SSO or JWT claims.

## API

### Health check

```text
GET /health
```

### Index PDFs

```text
POST /ingest
```

Example:

```powershell
curl -X POST http://localhost:8000/ingest
```

### Query documents

```text
POST /query
Content-Type: application/json
```

Example:

```powershell
curl -X POST http://localhost:8000/query `
  -H "Content-Type: application/json" `
  -d '{\"question\":\"What are the main AI governance principles?\",\"role\":\"public\",\"k\":4}'
```

The response includes:

- `answer`: generated or guardrail refusal text
- `role_used`: validated role used for retrieval
- `citations`: source PDF, page, access tier, and snippet
- `grounded`: whether the answer came from accessible context
- `guardrail_triggered`: whether an input or output rail blocked the request

Interactive API documentation is available at `http://localhost:8000/docs`.

## Configuration

The backend supports these environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATA_DIR` | `./data` | PDF source directories |
| `CHROMA_DIR` | `./chroma_db` | ChromaDB persistence directory |
| `CONFIG_DIR` | `./config` | NeMo configuration directory |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama server URL |
| `POLICYGUARD_API_URL` | `http://localhost:8000` | FastAPI URL used by Streamlit |

Docker Compose sets the Ollama URL to `http://host.docker.internal:11434` so the backend container can reach Ollama on the host.

The Ollama model and Guardrails settings are in [backend/config/config.yml](backend/config/config.yml).

## Security and Limitations

- RBAC filtering is based on document metadata and is not a substitute for application authentication.
- The UI role selector is for demonstration only and must be backed by trusted identity claims in production.
- Guardrails reduce unsafe behavior but do not provide absolute guarantees.
- Retrieval quality depends on PDF text extraction, chunking, and the selected model.
- CPU-only Ollama inference may be slow.
- The current Ollama configuration disables GPU offload (`num_gpu: 0`) for the Gemma model; remove or change this option in [backend/config/config.yml](backend/config/config.yml) if GPU support is available and stable.

## Troubleshooting

### API is offline

```powershell
docker compose ps
docker compose logs --tail=100 policyguard-api
```

### Ollama is not reachable

Confirm that Ollama is running and that port `11434` is available:

```powershell
ollama list
ollama ps
```

Then verify the container can reach the host service.

### No PDFs found

Place at least one PDF under `data/public`, `data/engineering`, or `data/admin`, and call the ingest endpoint again.

### Streamlit cannot reach the API

Confirm the backend is running on port `8000`. To use another backend URL:

```powershell
$env:POLICYGUARD_API_URL="http://localhost:8000"
py -m streamlit run frontend/app.py
```

## Development

Run the API directly:

```powershell
cd backend
py -m pip install -r requirements.txt
py -m uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

Run the UI in a separate terminal:

```powershell
py -m pip install streamlit requests
py -m streamlit run frontend/app.py
```

## License

Add a project license before distributing or deploying this repository.
