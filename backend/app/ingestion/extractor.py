"""Schema-based structured field extraction via LLM JSON mode."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Optional

from app.config import get_settings
from app.generation.llm import complete, llm_configured
from app.schemas.document_types import DOC_TYPES, SCHEMA_BY_TYPE
from app.utils.confidence import text_appears_near

logger = logging.getLogger(__name__)


def _extract_json(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{[\s\S]*\}|\[[\s\S]*\]", text)
        if m:
            return json.loads(m.group(0))
        raise


def _heuristic_classify(snippet: str) -> str:
    lower = (snippet or "").lower()
    if any(
        k in lower
        for k in (
            "income tax return",
            "form 1040",
            "form 1 ",
            "department of revenue",
            "resident income tax",
            "schedule hc",
            "adjusted gross income",
            "tax refund",
        )
    ):
        return "tax_return"
    if any(
        k in lower
        for k in (
            "policy number",
            "health insurance",
            "premium",
            "deductible",
            "coverage limits",
            "insurer",
            "policyholder",
            "covered services",
        )
    ):
        return "health_insurance"
    if any(
        k in lower
        for k in (
            "opening balance",
            "closing balance",
            "statement period",
            "account number",
            "transactions",
        )
    ):
        return "bank_statement"
    if any(k in lower for k in ("driver license", "passport", "date of birth", "id number")):
        return "id_card"
    if "receipt" in lower or "subtotal" in lower:
        return "generic"
    return "generic"


async def classify_document(first_page_text: str) -> str:
    """Cheap/fast classify into health_insurance / bank_statement / id_card / generic."""
    snippet = (first_page_text or "")[:3000]

    # Keyword heuristics resolve most real documents instantly. Only spend an
    # LLM round-trip when they can't tell — this is on the upload critical path.
    heuristic = _heuristic_classify(snippet)
    if heuristic != "generic":
        return heuristic

    if not llm_configured():
        return heuristic

    try:
        label = await asyncio.to_thread(
            complete,
            (
                "Classify this document into exactly one of: "
                f"{', '.join(DOC_TYPES)}.\n"
                "Reply with only the label.\n\n"
                f"Document text:\n{snippet}"
            ),
            tier="fast",
            max_tokens=50,
        )
    except Exception as e:
        logger.warning("LLM classify failed, using heuristic: %s", e)
        return _heuristic_classify(snippet)

    label = label.strip().lower().replace(" ", "_")
    for t in DOC_TYPES:
        if t in label:
            return t
    return "generic"


async def extract_fields(
    markdown: str,
    doc_type: str,
    page_texts: dict[int, str],
) -> list[dict[str, Any]]:
    """
    Run schema-constrained extraction. Returns list of:
    {field_name, field_value, source_page, confidence, extraction_method}
    """
    schema = SCHEMA_BY_TYPE.get(doc_type, SCHEMA_BY_TYPE["generic"])

    if not llm_configured():
        return _heuristic_extract(markdown, schema, page_texts)

    prompt = (
        "Extract structured fields from the document below.\n"
        "Return ONLY valid JSON object matching this schema description:\n"
        f"{json.dumps(schema, indent=2)}\n\n"
        "Also include a parallel object `_sources` mapping each top-level field_name "
        "to the 1-based page number where it appears (integer or null).\n"
        "If a field is not present, omit it or use null.\n"
        "Do NOT invent values. Prefer exact strings/numbers from the document.\n"
        "For any monetary amount, keep the currency symbol or code exactly as it "
        "appears in the document (e.g. $1,200.00, ₹1,200, €1.200,00, £1,200, "
        "Rs. 1,200) — never strip the symbol and never assume USD/$ when the "
        "document uses a different currency.\n"
        # Long list fields (exclusions, covered services) can run to thousands
        # of output tokens and dominate upload latency. They're fully
        # searchable in the chunk index anyway, so keep the structured copy
        # short — it only backs quick field lookups.
        "For list-valued fields, return at most 8 of the most important items, "
        "each a short phrase (under 12 words). Do not reproduce long legal "
        "paragraphs verbatim.\n\n"
        f"Document (Markdown):\n{markdown[:24000]}"
    )
    try:
        raw = await asyncio.to_thread(complete, prompt, tier="main", max_tokens=4096)
        data = _extract_json(raw)
    except Exception as e:
        logger.error("LLM extraction failed: %s", e)
        return _heuristic_extract(markdown, schema, page_texts)

    sources = data.pop("_sources", {}) if isinstance(data, dict) else {}
    fields: list[dict[str, Any]] = []
    if not isinstance(data, dict):
        return fields

    for name, value in data.items():
        if value is None or value == "" or value == []:
            continue
        if isinstance(value, (dict, list)):
            value_str = json.dumps(value, ensure_ascii=False)
        else:
            value_str = str(value)

        page = sources.get(name) if isinstance(sources, dict) else None
        if isinstance(page, str) and page.isdigit():
            page = int(page)
        if not isinstance(page, int):
            page = _guess_page(value_str, page_texts)

        conf = 0.85
        source_text = page_texts.get(page, "") if page else "\n".join(page_texts.values())
        if not text_appears_near(value_str if not value_str.startswith("[") else str(value), source_text):
            if isinstance(value, (dict, list)):
                leaves = _string_leaves(value)
                ok = any(text_appears_near(leaf, source_text) for leaf in leaves if len(leaf) > 2)
                conf = 0.8 if ok else 0.35
            else:
                conf = 0.35

        fields.append(
            {
                "field_name": name,
                "field_value": value_str,
                "source_page": page,
                "confidence": conf,
                "extraction_method": "schema_llm",
            }
        )
    return fields


def _string_leaves(obj: Any) -> list[str]:
    out: list[str] = []
    if isinstance(obj, dict):
        for v in obj.values():
            out.extend(_string_leaves(v))
    elif isinstance(obj, list):
        for v in obj:
            out.extend(_string_leaves(v))
    else:
        out.append(str(obj))
    return out


def _guess_page(value: str, page_texts: dict[int, str]) -> Optional[int]:
    for page, text in page_texts.items():
        if text_appears_near(value, text):
            return page
    return next(iter(page_texts), None)


def _heuristic_extract(
    markdown: str,
    schema: dict[str, Any],
    page_texts: dict[int, str],
) -> list[dict[str, Any]]:
    """Offline/dev extraction heuristics for common patterns."""
    fields: list[dict[str, Any]] = []
    # Captures the currency symbol/code together with the number (not just
    # the digits) so a value like "₹1,200" or "€1.200,00" survives instead
    # of being silently reduced to a bare, currency-less number.
    money = r"([₹$€£]|Rs\.?|USD|EUR|GBP|INR)?\s*([\d,]+\.?\d*)"
    patterns = {
        "policy_number": r"(?:policy\s*(?:number|#|no\.?)\s*[:#]?\s*)([A-Z0-9\-]+)",
        "expiry_date": r"(?:expir(?:y|ation|es)(?:\s*date)?|valid\s*(?:until|thru|through))\s*[:#]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        "effective_date": r"(?:effective(?:\s*date)?)\s*[:#]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
        "premium_amount": rf"(?:premium)\s*[:#]?\s*{money}",
        "deductible": rf"(?:deductible)\s*[:#]?\s*{money}",
        "opening_balance": rf"(?:opening|beginning)\s*balance\s*[:#]?\s*{money}",
        "closing_balance": rf"(?:closing|ending)\s*balance\s*[:#]?\s*{money}",
        "account_number": r"(?:account\s*(?:number|#|no\.?)\s*[:#]?\s*)([X*\d\-]+)",
        "insurer_name": r"(?:insurer|insurance\s*company|carrier)\s*[:#]?\s*([A-Za-z0-9 &\.\-]+)",
        "bank_name": r"(?:bank)\s*[:#]?\s*([A-Za-z0-9 &\.\-]+)",
        "document_title": r"^#\s+(.+)$",
        "form_name": r"\b(Form\s+\d+[A-Z]?)\b",
        "tax_year": r"(?:Form\s+\d+[A-Z]?.{0,40}|Income\s*Tax\s*Return.{0,20}|tax year[:\s]*)(20\d{2})",
        "jurisdiction": r"(Massachusetts|California|New York|Federal|IRS|Department of Revenue)",
        "refund_amount": rf"(?:refund(?:\s*amount)?)\s*[:#]?\s*{money}",
        "amount_owed": rf"(?:amount\s*you\s*owe|tax\s*due|balance\s*due)\s*[:#]?\s*{money}",
    }
    _money_fields = {
        "premium_amount",
        "deductible",
        "opening_balance",
        "closing_balance",
        "refund_amount",
        "amount_owed",
    }
    for name in schema:
        pat = patterns.get(name)
        if not pat:
            continue
        m = re.search(pat, markdown, re.IGNORECASE | re.MULTILINE)
        if not m:
            continue
        if name in _money_fields:
            symbol, number = m.group(1), m.group(2)
            value = f"{symbol}{number}".strip() if symbol else number.strip()
        else:
            value = m.group(1).strip()
        page = _guess_page(value, page_texts)
        source_text = page_texts.get(page, markdown) if page else markdown
        conf = 0.82 if text_appears_near(value, source_text) else 0.3
        fields.append(
            {
                "field_name": name,
                "field_value": value,
                "source_page": page,
                "confidence": conf,
                "extraction_method": "schema_llm",
            }
        )
    return fields
