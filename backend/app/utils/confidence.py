"""Confidence scoring and abstention threshold logic."""

from app.config import get_settings


def overall_confidence(
    retrieval_score: float | None,
    verification_passed: bool | None,
    field_confidence: float | None = None,
) -> float:
    """Combine signals into a single [0, 1] confidence score."""
    if field_confidence is not None:
        base = field_confidence
    elif retrieval_score is not None:
        base = max(0.0, min(1.0, retrieval_score))
    else:
        base = 0.4

    if verification_passed is True:
        return min(1.0, base + 0.1)
    if verification_passed is False:
        return max(0.0, base * 0.4)
    return base


def should_abstain(confidence: float) -> bool:
    settings = get_settings()
    return confidence < settings.confidence_abstain_threshold


def hedge_prefix() -> str:
    return "I'm not fully certain, but here's what I found: "


def apply_hedge(answer: str) -> str:
    """Prepend the hedge disclaimer. Structured answers (numbered lists,
    multi-line) get the disclaimer on its own line instead of running the
    first list item onto the same line as the sentence."""
    prefix = hedge_prefix()
    if "\n" in answer:
        return prefix.rstrip() + "\n\n" + answer
    return prefix + answer


def not_found_message() -> str:
    return "I couldn't find that information in the provided documents."


_NOT_FOUND_MARKERS = (
    "couldn't find",
    "could not find",
    "not found in the provided documents",
    "no information",
    "isn't mentioned",
    "is not mentioned",
    "does not appear in",
    "doesn't appear in",
)


def is_not_found_answer(answer: str) -> bool:
    """Hedging a refusal ("I'm not fully certain, but here's what I found:
    I couldn't find it") reads as self-contradictory. Saying nothing was
    found is already the maximally uncertain answer — it needs no hedge."""
    lowered = answer.lower()
    return any(marker in lowered for marker in _NOT_FOUND_MARKERS)


def confidence_tier(confidence: float) -> str:
    if confidence >= 0.8:
        return "high"
    if confidence >= get_settings().confidence_abstain_threshold:
        return "medium"
    return "low"


def text_appears_near(value: str, source_text: str, fuzzy: bool = True) -> bool:
    """Check that an extracted value (or close match) appears in source text."""
    if not value or not source_text:
        return False
    v = str(value).strip().lower()
    s = source_text.lower()
    if v in s:
        return True
    if not fuzzy:
        return False
    # Normalize common formatting differences for numbers/dates
    compact_v = "".join(c for c in v if c.isalnum() or c in ".-/")
    compact_s = "".join(c for c in s if c.isalnum() or c in ".-/ /")
    if compact_v and compact_v in compact_s.replace(" ", ""):
        return True
    # Token overlap for multi-word values
    tokens = [t for t in v.replace(",", " ").split() if len(t) > 2]
    if tokens and sum(1 for t in tokens if t in s) / len(tokens) >= 0.7:
        return True
    return False
