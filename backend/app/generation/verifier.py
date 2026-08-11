"""Claim-vs-source verification pass (second LLM call)."""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.generation.llm import complete, llm_configured
from app.generation.prompts import VERIFY_PROMPT
from app.retrieval.retriever import SemanticHit
from app.utils.confidence import apply_hedge, is_not_found_answer

logger = logging.getLogger(__name__)


def _extract_json(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            return json.loads(m.group(0))
        raise


def verify_answer(answer: str, hits: list[SemanticHit]) -> dict[str, Any]:
    """
    Returns {all_supported: bool, claims: [...], cleaned_answer: str, verified: bool}
    """
    sources = "\n\n".join(
        f"[{h.chunk_id}] page={h.page_no}\n{h.content}" for h in hits
    ) or "(no sources)"

    if not llm_configured():
        nums = re.findall(r"\$?[\d,]+\.?\d*", answer)
        src_lower = sources.lower()
        supported = True
        if is_not_found_answer(answer):
            return {
                "all_supported": True,
                "claims": [],
                "cleaned_answer": answer,
                "verified": True,
            }
        for n in nums:
            if n and n.lower() not in src_lower and n.replace(",", "") not in src_lower.replace(",", ""):
                supported = False
                break
        cleaned = answer if supported else apply_hedge(answer)
        return {
            "all_supported": supported,
            "claims": [],
            "cleaned_answer": cleaned,
            "verified": supported,
        }

    prompt = VERIFY_PROMPT.format(answer=answer, sources=sources)
    try:
        raw = complete(prompt, tier="fast", max_tokens=800)
        data = _extract_json(raw)
    except Exception as e:
        logger.warning("Verify failed: %s", e)
        return {
            "all_supported": False,
            "claims": [],
            "cleaned_answer": answer,
            "verified": False,
        }

    all_supported = bool(data.get("all_supported"))
    claims = data.get("claims") or []
    cleaned = answer
    if not all_supported:
        unsupported = [c for c in claims if not c.get("supported")]
        if (
            unsupported
            and not cleaned.lower().startswith("i'm not fully certain")
            and not is_not_found_answer(cleaned)
        ):
            cleaned = apply_hedge(cleaned)

    return {
        "all_supported": all_supported,
        "claims": claims,
        "cleaned_answer": cleaned,
        "verified": all_supported,
    }
