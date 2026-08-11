"""FastAPI application entrypoint."""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

# HuggingFace tokenizers spins up its own Rust thread pool. This app calls
# the embedding/reranker models from several worker threads (startup warm-up,
# background ingestion, chat retrieval), and that combination can deadlock
# the tokenizer mid-encode — leaving an upload stuck in "processing" forever
# while holding the SQLite write lock. Must be set before transformers loads.
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from sqlmodel import select  # noqa: E402

from app.api import chat, documents  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db.models import Document  # noqa: E402
from app.db.session import init_db, session_scope  # noqa: E402
from app.schemas.api_models import HealthResponse  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger(__name__)


def _requeue_stuck_ingestions() -> None:
    """Documents left in 'processing' after a crash/restart have no
    background task running for them anymore — re-run ingestion so they
    don't spin forever instead of surfacing as failed to the user."""
    from app.ingestion.pipeline import run_ingestion

    with session_scope() as session:
        stuck = session.exec(
            select(Document).where(Document.status == "processing")
        ).all()
        stuck_ids = [d.id for d in stuck]

    for doc_id in stuck_ids:
        logger.warning("Re-queuing stuck ingestion for document %s", doc_id)
        asyncio.create_task(run_ingestion(doc_id))


def _warm_models() -> None:
    """Load the embedding + reranker weights once at boot, in the background.
    Otherwise the first question of every server run pays several seconds of
    model loading before retrieval even starts."""
    try:
        from app.retrieval.embedder import embed_query
        from app.retrieval.reranker import rerank

        embed_query("warm up")
        rerank("warm up", ["warm up passage"], top_k=1)
        logger.info("Retrieval models warmed")
    except Exception as e:  # noqa: BLE001 - warming is best-effort
        logger.warning("Model warm-up skipped: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    settings.ensure_dirs()
    init_db()
    logger.info("DB initialized at %s", settings.sqlite_path)
    _requeue_stuck_ingestions()
    if settings.warm_models_on_startup:
        asyncio.create_task(asyncio.to_thread(_warm_models))
    yield


app = FastAPI(
    title="Multimodal Personal Document Assistant",
    version="0.1.0",
    lifespan=lifespan,
)

settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(documents.router)
app.include_router(chat.router)


@app.get("/health", response_model=HealthResponse)
def health():
    from app.generation.llm import active_provider

    s = get_settings()
    return HealthResponse(
        status="ok",
        detail={
            "llm_provider": active_provider() or "none",
            "gemini_configured": bool(s.gemini_api_key),
            "anthropic_configured": bool(s.anthropic_api_key),
            "llamaparse_enabled": s.enable_llamaparse_fallback,
            "chroma_embedded": s.use_embedded_chroma,
        },
    )
