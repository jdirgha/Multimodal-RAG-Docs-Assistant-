"""ChromaDB client wrapper (embedded/persistent mode)."""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Any, Optional

from app.config import get_settings

logger = logging.getLogger(__name__)

COLLECTION = "document_chunks"


def _collection_name() -> str:
    """Namespace the collection by embedding model. A Chroma collection is
    fixed to the vector dimension of whatever was first written to it, so
    swapping embedding models would otherwise cause dimension-mismatch
    errors against the existing index. Keying on the model name means an
    old index is simply left untouched rather than corrupted or wiped."""
    model = get_settings().embedding_model
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", model).strip("_").lower()
    return f"{COLLECTION}__{slug}"


@lru_cache(maxsize=1)
def get_chroma_client():
    settings = get_settings()
    settings.ensure_dirs()
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    if settings.use_embedded_chroma:
        return chromadb.PersistentClient(
            path=str(settings.chroma_persist_dir),
            settings=ChromaSettings(anonymized_telemetry=False),
        )
    return chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)


def get_collection():
    client = get_chroma_client()
    return client.get_or_create_collection(
        name=_collection_name(),
        metadata={"hnsw:space": "cosine"},
    )


def upsert_chunks(
    ids: list[str],
    embeddings: list[list[float]],
    documents: list[str],
    metadatas: list[dict[str, Any]],
) -> None:
    if not ids:
        return
    col = get_collection()
    # Chroma metadata values must be scalar
    clean_meta = []
    for m in metadatas:
        clean_meta.append(
            {
                k: (v if isinstance(v, (str, int, float, bool)) or v is None else str(v))
                for k, v in m.items()
                if v is not None
            }
        )
    col.upsert(ids=ids, embeddings=embeddings, documents=documents, metadatas=clean_meta)


def query_chunks(
    embedding: list[float],
    top_k: int = 15,
    document_ids: Optional[list[str]] = None,
) -> dict[str, Any]:
    col = get_collection()
    where = None
    if document_ids:
        if len(document_ids) == 1:
            where = {"document_id": document_ids[0]}
        else:
            where = {"document_id": {"$in": document_ids}}
    kwargs: dict[str, Any] = {
        "query_embeddings": [embedding],
        "n_results": top_k,
        "include": ["documents", "metadatas", "distances"],
    }
    if where:
        kwargs["where"] = where
    try:
        return col.query(**kwargs)
    except Exception as e:
        logger.warning("Chroma query failed: %s", e)
        return {"ids": [[]], "documents": [[]], "metadatas": [[]], "distances": [[]]}


def delete_by_document(document_id: str) -> None:
    col = get_collection()
    try:
        col.delete(where={"document_id": document_id})
    except Exception as e:
        logger.warning("Chroma delete failed for %s: %s", document_id, e)
