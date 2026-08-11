"""Unified LLM client: Gemini (default when keyed) or Anthropic."""

from __future__ import annotations

import logging
import time
from collections.abc import Iterator
from typing import Literal, Optional

from app.config import get_settings

logger = logging.getLogger(__name__)

ModelTier = Literal["main", "fast"]

# Prefer stable "latest" aliases; fall back if quota/model errors.
# The free tier meters requests *per model*
# (GenerateRequestsPerDayPerProjectPerModel), so each distinct working entry
# here adds real daily headroom once an earlier one is exhausted. Models that
# 404 ("no longer available to new users") are worse than useless — they burn
# a retry round-trip on every call. Verify with genai.list_models() plus an
# actual generate call before adding one.
_GEMINI_FALLBACKS = [
    "gemini-flash-latest",
    "gemini-flash-lite-latest",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.1-flash-lite",
]


def active_provider() -> Optional[str]:
    """Return 'gemini' | 'anthropic' | None based on settings + keys."""
    s = get_settings()
    preferred = (s.llm_provider or "auto").lower().strip()
    if preferred == "gemini" and s.gemini_api_key:
        return "gemini"
    if preferred == "anthropic" and s.anthropic_api_key:
        return "anthropic"
    if preferred == "auto":
        if s.gemini_api_key:
            return "gemini"
        if s.anthropic_api_key:
            return "anthropic"
    if s.gemini_api_key:
        return "gemini"
    if s.anthropic_api_key:
        return "anthropic"
    return None


def llm_configured() -> bool:
    return active_provider() is not None


def _gemini_model_candidates(tier: ModelTier) -> list[str]:
    s = get_settings()
    primary = s.gemini_fast_model if tier == "fast" else s.gemini_model
    out: list[str] = []
    for name in [primary, * _GEMINI_FALLBACKS]:
        if name and name not in out:
            out.append(name)
    return out


def _model_name(tier: ModelTier) -> str:
    s = get_settings()
    provider = active_provider()
    if provider == "gemini":
        return _gemini_model_candidates(tier)[0]
    return s.claude_fast_model if tier == "fast" else s.claude_model


def complete(
    prompt: str,
    *,
    system: Optional[str] = None,
    tier: ModelTier = "main",
    max_tokens: int = 1024,
) -> str:
    provider = active_provider()
    if provider is None:
        raise RuntimeError("No LLM API key configured")
    if provider == "gemini":
        return _gemini_complete(prompt, system=system, tier=tier, max_tokens=max_tokens)
    return _anthropic_complete(prompt, system=system, tier=tier, max_tokens=max_tokens)


def stream_complete(
    prompt: str,
    *,
    system: Optional[str] = None,
    tier: ModelTier = "main",
    max_tokens: int = 1024,
) -> Iterator[str]:
    provider = active_provider()
    if provider is None:
        raise RuntimeError("No LLM API key configured")
    if provider == "gemini":
        # Streaming is flaky under quota; collect via complete then yield once
        # so callers always get a real answer when the API works.
        text = _gemini_complete(prompt, system=system, tier=tier, max_tokens=max_tokens)
        if text:
            # Yield in small chunks for nicer SSE UX
            step = 48
            for i in range(0, len(text), step):
                yield text[i : i + step]
            return
        raise RuntimeError("Gemini returned empty response")
    yield from _anthropic_stream(prompt, system=system, tier=tier, max_tokens=max_tokens)


def _is_retryable(err: Exception) -> bool:
    msg = str(err).lower()
    name = type(err).__name__.lower()
    return any(
        x in msg or x in name
        for x in (
            "429",
            "resourceexhausted",
            "quota",
            "notfound",
            "404",
            "unavailable",
            "503",
            "timeout",
            "temporarily",
        )
    )


def _gemini_complete(
    prompt: str,
    *,
    system: Optional[str],
    tier: ModelTier,
    max_tokens: int,
) -> str:
    import google.generativeai as genai

    s = get_settings()
    genai.configure(api_key=s.gemini_api_key)
    last_err: Exception | None = None

    for model_name in _gemini_model_candidates(tier):
        try:
            model = genai.GenerativeModel(
                model_name=model_name,
                system_instruction=system or None,
            )
            resp = model.generate_content(
                prompt,
                generation_config=genai.types.GenerationConfig(
                    max_output_tokens=max_tokens,
                    temperature=0.2,
                ),
            )
            text = _extract_gemini_text(resp)
            if text.strip():
                logger.info("Gemini ok model=%s chars=%d", model_name, len(text))
                return text.strip()
            last_err = RuntimeError(f"Empty response from {model_name}")
            logger.warning("Gemini empty model=%s", model_name)
        except Exception as e:
            last_err = e
            logger.warning("Gemini fail model=%s err=%s", model_name, e)
            if not _is_retryable(e):
                break
            time.sleep(0.4)
            continue

    raise RuntimeError(f"Gemini failed all models: {last_err}")


def _extract_gemini_text(resp) -> str:
    try:
        t = getattr(resp, "text", None)
        if t:
            return t
    except Exception:
        pass
    parts: list[str] = []
    try:
        for c in resp.candidates or []:
            content = getattr(c, "content", None)
            for p in getattr(content, "parts", []) or []:
                if hasattr(p, "text") and p.text:
                    parts.append(p.text)
    except Exception:
        pass
    return "".join(parts)


def _anthropic_complete(
    prompt: str,
    *,
    system: Optional[str],
    tier: ModelTier,
    max_tokens: int,
) -> str:
    from anthropic import Anthropic

    s = get_settings()
    client = Anthropic(api_key=s.anthropic_api_key)
    kwargs = {
        "model": _model_name(tier),
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system:
        kwargs["system"] = system
    msg = client.messages.create(**kwargs)
    return msg.content[0].text


def _anthropic_stream(
    prompt: str,
    *,
    system: Optional[str],
    tier: ModelTier,
    max_tokens: int,
) -> Iterator[str]:
    from anthropic import Anthropic

    s = get_settings()
    client = Anthropic(api_key=s.anthropic_api_key)
    kwargs = {
        "model": _model_name(tier),
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system:
        kwargs["system"] = system
    with client.messages.stream(**kwargs) as stream:
        for text in stream.text_stream:
            yield text
