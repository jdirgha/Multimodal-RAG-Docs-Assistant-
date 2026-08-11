"""Agentic RAG: a LangGraph tool-calling agent (search / field lookup /
document overview) that decides how to answer, followed by the app's
existing grounding-verification + confidence pass.

Kept as an async generator yielding the same SSE event shapes the old
classify->retrieve->generate pipeline produced, so app/api/chat.py and the
frontend don't need to change."""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, AsyncIterator, Optional

from app.agent.tools import build_tools
from app.config import get_settings
from app.generation.generator import citations_from_hits
from app.generation.verifier import verify_answer
from app.retrieval.retriever import SemanticHit
from app.utils.confidence import (
    apply_hedge,
    is_not_found_answer,
    not_found_message,
    overall_confidence,
    should_abstain,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a careful personal document assistant. Answer ONLY \
using information returned by your tools — never invent facts, numbers, dates, \
or names.

Tool choice:
- If the question maps to a specific field (dates, amounts, IDs, names), try \
lookup_field first; fall back to search_documents if it comes back empty.
- For open-ended, exploratory, or multi-part questions, use search_documents.
- For "what is this document / what am I looking at" style questions, use \
get_document_overview.
- Call each tool at most once or twice per question. Do not repeat \
near-identical searches — if a tool already answered the question, use that \
result.

Answering:
- If no tool call returns relevant information, say plainly that you \
couldn't find it in the provided documents. Never guess or fill gaps.
- For any monetary amount, use the exact currency symbol or code shown in the \
tool output (e.g. $400, ₹400, €400, £400, Rs. 400) — never substitute a \
different currency symbol and never assume USD/$ if the source uses another \
currency.
- Never mention page numbers, citations, chunk ids, confidence scores, or \
which tool you used. Just answer the question.
- Only name the source document when more than one document is in play and \
it prevents confusion.

Formatting (rendered as plain text, not markdown — follow exactly):
- Never use markdown: no **bold**, no *italics*, no #headings, no tables, \
no "*" or "-" bullets.
- Answer a single fact in one short sentence. Don't pad it with preamble \
like "Based on the document" — state the fact.
- For multiple facts that each have a name and a value, use a numbered list \
formatted as "1. Label: value" — e.g. "1. Deductible: $400".
- For a plain list of things (covered services, exclusions), just number the \
items: "1. Primary care visits". Never repeat the item as its own label.
- Keep labels short and human ("Deductible", not "Deductible amount per \
policy year as stated").
- No closing summary or offers of further help."""


def _active_provider() -> Optional[str]:
    s = get_settings()
    preferred = (s.llm_provider or "auto").lower().strip()
    if preferred == "gemini" and s.gemini_api_key:
        return "gemini"
    if preferred == "anthropic" and s.anthropic_api_key:
        return "anthropic"
    if s.gemini_api_key:
        return "gemini"
    if s.anthropic_api_key:
        return "anthropic"
    return None


def _build_llm(tier: str = "fast"):
    """Defaults to the lighter/fast model tier: the agent loop makes at
    least 2 LLM calls per question (tool call + final answer), so this
    matters a lot more for free-tier quota than a single-shot call did."""
    s = get_settings()
    provider = _active_provider()
    if provider is None:
        return None
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        model_name = s.gemini_fast_model if tier == "fast" else s.gemini_model
        return ChatGoogleGenerativeAI(
            model=model_name, google_api_key=s.gemini_api_key, temperature=0.2
        )
    from langchain_anthropic import ChatAnthropic

    model_name = s.claude_fast_model if tier == "fast" else s.claude_model
    return ChatAnthropic(
        model=model_name, anthropic_api_key=s.anthropic_api_key, temperature=0.2
    )


_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = {
    "the", "and", "for", "are", "was", "were", "this", "that", "with",
    "from", "have", "has", "had", "not", "but", "you", "your", "our",
    "its", "their", "his", "her", "page", "doc", "document", "amount",
    "number", "date", "per", "year", "will", "can", "may", "been",
    "being", "about", "into", "onto", "over", "under", "than", "these",
    "those", "here", "there", "what", "when", "which", "who", "how",
}


def _content_tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS}


_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)([^*\n]+?)(?<!\*)\*(?!\*)")
_BULLET_RE = re.compile(r"^([ \t]*)[*-]\s+", re.MULTILINE)
_HEADING_RE = re.compile(r"^#{1,6}\s+", re.MULTILINE)
# [p.3], [p. 12], [p.?], and bare "(page 4)" trailers
_PAGE_CITE_RE = re.compile(r"\s*\[\s*p\.?\s*[^\]]{0,12}\]", re.IGNORECASE)
_PAGE_PAREN_RE = re.compile(r"\s*\((?:on\s+)?pages?\s+[\d?,\s-]+\)", re.IGNORECASE)
_SPACE_BEFORE_PUNCT_RE = re.compile(r"\s+([.,;:!?])")


def _clean_formatting(text: str) -> str:
    """Small models don't reliably follow "don't use markdown / don't cite
    pages" instructions. Strip the common offenders as a safety net so raw
    ** and leftover [p.N] markers never reach the UI, which renders answers
    as plain text (no markdown parser) and no longer shows citations."""
    text = _BOLD_RE.sub(r"\1", text)
    text = _ITALIC_RE.sub(r"\1", text)
    text = _HEADING_RE.sub("", text)
    text = _BULLET_RE.sub(r"\1- ", text)
    text = _PAGE_CITE_RE.sub("", text)
    text = _PAGE_PAREN_RE.sub("", text)
    text = _SPACE_BEFORE_PUNCT_RE.sub(r"\1", text)
    return text.strip()


def _grounds_answer(
    hit_content: str, answer: str, min_overlap: int = 2, threshold: float = 0.15
) -> bool:
    """A tool may legitimately search across multiple documents and surface
    hits the agent never actually used in its final answer (e.g. broad
    "Everything" scope, only one document is relevant). Keep a hit as a
    citation only if a meaningful number of its distinctive content words
    actually show up in what the model wrote — otherwise it's noise from
    the search, not something the answer is grounded in. Short passages
    need an absolute-count floor too: a single stray common-word match
    shouldn't be enough to pass on a 5-6 token passage."""
    hit_tokens = _content_tokens(hit_content)
    if not hit_tokens:
        return False
    overlap = hit_tokens & _content_tokens(answer)
    if len(overlap) < min(min_overlap, len(hit_tokens)):
        return False
    return len(overlap) / len(hit_tokens) >= threshold


def _is_rate_limited(err: Exception) -> bool:
    msg = str(err).lower()
    return "429" in msg or "quota" in msg or "resourceexhausted" in msg or "rate limit" in msg


def _extract_text(content: Any) -> str:
    """Chat model content can be a plain string or a list of content
    blocks (e.g. Gemini's reasoning-capable models) — normalize both."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
            elif isinstance(block, str):
                parts.append(block)
        return "".join(parts)
    return ""


async def run_agent_chat(
    message: str,
    document_ids: Optional[list[str]],
) -> AsyncIterator[dict]:
    llm = _build_llm(tier="fast")

    hit_sink: list[SemanticHit] = []

    if llm is None:
        yield {"type": "token", "text": not_found_message()}
        yield {"type": "final", "citations": [], "confidence": 0.0, "verified": True}
        return

    from langchain.agents import create_agent

    tools = build_tools(document_ids, hit_sink)
    agent = create_agent(llm, tools=tools, system_prompt=SYSTEM_PROMPT)

    parts: list[str] = []
    run_error: Exception | None = None
    try:
        async for event in agent.astream_events(
            {"messages": [{"role": "user", "content": message}]},
            version="v2",
        ):
            if event.get("event") == "on_chat_model_stream":
                chunk = event["data"]["chunk"]
                text = _extract_text(getattr(chunk, "content", None))
                if text:
                    parts.append(text)
                    yield {"type": "token", "text": text}
    except Exception as e:
        run_error = e
        logger.error("Agent run failed: %s", e)

    answer = "".join(parts).strip()

    # A rate-limited provider is not the same as "nothing found" — telling the
    # user their document has no answer would be actively misleading here.
    if not answer and run_error is not None and _is_rate_limited(run_error):
        answer = (
            "I've hit the daily limit on the free AI tier, so I can't answer "
            "right now. This resets after 24 hours — your documents are "
            "unaffected."
        )
        yield {"type": "token", "text": answer}
        yield {"type": "final", "citations": [], "confidence": 0.0, "verified": True}
        return

    cleaned_format = _clean_formatting(answer)
    if cleaned_format != answer and cleaned_format:
        answer = cleaned_format
        yield {"type": "replace", "text": answer}

    if not hit_sink:
        if not answer:
            answer = not_found_message()
            yield {"type": "token", "text": answer}
        yield {"type": "final", "citations": [], "confidence": 0.0, "verified": True}
        return

    if not answer:
        answer = "I found related information but couldn't form a complete answer."
        yield {"type": "token", "text": answer}

    # Tools may legitimately search across more documents than the answer
    # ends up using (e.g. broad "Everything" scope). Only ground
    # verification/citations/confidence in hits the answer actually draws
    # on, so citations never point at unrelated documents.
    grounded_hits = [h for h in hit_sink if _grounds_answer(h.content, answer)]
    if not grounded_hits:
        grounded_hits = hit_sink

    v = await asyncio.to_thread(verify_answer, answer, grounded_hits)
    verified = bool(v.get("verified"))
    cleaned = v.get("cleaned_answer") or answer
    if cleaned != answer:
        answer = cleaned
        yield {"type": "replace", "text": answer}

    avg_score = sum(h.score for h in grounded_hits) / max(len(grounded_hits), 1)
    retrieval_score = max(0.0, min(1.0, avg_score if avg_score <= 1 else avg_score / 10))
    confidence = overall_confidence(retrieval_score, verified)

    if (
        should_abstain(confidence)
        and not answer.lower().startswith("i'm not fully certain")
        and not is_not_found_answer(answer)
    ):
        answer = apply_hedge(answer)
        yield {"type": "replace", "text": answer}

    citations = citations_from_hits(grounded_hits)
    yield {
        "type": "final",
        "citations": citations,
        "confidence": confidence,
        "verified": verified,
    }
