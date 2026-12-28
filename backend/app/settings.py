from functools import lru_cache
from pathlib import Path
from typing import List

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "dev"  # dev | prod
    log_level: str = "INFO"

    # Infra
    database_url: str = "postgresql+psycopg://policyguard:policyguard@localhost:5432/policyguard"
    redis_url: str = "redis://localhost:6379/0"
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "policy_chunks"

    # LLM (Ollama / OpenAI-compatible local server such as vLLM)
    ollama_url: str = "http://localhost:11434"
    llm_model: str = "gemma4:e4b"
    llm_timeout_s: float = 120.0

    # Paths
    config_dir: Path = BACKEND_DIR / "config"
    data_dir: Path = BACKEND_DIR.parent / "data"
    upload_dir: Path = BACKEND_DIR.parent / "uploads"

    # Auth
    jwt_secret: str = "dev-only-insecure-secret-change-me-0000000000"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60
    bootstrap_admin_username: str = "admin"
    bootstrap_admin_password: str = ""
    cors_origins: str = "http://localhost:8501"
    rate_limit_login: str = "10/minute"
    rate_limit_query: str = "30/minute"
    rate_limit_upload: str = "20/minute"

    # Ingestion
    max_upload_mb: int = 50
    chunk_size: int = 1000
    chunk_overlap: int = 150
    ocr_enabled: bool = True
    ocr_min_chars_per_page: int = 40
    ocr_dpi: int = 300
    enable_dev_seed: bool = False

    # Retrieval
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    sparse_model: str = "Qdrant/bm25"
    reranker_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"
    enable_reranker: bool = True
    retrieval_top_n: int = 30
    retrieval_top_k: int = 5
    # Cross-encoder logit cut-off. Calibrate with eval/run_eval.py before relying on it.
    rerank_min_score: float = -3.0
    enable_query_rewrite: bool = False
    rewrite_max_words: int = 6
    context_max_chars: int = 6000

    # Guardrails
    groundedness_min_overlap: float = 0.35
    mask_pii_in_output: bool = True

    # Audit
    audit_store_question: bool = True

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @model_validator(mode="after")
    def _check_prod_secrets(self):
        if self.env == "prod" and (
            len(self.jwt_secret) < 32 or self.jwt_secret.startswith("dev-only")
        ):
            raise ValueError("JWT_SECRET must be set to a random value of >= 32 chars in prod")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
