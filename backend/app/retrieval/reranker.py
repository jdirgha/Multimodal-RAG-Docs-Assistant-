"""BGE-reranker wrapper."""

from __future__ import annotations

import logging
import threading
from functools import lru_cache
from typing import Sequence

from app.config import get_settings

logger = logging.getLogger(__name__)

# See embedder._model_lock — same concurrent-load hazard applies here.
_reranker_lock = threading.Lock()


@lru_cache(maxsize=1)
def _load_reranker_uncached():
    settings = get_settings()
    try:
        from sentence_transformers import CrossEncoder

        logger.info("Loading reranker %s", settings.reranker_model)
        return CrossEncoder(settings.reranker_model)
    except Exception as e:
        logger.warning("Reranker unavailable (%s); using lexical fallback", e)
        return None


def _load_reranker():
    with _reranker_lock:
        return _load_reranker_uncached()


def rerank(query: str, passages: Sequence[str], top_k: int = 5) -> list[tuple[int, float]]:
    """Return list of (original_index, score) sorted desc, length <= top_k."""
    if not passages:
        return []
    model = _load_reranker()
    if model is None:
        # Simple lexical overlap fallback
        q_tokens = set(query.lower().split())
        scored = []
        for i, p in enumerate(passages):
            p_tokens = set(p.lower().split())
            overlap = len(q_tokens & p_tokens) / max(len(q_tokens), 1)
            scored.append((i, float(overlap)))
        scored.sort(key=lambda x: x[1], reverse=True)
        return scored[:top_k]

    pairs = [[query, p] for p in passages]
    scores = model.predict(pairs)
    ranked = sorted(enumerate(float(s) for s in scores), key=lambda x: x[1], reverse=True)
    return ranked[:top_k]
