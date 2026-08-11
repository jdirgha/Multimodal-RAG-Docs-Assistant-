"""Eval harness: ingest fixtures, ask questions, score with simple checks + optional Ragas."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FIXTURES = Path(__file__).parent / "fixtures"
QUESTIONS = Path(__file__).parent / "questions.json"


def load_questions():
    return json.loads(QUESTIONS.read_text())


@pytest.fixture(scope="module")
def app_env(tmp_path_factory):
    data = tmp_path_factory.mktemp("data")
    import os

    os.environ["SQLITE_PATH"] = str(data / "eval.db")
    os.environ["UPLOADS_DIR"] = str(data / "uploads")
    os.environ["PARSED_DIR"] = str(data / "parsed")
    os.environ["CHROMA_PERSIST_DIR"] = str(data / "chroma")
    os.environ["USE_EMBEDDED_CHROMA"] = "true"
    # Clear cached settings
    from app.config import get_settings

    get_settings.cache_clear()
    from app.db.session import init_db, get_engine

    global _engine
    from app.db import session as sess

    sess._engine = None
    init_db()
    return data


async def _ingest_fixture(filename: str) -> str:
    from app.config import get_settings
    from app.db.models import Document
    from app.db.session import session_scope
    from app.ingestion.pipeline import content_hash, run_ingestion
    from uuid import uuid4

    settings = get_settings()
    settings.ensure_dirs()
    src = FIXTURES / filename
    data = src.read_bytes()
    doc_id = str(uuid4())
    dest = settings.uploads_dir / f"{doc_id}.md"
    dest.write_bytes(data)
    with session_scope() as session:
        session.add(
            Document(
                id=doc_id,
                filename=filename,
                status="processing",
                raw_file_path=str(dest),
                content_hash=content_hash(data),
            )
        )
    await run_ingestion(doc_id)
    return doc_id


def _contains_any(answer: str, needles: list[str]) -> bool:
    a = answer.lower()
    return any(n.lower() in a for n in needles)


@pytest.mark.asyncio
async def test_eval_set_smoke(app_env):
    """Run a subset of eval questions end-to-end without requiring Anthropic."""
    from app.db.session import session_scope
    from app.db.models import Document
    from app.retrieval.retriever import classify_question, structured_lookup, semantic_search
    from app.generation.generator import format_structured_answer, generate_sync
    from app.utils.confidence import confidence_tier

    qs = [q for q in load_questions() if q["id"] in {
        "hi_expiry_clean",
        "hi_premium_clean",
        "bank_closing_balance",
        "abstain_no_answer",
        "hi_deductible",
    }]

    # Cache ingested docs by fixture name
    doc_map: dict[str, str] = {}
    results = []

    for q in qs:
        ids = []
        for fix in q["document_fixtures"]:
            if fix not in doc_map:
                doc_map[fix] = await _ingest_fixture(fix)
            ids.append(doc_map[fix])

        kind, field = classify_question(q["question"])
        with session_scope() as session:
            answer = ""
            conf = 0.0
            if kind == "structured" and field:
                hit = structured_lookup(session, field, ids)
                if hit:
                    answer = format_structured_answer(hit)
                    conf = hit.confidence or 0.5
            if not answer:
                hits = semantic_search(session, q["question"], ids)
                answer = generate_sync(q["question"], hits)
                conf = 0.6 if hits else 0.1

        ok = _contains_any(answer, q["expected_answer_contains"])
        tier = confidence_tier(conf)
        results.append({"id": q["id"], "ok": ok, "tier": tier, "answer": answer[:200]})
        assert ok, f"Eval failed for {q['id']}: {answer}"

    print(json.dumps(results, indent=2))


@pytest.mark.asyncio
async def test_version_conflict_flagged(app_env):
    id1 = await _ingest_fixture("health_insurance_acme.md")
    id2 = await _ingest_fixture("health_insurance_old_policy.md")
    from app.db.session import session_scope
    from app.db.models import Document

    with session_scope() as session:
        d1 = session.get(Document, id1)
        d2 = session.get(Document, id2)
        assert d1 and d2
        assert d1.doc_type == "health_insurance", d1.doc_type
        assert d2.doc_type == "health_insurance", d2.doc_type
        assert d1.has_version_conflict or d2.has_version_conflict
        assert d1.status in ("ready", "needs_review")
        assert d2.status in ("ready", "needs_review")


def test_questions_schema():
    for q in load_questions():
        assert "question" in q
        assert "document_fixtures" in q
        assert "expected_answer_contains" in q
        assert "expected_confidence_tier" in q
        for f in q["document_fixtures"]:
            assert (FIXTURES / f).exists(), f"Missing fixture {f}"
