"""Section-aware chunking from parsed Markdown (~500 tokens, 15% overlap)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from app.config import get_settings


@dataclass
class TextChunk:
    content: str
    page_no: Optional[int]
    section_path: str


_PAGE_RE = re.compile(r"^##\s+Page\s+(\d+)\s*$", re.IGNORECASE | re.MULTILINE)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)


def _approx_tokens(text: str) -> int:
    # Rough heuristic: ~4 chars per token for English
    return max(1, len(text) // 4)


def _split_by_pages(markdown: str) -> list[tuple[Optional[int], str]]:
    matches = list(_PAGE_RE.finditer(markdown))
    if not matches:
        return [(None, markdown)]
    pages: list[tuple[Optional[int], str]] = []
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(markdown)
        pages.append((int(m.group(1)), markdown[start:end].strip()))
    # preamble before first page heading
    preamble = markdown[: matches[0].start()].strip()
    if preamble:
        pages.insert(0, (matches[0] and int(matches[0].group(1)), preamble))
    return pages


def _section_path_for(text: str, fallback: str = "Document") -> str:
    headings = _HEADING_RE.findall(text)
    if not headings:
        return fallback
    # Use deepest / last heading as section path
    parts = [h[1].strip() for h in headings[-3:]]
    return " > ".join(parts) if parts else fallback


def _window_chunks(
    text: str,
    page_no: Optional[int],
    section_path: str,
    size: int,
    overlap: int,
) -> list[TextChunk]:
    if not text.strip():
        return []
    # Prefer splitting on paragraph boundaries
    paras = re.split(r"\n\s*\n", text)
    chunks: list[TextChunk] = []
    buf: list[str] = []
    buf_tokens = 0

    def flush(force: bool = False) -> None:
        nonlocal buf, buf_tokens
        if not buf:
            return
        content = "\n\n".join(buf).strip()
        if content:
            chunks.append(
                TextChunk(
                    content=content,
                    page_no=page_no,
                    section_path=_section_path_for(content, section_path),
                )
            )
        if force or overlap <= 0:
            buf, buf_tokens = [], 0
            return
        # Keep overlap from the end
        overlap_text = content[-overlap * 4 :] if content else ""
        buf = [overlap_text] if overlap_text.strip() else []
        buf_tokens = _approx_tokens(overlap_text)

    for para in paras:
        pt = _approx_tokens(para)
        if buf_tokens + pt > size and buf:
            flush()
        buf.append(para)
        buf_tokens += pt
        if buf_tokens >= size:
            flush()
    flush(force=True)
    return chunks


def chunk_markdown(markdown: str) -> list[TextChunk]:
    settings = get_settings()
    size = settings.chunk_size_tokens
    overlap = int(size * settings.chunk_overlap_pct)
    results: list[TextChunk] = []

    for page_no, page_text in _split_by_pages(markdown):
        section = f"Page {page_no}" if page_no else "Document"
        # Further split by top-level headings within the page
        parts = re.split(r"(?=^#{1,3}\s)", page_text, flags=re.MULTILINE)
        for part in parts:
            if not part.strip():
                continue
            path = _section_path_for(part, section)
            results.extend(_window_chunks(part, page_no, path, size, overlap))

    # Deduplicate near-identical chunks from overlap
    deduped: list[TextChunk] = []
    seen: set[str] = set()
    for c in results:
        key = c.content[:200]
        if key in seen:
            continue
        seen.add(key)
        deduped.append(c)
    return deduped
