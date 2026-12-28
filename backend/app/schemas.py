from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    username: str


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=100)
    password: str = Field(min_length=8, max_length=200)
    role: str


class UserOut(BaseModel):
    id: str
    username: str
    role: str
    is_active: bool


class QueryRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    k: Optional[int] = Field(default=None, ge=1, le=20)


class Citation(BaseModel):
    document_id: str
    title: str
    source: str
    version: int
    page: Optional[int] = None
    section: str = ""
    access_level: str
    snippet: str
    score: float


class QueryResponse(BaseModel):
    answer: str
    role_used: str
    citations: List[Citation]
    grounded: bool
    guardrail_triggered: bool
    guardrail_reason: Optional[str] = None
    request_id: str


class RetrievedChunkOut(BaseModel):
    document_id: str
    title: str
    version: int
    page: Optional[int] = None
    section: str = ""
    access_level: str
    score: float
    text: str


class RetrieveResponse(BaseModel):
    role_used: str
    search_query: str
    chunks: List[RetrievedChunkOut]


class DocumentOut(BaseModel):
    id: str
    title: str
    original_filename: str
    access_level: str
    department: Optional[str]
    tags: List[str]
    effective_date: Optional[date]
    current_version: int
    status: str
    uploaded_by: str
    created_at: datetime
    updated_at: datetime


class DocumentVersionOut(BaseModel):
    version: int
    status: str
    chunk_count: int
    page_count: int
    embedding_model: Optional[str]
    pii_flags: dict
    created_at: datetime


class DocumentDetail(DocumentOut):
    versions: List[DocumentVersionOut]


class DocumentPatch(BaseModel):
    title: Optional[str] = None
    access_level: Optional[str] = None
    department: Optional[str] = None
    tags: Optional[List[str]] = None
    effective_date: Optional[date] = None


class UploadAccepted(BaseModel):
    document_id: str
    version: int
    job_id: str


class JobOut(BaseModel):
    id: str
    document_id: str
    version_id: str
    status: str
    error: Optional[str]
    attempts: int
    created_at: datetime
    updated_at: datetime
    finished_at: Optional[datetime]


class AuditOut(BaseModel):
    id: int
    ts: datetime
    request_id: Optional[str]
    username: Optional[str]
    role: Optional[str]
    action: str
    details: dict
