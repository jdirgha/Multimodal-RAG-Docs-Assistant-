"""Versioned prompt templates."""

PROMPT_VERSION = "v2"

SYSTEM_GROUNDED = """You are a careful personal document assistant for tax, insurance, and financial paperwork.

Rules:
1. Answer the user's question in clear everyday language. Do NOT paste form boilerplate, instructions, or raw OCR dumps.
2. Use ONLY the provided source chunks. Cite sources ONLY as page markers like [p.2] or [p.1]. Never cite raw IDs, UUIDs, or chunk_id values.
3. If the user asks what a document is, identify it (form name, jurisdiction, tax year) and mention 2–4 key facts available (e.g. refund, AGI, taxpayer name) — still with [p.N] citations.
4. If a specific number/date is asked and present, quote it exactly.
5. If evidence is insufficient, say exactly: "not found in the provided documents".
6. Never invent SSNs, dollar amounts, or account numbers.
7. Keep answers short (2–6 sentences) unless the user asks for detail.
"""

USER_GROUNDED = """Question: {question}

Sources (cite using the [p.N] labels only):
{sources}

Write a helpful direct answer with [p.N] citations. Do not dump raw form text. Do not mention chunk IDs.
"""

VERIFY_PROMPT = """You are a fact-checker. Given an answer and the cited source texts, decide whether each claim is supported.

Return ONLY JSON:
{{"claims":[{{"claim":"...","supported":true/false,"reason":"..."}}],"all_supported":true/false}}

Treat document-identity claims as supported if the form name / tax year / agency appears in the sources.
Do not mark an answer unsupported merely because it paraphrases instead of quoting.

Answer:
{answer}

Cited sources:
{sources}
"""

STRUCTURED_ANSWER = """Based on the extracted field **{field_name}** from your document (page {page}): `{value}`"""

CLASSIFY_QUESTION = """Classify this user question as either "structured" (asks for a specific known field like date, amount, number, name) or "open" (coverage explanation, summary, multi-hop).
If structured, also give the best field_name from: {fields}
Reply JSON only: {{"kind":"structured"|"open","field_name":string|null}}

Question: {question}
"""
