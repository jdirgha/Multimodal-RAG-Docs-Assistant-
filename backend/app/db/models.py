"""SQLite tables via SQLModel."""

from datetime import datetime, timezone
from typing import Optional
from uuid import uuid4

from sqlmodel import Field, SQLModel, Column, Text


def _uuid() -> str:
    return str(uuid4())


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Document(SQLModel, table=True):
    __tablename__ = "documents"

    id: str = Field(default_factory=_uuid, primary_key=True)
    user_id: str = Field(default="local", index=True)
    filename: str
    doc_type: Optional[str] = Field(default=None)  # health_insurance | bank_statement | id_card | generic
    upload_date: datetime = Field(default_factory=_utcnow)
    effective_date: Optional[str] = Field(default=None)
    status: str = Field(default="processing")  # processing | ready | failed | needs_review
    parse_confidence: Optional[float] = Field(default=None)
    raw_file_path: str
    parsed_markdown_path: Optional[str] = Field(default=None)
    content_hash: Optional[str] = Field(default=None, index=True)
    failure_reason: Optional[str] = Field(default=None)
    has_version_conflict: bool = Field(default=False)


class ExtractedField(SQLModel, table=True):
    __tablename__ = "extracted_fields"

    id: str = Field(default_factory=_uuid, primary_key=True)
    document_id: str = Field(index=True, foreign_key="documents.id")
    field_name: str
    field_value: str = Field(sa_column=Column(Text))
    source_page: Optional[int] = Field(default=None)
    source_bbox: Optional[str] = Field(default=None)  # JSON: [x0,y0,x1,y1]
    confidence: Optional[float] = Field(default=None)
    extraction_method: Optional[str] = Field(default="schema_llm")  # schema_llm | llamaextract


class Chunk(SQLModel, table=True):
    __tablename__ = "chunks"

    id: str = Field(default_factory=_uuid, primary_key=True)
    document_id: str = Field(index=True, foreign_key="documents.id")
    page_no: Optional[int] = Field(default=None)
    section_path: Optional[str] = Field(default=None)
    content: str = Field(sa_column=Column(Text))
    chroma_id: Optional[str] = Field(default=None)


class ChatMessage(SQLModel, table=True):
    __tablename__ = "chat_messages"

    id: str = Field(default_factory=_uuid, primary_key=True)
    session_id: str = Field(index=True)
    role: str  # user | assistant
    content: str = Field(sa_column=Column(Text))
    cited_chunk_ids: Optional[str] = Field(default=None)  # JSON array
    confidence: Optional[float] = Field(default=None)
    verified: Optional[bool] = Field(default=None)
    created_at: datetime = Field(default_factory=_utcnow)


class ObservationLog(SQLModel, table=True):
    """Structured observability log for every request/response/citation."""

    __tablename__ = "observation_logs"

    id: str = Field(default_factory=_uuid, primary_key=True)
    event_type: str  # upload | ingest | chat | verify | error
    session_id: Optional[str] = Field(default=None)
    document_id: Optional[str] = Field(default=None)
    payload: str = Field(sa_column=Column(Text))  # JSON
    created_at: datetime = Field(default_factory=_utcnow)
