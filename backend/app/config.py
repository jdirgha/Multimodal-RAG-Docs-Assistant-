"""Application settings via pydantic-settings."""

from functools import lru_cache
from pathlib import Path
from typing import Union

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM provider: auto | gemini | anthropic
    # auto = prefer Gemini if GEMINI_API_KEY set, else Anthropic
    llm_provider: str = "auto"

    # API keys
    gemini_api_key: str = ""
    anthropic_api_key: str = ""
    llamaparse_api_key: str = ""

    # Feature flags
    enable_llamaparse_fallback: bool = False
    enable_ocr: bool = True
    # Skip docling's ML pipeline for PDFs that already carry a usable text
    # layer (tens of seconds -> milliseconds). Scanned PDFs still get docling.
    fast_pdf_parse: bool = True
    # Warm the embedding/reranker models at startup so the first question
    # doesn't pay the model-load cost.
    warm_models_on_startup: bool = True

    # Models
    gemini_model: str = "gemini-flash-latest"
    gemini_fast_model: str = "gemini-flash-lite-latest"
    claude_model: str = "claude-sonnet-4-20250514"
    claude_fast_model: str = "claude-haiku-4-5-20251001"
    # bge-small over bge-large: ~6x faster to embed and 10x smaller to load,
    # which dominates upload time. Hybrid BM25 + cross-encoder reranking
    # recovers most of the retrieval quality difference.
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    reranker_model: str = "BAAI/bge-reranker-base"

    # Paths
    data_dir: Path = Path("./data")
    uploads_dir: Path = Path("./data/uploads")
    parsed_dir: Path = Path("./data/parsed")
    sqlite_path: Path = Path("./data/app.db")
    chroma_host: str = "localhost"
    chroma_port: int = 8001
    chroma_persist_dir: Path = Path("./data/chroma")
    use_embedded_chroma: bool = True

    # Chunking
    chunk_size_tokens: int = 500
    chunk_overlap_pct: float = 0.15

    # Retrieval
    retrieval_top_k: int = 15
    rerank_top_k: int = 5
    confidence_abstain_threshold: float = 0.55
    field_confidence_high: float = 0.75
    parse_confidence_low: float = 0.45

    # Auth (v1: single local user)
    default_user_id: str = "local"

    # CORS
    cors_origins: list[str] = ["http://localhost:3000", "http://127.0.0.1:3000"]

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors(cls, v: Union[str, list[str]]) -> list[str]:
        if isinstance(v, str):
            v = v.strip()
            if v.startswith("["):
                import json

                return json.loads(v)
            return [s.strip() for s in v.split(",") if s.strip()]
        return v

    def ensure_dirs(self) -> None:
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.parsed_dir.mkdir(parents=True, exist_ok=True)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        if self.use_embedded_chroma:
            self.chroma_persist_dir.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    return Settings()
