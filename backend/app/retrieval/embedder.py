"""BGE embedding wrapper (sentence-transformers)."""

from __future__ import annotations

import logging
import threading
from functools import lru_cache
from typing import Sequence

import numpy as np

from app.config import get_settings

logger = logging.getLogger(__name__)

# Embedding runs from several worker threads (startup warm-up, ingestion,
# chat retrieval). lru_cache does not serialize concurrent misses, so
# without this lock two threads can each load a full copy of the weights —
# doubling memory and thrashing the GPU/MPS device against itself.
_model_lock = threading.Lock()


@lru_cache(maxsize=1)
def _load_model_uncached():
    settings = get_settings()
    try:
        from sentence_transformers import SentenceTransformer

        logger.info("Loading embedding model %s", settings.embedding_model)
        return SentenceTransformer(settings.embedding_model)
    except Exception as e:
        logger.warning("sentence-transformers unavailable (%s); using hash embedder", e)
        return None


def _load_model():
    with _model_lock:
        return _load_model_uncached()


def _hash_embed(texts: Sequence[str], dim: int = 384) -> list[list[float]]:
    """Deterministic fallback embeddings for offline/dev without model weights."""
    out: list[list[float]] = []
    for t in texts:
        vec = np.zeros(dim, dtype=np.float32)
        for i, tok in enumerate(t.lower().split()):
            h = hash(tok) % dim
            vec[h] += 1.0 + (i % 7) * 0.01
        n = np.linalg.norm(vec)
        if n > 0:
            vec = vec / n
        out.append(vec.tolist())
    return out


def embed_texts(texts: Sequence[str]) -> list[list[float]]:
    if not texts:
        return []
    model = _load_model()
    if model is None:
        return _hash_embed(texts)
    vectors = model.encode(list(texts), normalize_embeddings=True, show_progress_bar=False)
    return [v.tolist() for v in vectors]


def embed_query(text: str) -> list[float]:
    return embed_texts([text])[0]
