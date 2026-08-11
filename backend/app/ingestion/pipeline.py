"""Ingestion pipeline orchestrator.

parse → OCR fallback → classify → chunk → embed → extract → validate → store
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
from typing import Optional

from sqlmodel import Session, select

from app.config import get_settings
from app.db.models import Chunk, Document, ExtractedField, ObservationLog
from app.db.session import session_scope
from app.ingestion.chunker import chunk_markdown
from app.ingestion.extractor import classify_document, extract_fields
from app.ingestion.ocr import maybe_ocr
from app.ingestion.parser import parse_document
from app.retrieval.embedder import embed_texts
from app.retrieval import vector_store

logger = logging.getLogger(__name__)


def content_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def find_duplicate(session: Session, file_hash: str, user_id: str) -> Optional[Document]:
    return session.exec(
        select(Document).where(
            Document.content_hash == file_hash,
            Document.user_id == user_id,
            Document.status.in_(["ready", "needs_review", "processing"]),
        )
    ).first()


async def run_ingestion(document_id: str) -> None:
    settings = get_settings()
    with session_scope() as session:
        doc = session.get(Document, document_id)
        if not doc:
            logger.error("Document %s not found", document_id)
            return
        raw_path = Path(doc.raw_file_path)
        try:
            # 2. Parse
            parse = await parse_document(raw_path)
            # 3. OCR if needed (blocking CPU work — keep off the event loop)
            parse = await asyncio.to_thread(maybe_ocr, raw_path, parse)

            md_path = settings.parsed_dir / f"{document_id}.md"
            md_path.write_text(parse.markdown, encoding="utf-8")
            doc.parsed_markdown_path = str(md_path)
            doc.parse_confidence = parse.confidence

            page_texts = {p.page_no: p.text for p in parse.pages if p.page_no}

            # 4. Chunk
            text_chunks = chunk_markdown(parse.markdown)
            # Clear prior chunks for re-ingest
            existing = session.exec(select(Chunk).where(Chunk.document_id == document_id)).all()
            for c in existing:
                session.delete(c)
            session.flush()
            vector_store.delete_by_document(document_id)

            chunk_rows: list[Chunk] = []
            for tc in text_chunks:
                row = Chunk(
                    document_id=document_id,
                    page_no=tc.page_no,
                    section_path=tc.section_path,
                    content=tc.content,
                )
                session.add(row)
                chunk_rows.append(row)
            session.flush()

            # 5. Embed → Chroma (blocking model inference — keep off the event loop)
            if chunk_rows:
                embeddings = await asyncio.to_thread(
                    embed_texts, [c.content for c in chunk_rows]
                )
                ids = []
                docs = []
                metas = []
                for c, emb in zip(chunk_rows, embeddings):
                    chroma_id = f"{document_id}:{c.id}"
                    c.chroma_id = chroma_id
                    ids.append(chroma_id)
                    docs.append(c.content)
                    metas.append(
                        {
                            "document_id": document_id,
                            "chunk_id": c.id,
                            "page_no": c.page_no if c.page_no is not None else -1,
                            "section_path": c.section_path or "",
                        }
                    )
                vector_store.upsert_chunks(ids, embeddings, docs, metas)

            # The document is now searchable — chunks are embedded, which is
            # all chat retrieval needs. Classification and structured field
            # extraction are LLM round-trips that can take a long time on a
            # rate-limited free tier, so don't make the user wait on them
            # before they can ask a question; they refine the record after.
            doc.status = "ready"

            session.add(
                ObservationLog(
                    event_type="ingest",
                    document_id=document_id,
                    payload=json.dumps(
                        {
                            "chunks": len(chunk_rows),
                            "parse_confidence": parse.confidence,
                            "method": parse.method,
                            "status": doc.status,
                        }
                    ),
                )
            )
            logger.info(
                "Document %s searchable (%d chunks) — enriching in background",
                document_id,
                len(chunk_rows),
            )
            asyncio.create_task(_enrich_document(document_id, parse.markdown, page_texts))
        except Exception as e:
            logger.exception("Ingestion failed for %s", document_id)
            doc.status = "failed"
            doc.failure_reason = str(e)[:2000]
            session.add(
                ObservationLog(
                    event_type="error",
                    document_id=document_id,
                    payload=json.dumps({"error": str(e)}),
                )
            )


async def _enrich_document(
    document_id: str,
    markdown: str,
    page_texts: dict[int, str],
) -> None:
    """Phase 2, after the document is already searchable: classify it and
    pull structured fields. These only power fast field lookups, badges and
    conflict detection — hybrid search already covers the same content, so a
    slow or failed enrichment degrades quality rather than blocking use."""
    try:
        first_text = next(iter(page_texts.values()), "") or markdown
        doc_type = await classify_document(first_text)
        fields = await extract_fields(markdown, doc_type, page_texts)
    except Exception:
        logger.exception("Enrichment failed for %s", document_id)
        return

    with session_scope() as session:
        doc = session.get(Document, document_id)
        if not doc:
            return

        doc.doc_type = doc_type

        old_fields = session.exec(
            select(ExtractedField).where(ExtractedField.document_id == document_id)
        ).all()
        for f in old_fields:
            session.delete(f)
        session.flush()

        low_fields = 0
        for f in fields:
            session.add(
                ExtractedField(
                    document_id=document_id,
                    field_name=f["field_name"],
                    field_value=f["field_value"],
                    source_page=f.get("source_page"),
                    confidence=f.get("confidence"),
                    extraction_method=f.get("extraction_method", "schema_llm"),
                )
            )
            if (f.get("confidence") or 0) < 0.5:
                low_fields += 1
            if f["field_name"] == "effective_date" and f.get("field_value"):
                doc.effective_date = str(f["field_value"])[:32]

        # Only downgrade a searchable document to needs_review — never undo a
        # failure state, and never move it back out of the user's reach.
        if low_fields > 0 and fields and doc.status == "ready":
            doc.status = "needs_review"

        _flag_version_conflicts(session, doc)

        session.add(
            ObservationLog(
                event_type="enrich",
                document_id=document_id,
                payload=json.dumps(
                    {
                        "doc_type": doc_type,
                        "fields": len(fields),
                        "status": doc.status,
                    }
                ),
            )
        )
        logger.info(
            "Enrichment complete for %s → %s (%d fields, type=%s)",
            document_id,
            doc.status,
            len(fields),
            doc_type,
        )


# Fields that identify "this is the same real-world thing" for a doc_type —
# a version conflict requires matching on one of these, not just sharing a
# doc_type. Two health insurance PDFs are not "conflicting" just because
# they're both insurance; an ID card and the full policy booklet for the
# same policy_number legitimately coexist and aren't competing versions.
_IDENTITY_FIELDS: dict[str, list[str]] = {
    "health_insurance": ["policy_number", "insurer_name"],
    "bank_statement": ["account_number", "bank_name"],
    "id_card": ["id_number"],
    "tax_return": ["taxpayer_name", "jurisdiction"],
}


def _identity_values(session: Session, document_id: str, keys: list[str]) -> dict[str, str]:
    rows = session.exec(
        select(ExtractedField).where(
            ExtractedField.document_id == document_id,
            ExtractedField.field_name.in_(keys),
        )
    ).all()
    return {r.field_name: (r.field_value or "").strip().lower() for r in rows}


def _shares_identity(session: Session, doc_id: str, other_id: str, doc_type: str) -> bool:
    keys = _IDENTITY_FIELDS.get(doc_type)
    if not keys:
        return False
    a = _identity_values(session, doc_id, keys)
    b = _identity_values(session, other_id, keys)
    return any(a.get(k) and b.get(k) and a[k] == b[k] for k in keys)


def _flag_version_conflicts(session: Session, doc: Document) -> None:
    if not doc.doc_type or doc.doc_type not in _IDENTITY_FIELDS:
        return
    others = session.exec(
        select(Document).where(
            Document.user_id == doc.user_id,
            Document.doc_type == doc.doc_type,
            Document.id != doc.id,
            Document.status.in_(["ready", "needs_review"]),
        )
    ).all()
    if not others:
        doc.has_version_conflict = False
        return

    # Same identity (policy/account/id/taxpayer) but ambiguous or differing
    # effective dates → likely two snapshots of the same thing, worth a
    # "which is current" review.
    conflict = False
    for other in others:
        if not _shares_identity(session, doc.id, other.id, doc.doc_type):
            continue
        dates_ambiguous = (
            not doc.effective_date
            or not other.effective_date
            or doc.effective_date != other.effective_date
        )
        if dates_ambiguous:
            conflict = True
            other.has_version_conflict = True
            session.add(other)
    doc.has_version_conflict = conflict
