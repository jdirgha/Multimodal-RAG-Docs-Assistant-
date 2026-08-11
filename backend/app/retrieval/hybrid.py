"""BM25 (sparse) + dense hybrid retrieval, fused via Reciprocal Rank Fusion
and re-scored with the existing cross-encoder reranker."""

from __future__ import annotations

import logging
import re
from typing import Optional

from sqlmodel import Session, select

from app.config import get_settings
from app.db.models import Chunk
from app.retrieval.embedder import embed_query
from app.retrieval.reranker import rerank
from app.retrieval.retriever import SemanticHit
from app.retrieval import vector_store

logger = logging.getLogger(__name__)

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_RRF_K = 60


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _bm25_search(
    session: Session,
    query: str,
    document_ids: Optional[list[str]],
    top_k: int,
) -> list[tuple[Chunk, float]]:
    """Sparse lexical search over in-scope chunks. Built fresh per query —
    cheap at personal-document-assistant scale, always up to date."""
    from rank_bm25 import BM25Okapi

    stmt = select(Chunk)
    if document_ids:
        stmt = stmt.where(Chunk.document_id.in_(document_ids))
    chunks = session.exec(stmt).all()
    if not chunks:
        return []

    corpus_tokens = [_tokenize(c.content) for c in chunks]
    bm25 = BM25Okapi(corpus_tokens)
    scores = bm25.get_scores(_tokenize(query))
    ranked = sorted(zip(chunks, scores), key=lambda x: x[1], reverse=True)
    return [(c, float(s)) for c, s in ranked[:top_k] if s > 0]


def hybrid_search(
    session: Session,
    query: str,
    document_ids: Optional[list[str]] = None,
) -> list[SemanticHit]:
    """Fuse BM25 lexical search with dense vector search (Reciprocal Rank
    Fusion), then re-score the fused candidate pool with the BGE cross-encoder
    for the final top-k. Catches both keyword-exact asks (policy numbers,
    form codes) and paraphrased/semantic asks in one retrieval call."""
    settings = get_settings()
    top_k = settings.retrieval_top_k

    emb = embed_query(query)
    raw = vector_store.query_chunks(emb, top_k=top_k, document_ids=document_ids)
    dense_ids = (raw.get("ids") or [[]])[0]
    dense_docs = (raw.get("documents") or [[]])[0]
    dense_metas = (raw.get("metadatas") or [[]])[0]

    pool: dict[str, dict] = {}
    for rank_idx, (chroma_id, doc_text, meta) in enumerate(
        zip(dense_ids, dense_docs, dense_metas)
    ):
        meta = meta or {}
        chunk_id = meta.get("chunk_id") or chroma_id
        pool.setdefault(chunk_id, {"content": doc_text or "", "meta": meta})
        pool[chunk_id]["dense_rank"] = rank_idx

    bm25_hits = _bm25_search(session, query, document_ids, top_k)
    for rank_idx, (chunk, _score) in enumerate(bm25_hits):
        entry = pool.setdefault(
            chunk.id,
            {
                "content": chunk.content,
                "meta": {
                    "document_id": chunk.document_id,
                    "chunk_id": chunk.id,
                    "page_no": chunk.page_no if chunk.page_no is not None else -1,
                    "section_path": chunk.section_path or "",
                },
            },
        )
        entry["bm25_rank"] = rank_idx

    if not pool:
        return []

    fused: list[tuple[str, float]] = []
    for chunk_id, info in pool.items():
        score = 0.0
        if "dense_rank" in info:
            score += 1.0 / (_RRF_K + info["dense_rank"] + 1)
        if "bm25_rank" in info:
            score += 1.0 / (_RRF_K + info["bm25_rank"] + 1)
        fused.append((chunk_id, score))
    fused.sort(key=lambda x: x[1], reverse=True)
    fused = fused[: max(top_k, settings.rerank_top_k * 3)]

    candidate_ids = [cid for cid, _ in fused]
    candidate_texts = [pool[cid]["content"] for cid in candidate_ids]
    ranked = rerank(query, candidate_texts, top_k=settings.rerank_top_k)

    hits: list[SemanticHit] = []
    for idx, rscore in ranked:
        chunk_id = candidate_ids[idx]
        info = pool[chunk_id]
        meta = info["meta"]
        chunk = session.get(Chunk, chunk_id)
        page = meta.get("page_no")
        if page == -1:
            page = None
        hits.append(
            SemanticHit(
                chunk_id=chunk.id if chunk else chunk_id,
                document_id=meta.get("document_id") or (chunk.document_id if chunk else ""),
                content=chunk.content if chunk else info["content"],
                page_no=chunk.page_no if chunk else page,
                section_path=chunk.section_path if chunk else meta.get("section_path"),
                score=float(rscore),
            )
        )
    return hits
