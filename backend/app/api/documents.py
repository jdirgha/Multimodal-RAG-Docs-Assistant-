"""Document upload, list, status, fields, delete endpoints."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from sqlmodel import Session, select

from app.config import get_settings
from app.db.models import Chunk, Document, ExtractedField, ObservationLog
from app.db.session import get_session
from app.ingestion.pipeline import content_hash, find_duplicate, run_ingestion
from app.retrieval import vector_store
from app.schemas.api_models import (
    ConflictsResponse,
    DocumentListItem,
    DocumentStatusResponse,
    ExtractedFieldResponse,
    UploadResponse,
    VersionConflict,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED_EXT = {
    ".pdf",
    ".docx",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".tif",
    ".tiff",
    ".bmp",
    ".txt",
    ".md",
}


async def _save_upload(file: UploadFile) -> tuple[Path, bytes, str]:
    settings = get_settings()
    settings.ensure_dirs()
    data = await file.read()
    file_hash = content_hash(data)
    suffix = Path(file.filename or "upload.bin").suffix.lower() or ".bin"
    doc_id = str(uuid4())
    dest = settings.uploads_dir / f"{doc_id}{suffix}"
    dest.write_bytes(data)
    return dest, data, file_hash


@router.post("/upload", response_model=UploadResponse, status_code=202)
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
):
    settings = get_settings()
    filename = file.filename or "upload.bin"
    suffix = Path(filename).suffix.lower()
    if suffix and suffix not in ALLOWED_EXT:
        raise HTTPException(400, f"Unsupported file type: {suffix}")

    dest, data, file_hash = await _save_upload(file)

    # Idempotent: same content hash → return existing
    dup = find_duplicate(session, file_hash, settings.default_user_id)
    if dup and dup.status in ("ready", "needs_review", "processing"):
        dest.unlink(missing_ok=True)
        return UploadResponse(document_id=dup.id, status=dup.status)

    doc = Document(
        id=Path(dest).stem if Path(dest).stem.count("-") >= 4 else str(uuid4()),
        user_id=settings.default_user_id,
        filename=filename,
        status="processing",
        raw_file_path=str(dest),
        content_hash=file_hash,
    )
    # Ensure id matches filename stem we wrote
    expected_id = dest.stem
    doc.id = expected_id
    session.add(doc)
    session.add(
        ObservationLog(
            event_type="upload",
            document_id=doc.id,
            payload=json.dumps({"filename": filename, "bytes": len(data)}),
        )
    )
    session.commit()

    background_tasks.add_task(run_ingestion, doc.id)
    return UploadResponse(document_id=doc.id, status="processing")


@router.get("", response_model=list[DocumentListItem])
def list_documents(session: Session = Depends(get_session)):
    rows = session.exec(select(Document).order_by(Document.upload_date.desc())).all()
    return [
        DocumentListItem(
            id=d.id,
            filename=d.filename,
            doc_type=d.doc_type,
            upload_date=d.upload_date,
            status=d.status,
            parse_confidence=d.parse_confidence,
            has_version_conflict=d.has_version_conflict,
            effective_date=d.effective_date,
        )
        for d in rows
    ]


@router.get("/conflicts/list", response_model=ConflictsResponse)
def list_conflicts(session: Session = Depends(get_session)):
    docs = session.exec(
        select(Document).where(
            Document.has_version_conflict == True,  # noqa: E712
            Document.status.in_(["ready", "needs_review"]),
        )
    ).all()
    by_type: dict[str, list[Document]] = {}
    for d in docs:
        if not d.doc_type:
            continue
        by_type.setdefault(d.doc_type, []).append(d)

    conflicts: list[VersionConflict] = []
    for doc_type, group in by_type.items():
        if len(group) < 2:
            continue
        label = doc_type.replace("_", " ")
        conflicts.append(
            VersionConflict(
                doc_type=doc_type,
                document_ids=[d.id for d in group],
                filenames=[d.filename for d in group],
                message=f"You have {len(group)} {label} documents that overlap — review which is current.",
            )
        )
    return ConflictsResponse(conflicts=conflicts)


@router.get("/{document_id}/status", response_model=DocumentStatusResponse)
def document_status(document_id: str, session: Session = Depends(get_session)):
    doc = session.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    return DocumentStatusResponse(
        document_id=doc.id,
        status=doc.status,
        parse_confidence=doc.parse_confidence,
        doc_type=doc.doc_type,
        failure_reason=doc.failure_reason,
        has_version_conflict=doc.has_version_conflict,
    )


@router.get("/{document_id}/fields", response_model=list[ExtractedFieldResponse])
def document_fields(document_id: str, session: Session = Depends(get_session)):
    doc = session.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    fields = session.exec(
        select(ExtractedField).where(ExtractedField.document_id == document_id)
    ).all()
    return [
        ExtractedFieldResponse(
            field_name=f.field_name,
            field_value=f.field_value,
            source_page=f.source_page,
            confidence=f.confidence,
            source_bbox=f.source_bbox,
        )
        for f in fields
    ]


@router.get("/{document_id}/file")
def document_file(document_id: str, session: Session = Depends(get_session)):
    from fastapi.responses import FileResponse

    doc = session.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found")
    path = Path(doc.raw_file_path)
    if not path.exists():
        raise HTTPException(404, "File missing on disk")
    return FileResponse(path, filename=doc.filename, content_disposition_type="inline")


@router.delete("/{document_id}", status_code=204)
def delete_document(document_id: str, session: Session = Depends(get_session)):
    doc = session.get(Document, document_id)
    if not doc:
        raise HTTPException(404, "Document not found")

    for f in session.exec(select(ExtractedField).where(ExtractedField.document_id == document_id)):
        session.delete(f)
    for c in session.exec(select(Chunk).where(Chunk.document_id == document_id)):
        session.delete(c)
    vector_store.delete_by_document(document_id)

    raw = Path(doc.raw_file_path)
    if raw.exists():
        raw.unlink()
    if doc.parsed_markdown_path:
        md = Path(doc.parsed_markdown_path)
        if md.exists():
            md.unlink()

    session.delete(doc)
    session.commit()
    return None
