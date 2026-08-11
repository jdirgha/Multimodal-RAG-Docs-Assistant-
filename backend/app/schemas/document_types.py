"""Extraction schemas per document type."""

from typing import Any

DOC_TYPES = ("health_insurance", "bank_statement", "id_card", "tax_return", "generic")

HEALTH_INSURANCE_SCHEMA: dict[str, Any] = {
    "policy_number": "string",
    "insurer_name": "string",
    "policyholder_name": "string",
    "effective_date": "date (YYYY-MM-DD)",
    "expiry_date": "date (YYYY-MM-DD)",
    "premium_amount": "amount WITH its currency symbol/code exactly as printed in the document (e.g. $1,200.00, ₹1,200, €1.200,00, £1,200) — never strip the symbol or assume USD",
    "premium_frequency": "string (monthly/annual/etc)",
    "coverage_limits": "array of {category, limit_amount} — limit_amount keeps its currency symbol/code too",
    "deductible": "amount WITH its currency symbol/code exactly as printed in the document",
    "covered_services": "array of strings",
    "exclusions": "array of strings",
}

BANK_STATEMENT_SCHEMA: dict[str, Any] = {
    "account_number": "string (masked if partial in doc)",
    "account_holder_name": "string",
    "bank_name": "string",
    "statement_period_start": "date",
    "statement_period_end": "date",
    "opening_balance": "amount WITH its currency symbol/code exactly as printed in the document (e.g. $1,200.00, ₹1,200, €1.200,00, £1,200) — never strip the symbol or assume USD",
    "closing_balance": "amount WITH its currency symbol/code exactly as printed in the document",
    "transactions": "array of {date, description, amount, type} — amount keeps its currency symbol/code too",
}

ID_CARD_SCHEMA: dict[str, Any] = {
    "id_type": "string",
    "full_name": "string",
    "id_number": "string",
    "date_of_birth": "date",
    "expiry_date": "date",
    "issuing_authority": "string",
}

TAX_RETURN_SCHEMA: dict[str, Any] = {
    "form_name": "string (e.g. Form 1, Form 1040)",
    "jurisdiction": "string (e.g. Massachusetts, Federal)",
    "tax_year": "string or number (e.g. 2025)",
    "taxpayer_name": "string",
    "filing_status": "string",
    "refund_amount": "amount WITH its currency symbol/code exactly as printed in the document, if refund due (e.g. $1,200.00, ₹1,200, €1.200,00, £1,200) — never strip the symbol or assume USD",
    "amount_owed": "amount WITH its currency symbol/code exactly as printed in the document, if tax due",
    "total_income": "amount WITH its currency symbol/code exactly as printed in the document",
    "taxable_income": "amount WITH its currency symbol/code exactly as printed in the document",
    "summary": "string (2-3 sentence plain-English description of this return)",
}

GENERIC_DOC_SCHEMA: dict[str, Any] = {
    "document_title": "string",
    "document_date": "date",
    "key_entities": "array of strings",
    "summary": "string (2-3 sentences)",
}

SCHEMA_BY_TYPE: dict[str, dict[str, Any]] = {
    "health_insurance": HEALTH_INSURANCE_SCHEMA,
    "bank_statement": BANK_STATEMENT_SCHEMA,
    "id_card": ID_CARD_SCHEMA,
    "tax_return": TAX_RETURN_SCHEMA,
    "generic": GENERIC_DOC_SCHEMA,
}

# Field names that map to structured lookup questions
FIELD_ALIASES: dict[str, list[str]] = {
    "expiry_date": ["expiry", "expiration", "expires", "expire", "valid until", "valid thru"],
    "effective_date": ["effective", "start date", "coverage start", "begins"],
    "premium_amount": ["premium", "monthly cost", "how much do i pay", "payment amount"],
    "policy_number": ["policy number", "policy #", "policy id"],
    "deductible": ["deductible"],
    "account_number": ["account number", "account #"],
    "opening_balance": ["opening balance", "beginning balance"],
    "closing_balance": ["closing balance", "ending balance", "current balance", "balance"],
    "insurer_name": ["insurer", "insurance company", "carrier"],
    "policyholder_name": ["policyholder", "insured name", "member name"],
    "bank_name": ["bank name", "which bank"],
    "account_holder_name": ["account holder", "account name"],
    "form_name": ["form name", "which form", "what form"],
    "tax_year": ["tax year", "filing year", "what year"],
    "refund_amount": ["refund", "how much refund", "refund amount"],
    "amount_owed": ["amount owed", "tax due", "how much do i owe"],
    "taxpayer_name": ["taxpayer", "whose return", "filer name"],
    "jurisdiction": ["state", "jurisdiction", "which state"],
    "summary": ["summarize", "summary of", "give me a summary"],
}
