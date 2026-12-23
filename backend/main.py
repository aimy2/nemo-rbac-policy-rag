import os
from pathlib import Path
from typing import List
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from nemoguardrails import RailsConfig, LLMRails
from langchain_community.document_loaders import PyPDFLoader
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_chroma import Chroma

app = FastAPI(title="PolicyGuard RAG — RBAC + NeMo Guardrails")

DATA_DIR = Path(os.getenv("DATA_DIR", "./data"))
CHROMA_DIR = os.getenv("CHROMA_DIR", "./chroma_db")
CONFIG_DIR = os.getenv("CONFIG_DIR", "./config")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")

os.environ["OLLAMA_HOST"] = OLLAMA_URL
os.environ["NEMO_GUARDRAILS_NO_USAGE_STATS"] = "1"

ROLE_HIERARCHY = {
    "public": ["public"],
    "engineering": ["public", "engineering"],
    "admin": ["public", "engineering", "admin"],
}

embeddings = HuggingFaceEmbeddings(
    model_name="sentence-transformers/all-MiniLM-L6-v2"
)

rails_config = RailsConfig.from_path(CONFIG_DIR)
rails = LLMRails(rails_config)


def get_vectorstore():
    return Chroma(
        persist_directory=CHROMA_DIR,
        embedding_function=embeddings,
        collection_name="ai_policy_rag",
    )


class QueryRequest(BaseModel):
    question: str
    role: str = "public"
    k: int = 4


class Citation(BaseModel):
    source: str
    page: int
    access_level: str
    snippet: str


class QueryResponse(BaseModel):
    answer: str
    role_used: str
    citations: List[Citation]
    grounded: bool
    guardrail_triggered: bool


@app.get("/health")
def health():
    return {
        "status": "ok",
        "mode": "100% Local / Offline",
        "guardrails": "NVIDIA NeMo Guardrails 0.25+ (Input + Output Rails)",
        "rbac_roles": list(ROLE_HIERARCHY.keys()),
    }


@app.post("/ingest")
def ingest_pdfs():
    all_docs = []
    indexed_files = {}

    for access_level in ["public", "engineering", "admin"]:
        folder = DATA_DIR / access_level
        if not folder.exists():
            continue
        files_in_tier = []
        for pdf in folder.glob("*.pdf"):
            loader = PyPDFLoader(str(pdf))
            docs = loader.load()
            for d in docs:
                d.metadata["source"] = pdf.name
                d.metadata["page"] = int(d.metadata.get("page", 0)) + 1
                d.metadata["access_level"] = access_level
            all_docs.extend(docs)
            files_in_tier.append(pdf.name)
        indexed_files[access_level] = files_in_tier

    if not all_docs:
        raise HTTPException(
            status_code=400,
            detail="No PDFs found inside data/public, data/engineering, or data/admin.",
        )

    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=200,
        separators=["\n\n", "\n", ".", " ", ""],
    )
    chunks = splitter.split_documents(all_docs)

    Chroma.from_documents(
        documents=chunks,
        embedding=embeddings,
        persist_directory=CHROMA_DIR,
        collection_name="ai_policy_rag",
    )
    return {
        "status": "Indexed with RBAC metadata",
        "files_by_role": indexed_files,
        "total_chunks": len(chunks),
    }


@app.post("/query", response_model=QueryResponse)
async def query_docs(req: QueryRequest):
    role_key = req.role.lower()
    if role_key not in ROLE_HIERARCHY:
        raise HTTPException(status_code=400, detail="Invalid role. Use: public, engineering, or admin.")

    allowed_levels = ROLE_HIERARCHY[role_key]
    vs = get_vectorstore()

    results = vs.similarity_search_with_score(
        req.question,
        k=req.k,
        filter={"access_level": {"$in": allowed_levels}},
    )

    context_blocks = []
    citations = []
    for doc, _score in results:
        src = doc.metadata.get("source", "unknown.pdf")
        pg = int(doc.metadata.get("page", 0))
        level = doc.metadata.get("access_level", "public")
        snippet = doc.page_content.strip().replace("\n", " ")[:320]
        context_blocks.append(f"\n{doc.page_content}")
        citations.append(Citation(source=src, page=pg, access_level=level, snippet=snippet))

    context_text = (
        "\n\n---\n\n".join(context_blocks)
        if context_blocks
        else "No accessible documents found for this role."
    )

    system_prompt = (
        "You are a strict, factual AI Governance & Policy assistant. "
        "Answer ONLY using the Context below. "
        "If the answer is not explicitly in the Context, reply EXACTLY: "
        "'I cannot find this information in your accessible documents.'\n\n"
        f"Context:\n{context_text}"
    )

    response = await rails.generate_async(
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": req.question},
        ]
    )

    answer_text = (
        response["content"].strip() if isinstance(response, dict) else str(response).strip()
    )
    guardrail_hit = (
        "cannot process that request" in answer_text.lower()
        or "i'm sorry, i can't respond to that" in answer_text.lower()
    )
    is_refusal = "cannot find this information" in answer_text.lower()

    return QueryResponse(
        answer=answer_text,
        role_used=role_key,
        citations=[] if (guardrail_hit or is_refusal) else citations,
        grounded=not (guardrail_hit or is_refusal),
        guardrail_triggered=guardrail_hit,
    )