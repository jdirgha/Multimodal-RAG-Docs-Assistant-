"""Optional Ragas evaluation runner (faithfulness, answer relevancy, context precision)."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FIXTURES = Path(__file__).parent / "fixtures"
QUESTIONS = Path(__file__).parent / "questions.json"


async def run_pipeline_answers(outdir: Path):
    from uuid import uuid4

    from app.config import get_settings
    from app.db.models import Document
    from app.db.session import init_db, session_scope
    from app.ingestion.pipeline import content_hash, run_ingestion
    from app.retrieval.retriever import classify_question, semantic_search, structured_lookup
    from app.generation.generator import format_structured_answer, generate_sync
    from app.db import session as sess

    data = outdir / "data"
    data.mkdir(parents=True, exist_ok=True)
    os.environ["SQLITE_PATH"] = str(data / "eval.db")
    os.environ["UPLOADS_DIR"] = str(data / "uploads")
    os.environ["PARSED_DIR"] = str(data / "parsed")
    os.environ["CHROMA_PERSIST_DIR"] = str(data / "chroma")
    get_settings.cache_clear()
    sess._engine = None
    init_db()
    settings = get_settings()
    settings.ensure_dirs()

    questions = json.loads(QUESTIONS.read_text())
    doc_map: dict[str, str] = {}
    rows = []

    for q in questions:
        ids = []
        for fix in q["document_fixtures"]:
            if fix not in doc_map:
                src = FIXTURES / fix
                raw = src.read_bytes()
                doc_id = str(uuid4())
                dest = settings.uploads_dir / f"{doc_id}.md"
                dest.write_bytes(raw)
                with session_scope() as session:
                    session.add(
                        Document(
                            id=doc_id,
                            filename=fix,
                            status="processing",
                            raw_file_path=str(dest),
                            content_hash=content_hash(raw),
                        )
                    )
                await run_ingestion(doc_id)
                doc_map[fix] = doc_id
            ids.append(doc_map[fix])

        kind, field = classify_question(q["question"])
        contexts: list[str] = []
        with session_scope() as session:
            answer = ""
            if kind == "structured" and field:
                hit = structured_lookup(session, field, ids)
                if hit:
                    answer = format_structured_answer(hit)
                    contexts = [hit.field_value]
            if not answer:
                hits = semantic_search(session, q["question"], ids)
                contexts = [h.content for h in hits]
                answer = generate_sync(q["question"], hits)

        rows.append(
            {
                "question": q["question"],
                "answer": answer,
                "contexts": contexts,
                "ground_truth": " or ".join(q["expected_answer_contains"]),
                "id": q["id"],
            }
        )

    (outdir / "results.json").write_text(json.dumps(rows, indent=2))
    return rows


def maybe_ragas(rows, outdir: Path):
    try:
        from datasets import Dataset
        from ragas import evaluate
        from ragas.metrics import answer_relevancy, context_precision, faithfulness
    except Exception as e:
        print(f"Ragas not available or failed to import: {e}")
        print("Wrote results.json only.")
        return

    ds = Dataset.from_list(
        [
            {
                "question": r["question"],
                "answer": r["answer"],
                "contexts": r["contexts"] or [""],
                "ground_truth": r["ground_truth"],
            }
            for r in rows
        ]
    )
    result = evaluate(ds, metrics=[faithfulness, answer_relevancy, context_precision])
    print(result)
    (outdir / "ragas_scores.json").write_text(json.dumps(dict(result), indent=2, default=str))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--outdir", default=str(Path(__file__).parent / "output"))
    parser.add_argument("--ragas", action="store_true")
    args = parser.parse_args()
    outdir = Path(args.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    rows = asyncio.run(run_pipeline_answers(outdir))
    # Simple pass rate
    questions = {q["id"]: q for q in json.loads(QUESTIONS.read_text())}
    passed = 0
    for r in rows:
        q = questions[r["id"]]
        if any(n.lower() in r["answer"].lower() for n in q["expected_answer_contains"]):
            passed += 1
    print(f"Simple match pass rate: {passed}/{len(rows)}")
    if args.ragas:
        maybe_ragas(rows, outdir)


if __name__ == "__main__":
    main()
