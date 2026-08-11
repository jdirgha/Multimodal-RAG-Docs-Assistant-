"""Hybrid retriever: structured field lookup + semantic search."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Optional

from sqlmodel import Session, select

from app.config import get_settings
from app.db.models import Chunk, ExtractedField
from app.retrieval.embedder import embed_query
from app.retrieval.reranker import rerank
from app.retrieval import vector_store
from app.schemas.document_types import FIELD_ALIASES

logger = logging.getLogger(__name__)


@dataclass
class StructuredHit:
    field_name: str
    field_value: str
    source_page: Optional[int]
    confidence: float
    document_id: str


@dataclass
class SemanticHit:
    chunk_id: str
    document_id: str
    content: str
    page_no: Optional[int]
    section_path: Optional[str]
    score: float


def is_identity_question(question: str) -> bool:
    """True for 'what is this / what document / what is my tax return' style asks."""
    q = question.lower().strip()
    patterns = [
        r"\bwhat (?:is|are) (?:this|these)\b",
        r"\bwhat (?:kind|type) of (?:document|form|return)\b",
        r"\bwhat (?:document|form|return) (?:is|do) (?:this|i)\b",
        r"\bwhat is my .{0,40}(?:tax return|return|document|form)\b",
        r"\bidentify (?:this|the) (?:document|form|return)\b",
        r"\btell me about (?:this|my) (?:document|return|form)\b",
    ]
    return any(re.search(p, q) for p in patterns)


def classify_question(question: str) -> tuple[str, Optional[str]]:
    """
    Returns (kind, field_name) where kind is 'structured' | 'open'.
    Identity/summary questions stay on the open semantic path.
    """
    q = question.lower()
    if is_identity_question(question):
        return "open", None

    # Prefer specific field aliases; skip broad summary aliases here
    for field_name, aliases in FIELD_ALIASES.items():
        if field_name == "summary":
            continue
        for alias in aliases:
            if alias in q:
                return "structured", field_name
    # Pattern: "what is my X" / "what's the X"
    m = re.search(
        r"(?:what(?:'s| is| was)?|when(?:'s| is)?|how much)\s+(?:my\s+|the\s+)?([a-z0-9 \-]+)\??",
        q,
    )
    if m:
        candidate = m.group(1).strip()
        for field_name, aliases in FIELD_ALIASES.items():
            if field_name == "summary":
                continue
            if candidate.replace(" ", "_") == field_name or any(a in candidate for a in aliases):
                return "structured", field_name
    return "open", None


def structured_lookup(
    session: Session,
    field_name: str,
    document_ids: Optional[list[str]] = None,
) -> Optional[StructuredHit]:
    settings = get_settings()
    stmt = select(ExtractedField).where(ExtractedField.field_name == field_name)
    if document_ids:
        stmt = stmt.where(ExtractedField.document_id.in_(document_ids))
    rows = session.exec(stmt).all()
    if not rows:
        return None
    # Prefer highest confidence
    best = max(rows, key=lambda r: r.confidence or 0.0)
    if (best.confidence or 0) < settings.field_confidence_high * 0.5:
        return StructuredHit(
            field_name=best.field_name,
            field_value=best.field_value,
            source_page=best.source_page,
            confidence=best.confidence or 0.3,
            document_id=best.document_id,
        )
    return StructuredHit(
        field_name=best.field_name,
        field_value=best.field_value,
        source_page=best.source_page,
        confidence=best.confidence or 0.8,
        document_id=best.document_id,
    )


def semantic_search(
    session: Session,
    question: str,
    document_ids: Optional[list[str]] = None,
) -> list[SemanticHit]:
    settings = get_settings()
    emb = embed_query(question)
    raw = vector_store.query_chunks(
        emb, top_k=settings.retrieval_top_k, document_ids=document_ids
    )
    ids = (raw.get("ids") or [[]])[0]
    docs = (raw.get("documents") or [[]])[0]
    metas = (raw.get("metadatas") or [[]])[0]
    dists = (raw.get("distances") or [[]])[0]

    candidates: list[tuple[str, str, dict[str, Any], float]] = []
    for chroma_id, doc_text, meta, dist in zip(ids, docs, metas, dists):
        # cosine distance → similarity approx
        score = 1.0 - float(dist) if dist is not None else 0.0
        candidates.append((chroma_id, doc_text or "", meta or {}, score))

    if not candidates:
        return []

    ranked = rerank(question, [c[1] for c in candidates], top_k=settings.rerank_top_k)
    hits: list[SemanticHit] = []
    for idx, rscore in ranked:
        chroma_id, content, meta, base = candidates[idx]
        chunk_id = meta.get("chunk_id") or chroma_id
        # Prefer DB chunk if present
        chunk = session.get(Chunk, chunk_id) if chunk_id else None
        page = meta.get("page_no")
        if page == -1:
            page = None
        hits.append(
            SemanticHit(
                chunk_id=chunk.id if chunk else str(chunk_id),
                document_id=meta.get("document_id") or (chunk.document_id if chunk else ""),
                content=chunk.content if chunk else content,
                page_no=chunk.page_no if chunk else page,
                section_path=chunk.section_path if chunk else meta.get("section_path"),
                score=float(rscore) if rscore > 1 else max(float(rscore), base),
            )
        )
    return hits
