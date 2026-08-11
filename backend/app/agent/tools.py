"""LangChain tools the agent can call, scoped to one chat request
(a document_ids filter) via closures from build_tools().

Each tool opens its own short-lived DB session inside its worker thread
rather than sharing one across calls — LangGraph/LangChain may execute
multiple tool calls concurrently, and a SQLAlchemy Session is not safe to
share across threads."""

from __future__ import annotations

import asyncio
from typing import Optional

from langchain_core.tools import tool
from sqlmodel import select

from app.db.models import Document
from app.db.session import session_scope
from app.retrieval.hybrid import hybrid_search
from app.retrieval.retriever import SemanticHit, structured_lookup
from app.schemas.document_types import FIELD_ALIASES

KNOWN_FIELDS = sorted(FIELD_ALIASES.keys())


def _hit_key(h: SemanticHit) -> str:
    return h.chunk_id


def build_tools(document_ids: Optional[list[str]], hit_sink: list[SemanticHit]):
    """Returns a list of LangChain tools bound to this request's scope.
    Every tool call that surfaces document content also appends a
    SemanticHit to hit_sink so the caller can build citations + run
    grounding verification after the agent finishes."""

    def _add_hit(hit: SemanticHit) -> None:
        if not any(_hit_key(hit) == _hit_key(h) for h in hit_sink):
            hit_sink.append(hit)

    @tool
    async def search_documents(query: str) -> str:
        """Hybrid (keyword + semantic) search over the user's uploaded
        documents. Use this for open-ended questions, or when you need to
        find a specific fact, clause, or number. Call it once per distinct
        topic — don't repeat near-identical queries."""

        def _do() -> tuple[list[SemanticHit], dict[str, str]]:
            with session_scope() as s:
                hits = hybrid_search(s, query, document_ids)
                names: dict[str, str] = {}
                for doc_id in {h.document_id for h in hits if h.document_id}:
                    doc = s.get(Document, doc_id)
                    if doc:
                        names[doc_id] = doc.filename
                return hits, names

        hits, names = await asyncio.to_thread(_do)
        if not hits:
            return "No matching passages found in the selected documents."
        for h in hits:
            _add_hit(h)
        parts = []
        for h in hits:
            label = names.get(h.document_id, "document")
            parts.append(f"(from {label}): {h.content}")
        return "\n\n---\n\n".join(parts)

    @tool
    async def lookup_field(field_name: str) -> str:
        """Look up a single structured field already extracted from the
        document (fast, exact — prefer this over search_documents when the
        question maps cleanly to a known field). Returns the value, or
        'not found' if this field wasn't extracted."""

        def _do():
            with session_scope() as s:
                return structured_lookup(s, field_name, document_ids)

        hit = await asyncio.to_thread(_do)
        if not hit:
            return f"Field '{field_name}' was not found in the selected documents."
        _add_hit(
            SemanticHit(
                chunk_id=f"field:{hit.field_name}:{hit.document_id}",
                document_id=hit.document_id,
                content=hit.field_value,
                page_no=hit.source_page,
                section_path=hit.field_name,
                score=hit.confidence,
            )
        )
        return f"{field_name} = {hit.field_value}"

    lookup_field.description = (
        lookup_field.description
        + " Valid field_name values: "
        + ", ".join(KNOWN_FIELDS)
        + "."
    )

    @tool
    async def get_document_overview() -> str:
        """Get the filename, document type, and opening text of every
        document in scope. Use this for identity/summary questions like
        'what is this document?' or 'what am I looking at?' — read the
        opening text and answer directly instead of guessing."""

        def _load() -> str:
            with session_scope() as s:
                stmt = select(Document).where(
                    Document.status.in_(["ready", "needs_review"])
                )
                if document_ids:
                    stmt = stmt.where(Document.id.in_(document_ids))
                docs = s.exec(stmt).all()
                if not docs:
                    return "No documents are currently available."
                blocks = []
                for d in docs:
                    opening = ""
                    if d.parsed_markdown_path:
                        try:
                            from pathlib import Path

                            opening = Path(d.parsed_markdown_path).read_text(
                                encoding="utf-8"
                            )[:1200]
                        except Exception:
                            opening = ""
                    blocks.append(
                        f"Document '{d.filename}' (type: {d.doc_type or 'unclassified'}):\n"
                        f"{opening}"
                    )
                    _add_hit(
                        SemanticHit(
                            chunk_id=f"overview:{d.id}",
                            document_id=d.id,
                            content=opening,
                            page_no=1,
                            section_path="Document overview",
                            score=0.6,
                        )
                    )
                return "\n\n---\n\n".join(blocks)

        return await asyncio.to_thread(_load)

    return [search_documents, lookup_field, get_document_overview]
