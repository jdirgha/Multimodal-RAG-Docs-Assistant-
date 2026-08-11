"""Pydantic request/response API models."""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


class UploadResponse(BaseModel):
    document_id: str
    status: str = "processing"


class DocumentStatusResponse(BaseModel):
    document_id: str
    status: str
    parse_confidence: Optional[float] = None
    doc_type: Optional[str] = None
    failure_reason: Optional[str] = None
    has_version_conflict: bool = False


class DocumentListItem(BaseModel):
    id: str
    filename: str
    doc_type: Optional[str] = None
    upload_date: datetime
    status: str
    parse_confidence: Optional[float] = None
    has_version_conflict: bool = False
    effective_date: Optional[str] = None


class ExtractedFieldResponse(BaseModel):
    field_name: str
    field_value: str
    source_page: Optional[int] = None
    confidence: Optional[float] = None
    source_bbox: Optional[str] = None


class ChatRequest(BaseModel):
    session_id: str
    message: str
    document_ids: Optional[list[str]] = None


class Citation(BaseModel):
    chunk_id: str
    document_id: str
    page_no: Optional[int] = None
    section_path: Optional[str] = None
    excerpt: Optional[str] = None


class ChatHistoryItem(BaseModel):
    id: str
    role: str
    content: str
    citations: Optional[list[Citation]] = None
    confidence: Optional[float] = None
    verified: Optional[bool] = None
    created_at: datetime


class ChatSessionSummary(BaseModel):
    session_id: str
    title: str
    last_message_at: datetime
    message_count: int


class VersionConflict(BaseModel):
    doc_type: str
    document_ids: list[str]
    filenames: list[str]
    message: str


class ConflictsResponse(BaseModel):
    conflicts: list[VersionConflict]


class HealthResponse(BaseModel):
    status: str = "ok"
    detail: dict[str, Any] = Field(default_factory=dict)
