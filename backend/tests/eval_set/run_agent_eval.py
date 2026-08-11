"""Accuracy eval against the real agent path.

Unlike test_eval.py (which exercises the older classify -> retrieve -> generate
functions), this drives app.agent.graph.run_agent_chat — the same code the
/chat endpoint uses — so the score reflects what users actually get.

Each fixture is ingested into a throwaway database/vector store, so a run
never touches real uploaded documents.

    python -m tests.eval_set.run_agent_eval
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

FIXTURES = Path(__file__).parent / "fixtures"
QUESTIONS = Path(__file__).parent / "questions.json"


def _isolate_state() -> Path:
    """Point every persistence path at a temp dir before app.config is cached."""
    tmp = Path(tempfile.mkdtemp(prefix="agent_eval_"))
    os.environ["SQLITE_PATH"] = str(tmp / "eval.db")
    os.environ["UPLOADS_DIR"] = str(tmp / "uploads")
    os.environ["PARSED_DIR"] = str(tmp / "parsed")
    os.environ["CHROMA_PERSIST_DIR"] = str(tmp / "chroma")
    os.environ["USE_EMBEDDED_CHROMA"] = "true"
    os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

    from app.config import get_settings

    get_settings.cache_clear()
    from app.db import session as sess

    sess._engine = None
    sess.init_db()
    return tmp


async def _ingest(filename: str) -> str:
    from app.config import get_settings
    from app.db.models import Document
    from app.db.session import session_scope
    from app.ingestion.pipeline import content_hash, run_ingestion

    settings = get_settings()
    settings.ensure_dirs()
    data = (FIXTURES / filename).read_bytes()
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


async def _answer(question: str, document_ids: list[str]) -> str:
    from app.agent.graph import run_agent_chat

    parts: list[str] = []
    async for event in run_agent_chat(question, document_ids):
        if event.get("type") == "token":
            parts.append(event.get("text", ""))
        elif event.get("type") == "replace":
            parts = [event.get("text", "")]
    return "".join(parts).strip()


def _contains_any(answer: str, needles: list[str]) -> bool:
    a = answer.lower()
    return any(n.lower() in a for n in needles)


def _is_refusal(answer: str) -> bool:
    from app.utils.confidence import is_not_found_answer

    return is_not_found_answer(answer)


async def main() -> int:
    _isolate_state()

    questions = json.loads(QUESTIONS.read_text())
    # run_ingestion kicks off background enrichment (classification +
    # structured fields). lookup_field depends on it, so let it settle
    # before asking rather than racing it.
    doc_map: dict[str, str] = {}
    for q in questions:
        for fixture in q["document_fixtures"]:
            if fixture not in doc_map:
                doc_map[fixture] = await _ingest(fixture)
    await asyncio.sleep(8)

    results = []
    for q in questions:
        ids = [doc_map[f] for f in q["document_fixtures"]]
        try:
            answer = await _answer(q["question"], ids)
        except Exception as e:  # noqa: BLE001 - a crash is a failed case, not a crashed run
            answer = f"<error: {e}>"

        expected = q.get("expected_answer_contains") or []
        # "not found" in the expected list marks a question the assistant is
        # supposed to refuse; accept any phrasing of a refusal, not the one
        # literal string, since the wording is model-dependent.
        if any(n.lower() == "not found" for n in expected):
            ok = _is_refusal(answer)
        else:
            ok = _contains_any(answer, expected)
            # Claiming ignorance about something present in the document is
            # still wrong, even though it reads as safe.
            if ok and _is_refusal(answer):
                ok = False

        results.append({"id": q["id"], "ok": ok, "answer": answer})

    passed = sum(1 for r in results if r["ok"])
    total = len(results)

    print("\n" + "=" * 68)
    for r in results:
        mark = "PASS" if r["ok"] else "FAIL"
        print(f"[{mark}] {r['id']}")
        print(f"       {r['answer'][:150]}")
    print("=" * 68)
    print(f"Accuracy: {passed}/{total} = {100 * passed / total:.0f}%\n")

    out = Path(__file__).parent / "agent_eval_results.json"
    out.write_text(json.dumps({"passed": passed, "total": total, "results": results}, indent=2))
    print(f"Wrote {out}")
    return 0 if passed == total else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
