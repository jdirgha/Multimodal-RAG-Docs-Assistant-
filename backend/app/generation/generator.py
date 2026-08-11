"""Grounded generation with streaming and citation enforcement."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, AsyncIterator

from app.generation.llm import llm_configured, stream_complete, complete
from app.generation.prompts import STRUCTURED_ANSWER, SYSTEM_GROUNDED, USER_GROUNDED
from app.retrieval.retriever import SemanticHit, StructuredHit, is_identity_question
from app.utils.async_utils import iter_in_thread

logger = logging.getLogger(__name__)


def format_structured_answer(hit: StructuredHit) -> str:
    page = hit.source_page if hit.source_page is not None else "?"
    return STRUCTURED_ANSWER.format(
        field_name=hit.field_name,
        page=page,
        value=hit.field_value,
    ) + f" [p.{page}]"


def build_sources_block(hits: list[SemanticHit]) -> str:
    parts = []
    for h in hits:
        page = h.page_no if h.page_no is not None else "?"
        parts.append(
            f"[p.{page}] (section: {h.section_path or 'Document'})\n{h.content}"
        )
    return "\n\n---\n\n".join(parts)


def rewrite_citations(answer: str, hits: list[SemanticHit]) -> str:
    """Replace any leftover UUID/chunk citations with human [p.N] markers."""
    if not answer:
        return answer
    id_to_page = {
        h.chunk_id: h.page_no for h in hits if h.chunk_id and h.page_no is not None
    }
    # Full UUID in brackets
    def repl_uuid(m: re.Match) -> str:
        cid = m.group(1)
        page = id_to_page.get(cid)
        if page is not None:
            return f"[p.{page}]"
        # prefix match (model often truncates)
        for full, page in id_to_page.items():
            if full.startswith(cid) or cid.startswith(full[:8]):
                return f"[p.{page}]"
        return ""

    out = re.sub(
        r"\[([0-9a-fA-F]{6,8}(?:-[0-9a-fA-F]{4}){0,3}(?:-[0-9a-fA-F]{0,12})?)\]",
        repl_uuid,
        answer,
    )
    # Bare truncated ids like [e1e8 or [e1e84447-...
    out = re.sub(
        r"\[\s*([0-9a-fA-F]{4,8})[0-9a-fA-F\-]*\s*\]?",
        repl_uuid,
        out,
    )
    # Clean "chunk_id=..." leftovers
    out = re.sub(r"\[chunk_id=[^\]]+\]", "", out)
    # Collapse leftover empty brackets / spaces
    out = re.sub(r"\s{2,}", " ", out).strip()
    # Ensure at least one page cite if we have hits and none present
    if hits and not re.search(r"\[p\.\d+\]", out):
        page = next((h.page_no for h in hits if h.page_no is not None), None)
        if page is not None:
            out = f"{out} [p.{page}]"
    return out


async def stream_generate(
    question: str,
    hits: list[SemanticHit],
) -> AsyncIterator[str]:
    """Yield answer tokens from the configured LLM."""
    sources = build_sources_block(hits)
    user_prompt = USER_GROUNDED.format(question=question, sources=sources)

    if not llm_configured():
        yield rewrite_citations(_offline_answer(question, hits), hits)
        return

    try:
        parts: list[str] = []
        async for text in iter_in_thread(
            stream_complete,
            user_prompt,
            system=SYSTEM_GROUNDED,
            tier="main",
            max_tokens=1024,
        ):
            if text:
                parts.append(text)
        if not parts:
            text = await asyncio.to_thread(
                complete,
                user_prompt,
                system=SYSTEM_GROUNDED,
                tier="main",
                max_tokens=1024,
            )
            parts = [text] if text else [_offline_answer(question, hits)]
        answer = rewrite_citations("".join(parts), hits)
        # Yield in small chunks for SSE UX
        step = 48
        for i in range(0, len(answer), step):
            yield answer[i : i + step]
    except Exception as e:
        logger.error("LLM stream failed: %s", e)
        yield rewrite_citations(_offline_answer(question, hits), hits)


def _offline_answer(question: str, hits: list[SemanticHit]) -> str:
    """Useful fallback when the LLM is unavailable — never dump raw OCR."""
    if not hits:
        return "not found in the provided documents"

    corpus = "\n".join(h.content for h in hits)
    best = hits[0]
    page = best.page_no if best.page_no is not None else "?"
    cite = f"[p.{page}]"

    if is_identity_question(question) or any(
        k in question.lower() for k in ("tax return", "what document", "what form")
    ):
        identity = _identify_document(corpus)
        if identity:
            return f"{identity} {cite}."
        return (
            f"This looks like a tax or government form based on the uploaded pages, "
            f"but I couldn't extract a clean form title. Try asking a specific question "
            f"like the tax year, refund amount, or form number. {cite}"
        )

    # Specific amount/year asks via light heuristics
    ql = question.lower()
    if "refund" in ql:
        m = re.search(r"(?:refund[^\\n]{0,40})\$?\s*([\d,]+\.\d{2})", corpus, re.I)
        if m:
            return f"The document shows a refund amount of ${m.group(1)} {cite}."
    if "tax year" in ql or "what year" in ql:
        years = re.findall(r"\b(20\d{2})\b", corpus)
        if years:
            return f"The return appears to be for tax year {years[0]} {cite}."

    hard_missing = ("passport", "ssn", "social security", "driver license", "vin ")
    if any(h in ql for h in hard_missing) and not any(h in corpus.lower() for h in hard_missing):
        return "not found in the provided documents"

    # Generic: short paraphrase hint, not a 400-char dump
    form = re.search(r"\bForm\s+\d+[A-Z]?\b", corpus)
    year = re.search(r"\b(20\d{2})\b", corpus)
    bits = []
    if form:
        bits.append(form.group(0))
    if year:
        bits.append(f"({year.group(1)})")
    if bits:
        return (
            f"I found relevant text mentioning {' '.join(bits)}, but couldn't form a "
            f"confident full answer without the language model. Ask a more specific question "
            f"(refund, tax year, form number). {cite}"
        )
    return (
        "I found related pages, but couldn't produce a clear answer from them. "
        f"Try asking for a specific field (tax year, refund, form number). {cite}"
    )


def _identify_document(corpus: str) -> str | None:
    lower = corpus.lower()
    form = re.search(r"\bForm\s+(\d+[A-Z]?)\b", corpus)
    year = None
    ym = re.search(
        r"(?:Massachusetts|Resident)?\s*(?:Income\s*Tax\s*Return).*?\b(20\d{2})\b|\b(20\d{2})\b.*?(?:Income\s*Tax\s*Return|Form\s+\d+)",
        corpus,
        re.I | re.S,
    )
    if ym:
        year = next(g for g in ym.groups() if g)

    if "massachusetts" in lower and ("form 1" in lower or "resident income tax" in lower):
        y = f" for tax year {year}" if year else ""
        fname = form.group(0) if form else "Form 1"
        return (
            f"This is a Massachusetts resident income tax return ({fname}){y}, "
            f"from the Massachusetts Department of Revenue"
        )
    if "form 1040" in lower or "u.s. individual income tax" in lower:
        y = f" for tax year {year}" if year else ""
        return f"This is a U.S. federal individual income tax return (Form 1040){y}"
    if form and ("tax" in lower or "department of revenue" in lower):
        y = f" for {year}" if year else ""
        return f"This appears to be a tax return ({form.group(0)}){y}"
    return None


def generate_sync(question: str, hits: list[SemanticHit]) -> str:
    sources = build_sources_block(hits)
    user_prompt = USER_GROUNDED.format(question=question, sources=sources)
    if not llm_configured():
        return rewrite_citations(_offline_answer(question, hits), hits)
    try:
        return rewrite_citations(
            complete(
                user_prompt,
                system=SYSTEM_GROUNDED,
                tier="main",
                max_tokens=1024,
            ),
            hits,
        )
    except Exception as e:
        logger.error("LLM generate failed: %s", e)
        return rewrite_citations(_offline_answer(question, hits), hits)


def citations_from_hits(hits: list[SemanticHit]) -> list[dict[str, Any]]:
    return [
        {
            "chunk_id": h.chunk_id,
            "document_id": h.document_id,
            "page_no": h.page_no,
            "section_path": h.section_path,
            "excerpt": h.content[:240],
        }
        for h in hits
    ]
