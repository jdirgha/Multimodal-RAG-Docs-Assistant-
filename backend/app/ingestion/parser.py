"""Docling wrapper + LlamaParse fallback."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)


DOCLING_TIMEOUT_SEC = 90


@lru_cache(maxsize=1)
def _get_docling_converter():
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, TableFormerMode
    from docling.document_converter import DocumentConverter, PdfFormatOption

    opts = PdfPipelineOptions()
    # OCR for scanned pages is handled separately by app.ingestion.ocr
    # (pytesseract) — docling's own OCR backend (RapidOCR) has been observed
    # to hang/loop on real scanned forms, so it's disabled here.
    opts.do_ocr = False
    opts.table_structure_options.mode = TableFormerMode.FAST
    opts.document_timeout = DOCLING_TIMEOUT_SEC

    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)}
    )


@dataclass
class PageContent:
    page_no: int
    text: str
    markdown: str = ""
    bbox_items: list[dict[str, Any]] = field(default_factory=list)
    has_text_layer: bool = True


@dataclass
class ParseResult:
    markdown: str
    pages: list[PageContent]
    confidence: float
    method: str  # docling | llamaparse | pypdf | plaintext
    raw_meta: dict[str, Any] = field(default_factory=dict)


def _looks_scanned(pages: list[PageContent]) -> bool:
    if not pages:
        return True
    total_chars = sum(len(p.text.strip()) for p in pages)
    avg = total_chars / max(len(pages), 1)
    return avg < 40  # very little extractable text per page


# Docling runs layout/table ML models and costs tens of seconds per PDF.
# A born-digital PDF with a solid embedded text layer gets essentially the
# same text out of pypdf in well under a second, so only pay for Docling
# when the cheap path actually comes up short (scanned/image-only pages).
_GOOD_TEXT_LAYER_CHARS_PER_PAGE = 200


def _has_good_text_layer(pages: list[PageContent]) -> bool:
    if not pages:
        return False
    if any(not p.has_text_layer for p in pages):
        return False
    total_chars = sum(len(p.text.strip()) for p in pages)
    return total_chars / len(pages) >= _GOOD_TEXT_LAYER_CHARS_PER_PAGE


def _pypdf_fallback(path: Path) -> ParseResult:
    """Lightweight local fallback when Docling is unavailable."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        pages: list[PageContent] = []
        md_parts: list[str] = []
        for i, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            pages.append(
                PageContent(
                    page_no=i,
                    text=text,
                    markdown=f"## Page {i}\n\n{text}",
                    has_text_layer=bool(text.strip()),
                )
            )
            md_parts.append(f"## Page {i}\n\n{text}")
        confidence = 0.7 if any(p.has_text_layer for p in pages) else 0.2
        if _looks_scanned(pages):
            confidence = min(confidence, 0.35)
        return ParseResult(
            markdown="\n\n".join(md_parts),
            pages=pages,
            confidence=confidence,
            method="pypdf",
        )
    except Exception as e:
        logger.warning("pypdf fallback failed: %s", e)
        return ParseResult(markdown="", pages=[], confidence=0.0, method="pypdf")


def _plaintext_image_stub(path: Path) -> ParseResult:
    """Stub for image files before OCR runs — OCR module will enrich."""
    return ParseResult(
        markdown=f"## Image Document\n\n(Source: {path.name})",
        pages=[
            PageContent(
                page_no=1,
                text="",
                markdown=f"## Image Document\n\n(Source: {path.name})",
                has_text_layer=False,
            )
        ],
        confidence=0.2,
        method="image_stub",
    )


def parse_with_docling(path: Path) -> ParseResult:
    try:
        converter = _get_docling_converter()
        result = converter.convert(str(path))
        doc = result.document
        markdown = doc.export_to_markdown()

        pages: list[PageContent] = []
        # Docling exposes iterate_items; group by page when possible
        try:
            from collections import defaultdict

            by_page: dict[int, list[str]] = defaultdict(list)
            for item, _level in doc.iterate_items():
                page_no = 1
                if hasattr(item, "prov") and item.prov:
                    page_no = getattr(item.prov[0], "page_no", 1) or 1
                text = getattr(item, "text", None) or str(item)
                if text:
                    by_page[page_no].append(text)
            if by_page:
                for page_no in sorted(by_page):
                    text = "\n".join(by_page[page_no])
                    pages.append(
                        PageContent(
                            page_no=page_no,
                            text=text,
                            markdown=f"## Page {page_no}\n\n{text}",
                            has_text_layer=bool(text.strip()),
                        )
                    )
        except Exception:
            pages = [
                PageContent(
                    page_no=1,
                    text=markdown,
                    markdown=markdown,
                    has_text_layer=bool(markdown.strip()),
                )
            ]

        if not pages:
            pages = [
                PageContent(
                    page_no=1,
                    text=markdown,
                    markdown=markdown,
                    has_text_layer=bool(markdown.strip()),
                )
            ]

        confidence = 0.9 if not _looks_scanned(pages) else 0.35
        return ParseResult(
            markdown=markdown or "\n\n".join(p.markdown for p in pages),
            pages=pages,
            confidence=confidence,
            method="docling",
        )
    except Exception as e:
        logger.warning("Docling parse failed: %s", e)
        raise


async def parse_with_llamaparse(path: Path) -> ParseResult:
    settings = get_settings()
    if not settings.llamaparse_api_key:
        raise RuntimeError("LLAMAPARSE_API_KEY not set")
    try:
        from llama_parse import LlamaParse

        parser = LlamaParse(
            api_key=settings.llamaparse_api_key,
            result_type="markdown",
        )
        docs = parser.load_data(str(path))
        markdown = "\n\n".join(d.text for d in docs)
        pages = [
            PageContent(
                page_no=i,
                text=d.text,
                markdown=d.text,
                has_text_layer=bool(d.text.strip()),
            )
            for i, d in enumerate(docs, start=1)
        ]
        return ParseResult(
            markdown=markdown,
            pages=pages or [
                PageContent(page_no=1, text=markdown, markdown=markdown)
            ],
            confidence=0.75,
            method="llamaparse",
        )
    except Exception as e:
        logger.error("LlamaParse failed: %s", e)
        raise


def _plaintext_fallback(path: Path) -> ParseResult:
    """Read .md/.txt (and similar) directly when Docling is unavailable."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except Exception:
        text = ""
    if not text.strip():
        return ParseResult(markdown="", pages=[], confidence=0.0, method="plaintext")
    # Respect ## Page N markers when present
    pages: list[PageContent] = []
    import re

    matches = list(re.finditer(r"^##\s+Page\s+(\d+)\s*$", text, re.IGNORECASE | re.MULTILINE))
    if matches:
        for i, m in enumerate(matches):
            start = m.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            page_no = int(m.group(1))
            body = text[start:end].strip()
            pages.append(
                PageContent(
                    page_no=page_no,
                    text=body,
                    markdown=f"## Page {page_no}\n\n{body}",
                    has_text_layer=True,
                )
            )
    else:
        pages = [
            PageContent(page_no=1, text=text, markdown=text, has_text_layer=True)
        ]
    return ParseResult(
        markdown=text,
        pages=pages,
        confidence=0.85,
        method="plaintext",
    )


async def parse_document(path: Path) -> ParseResult:
    """Primary parse entrypoint: Docling → optional LlamaParse → pypdf/image stub."""
    settings = get_settings()
    suffix = path.suffix.lower()

    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}:
        return _plaintext_image_stub(path)

    # Fast path: born-digital PDFs don't need Docling's ML pipeline at all.
    if suffix == ".pdf" and settings.fast_pdf_parse:
        fast = await asyncio.to_thread(_pypdf_fallback, path)
        if _has_good_text_layer(fast.pages):
            logger.info(
                "Fast text-layer parse for %s (%d pages, skipped docling)",
                path.name,
                len(fast.pages),
            )
            return ParseResult(
                markdown=fast.markdown,
                pages=fast.pages,
                confidence=0.85,
                method="pypdf_fast",
            )

    result: ParseResult | None = None
    try:
        # docling does CPU/GPU-bound ML inference; keep it off the event loop.
        # Bounded on top of docling's own internal timeout as a second
        # safety net — if the worker thread itself wedges, we move on to the
        # pypdf fallback rather than hang the whole ingestion job forever.
        result = await asyncio.wait_for(
            asyncio.to_thread(parse_with_docling, path),
            timeout=DOCLING_TIMEOUT_SEC + 15,
        )
    except Exception:
        result = None

    if result is None:
        if suffix == ".pdf":
            result = await asyncio.to_thread(_pypdf_fallback, path)
        elif suffix in {".md", ".txt", ".markdown"}:
            result = _plaintext_fallback(path)
        else:
            # Last resort: try reading as text (e.g. mislabeled fixtures)
            result = _plaintext_fallback(path)
            if not result.markdown.strip():
                result = ParseResult(
                    markdown="", pages=[], confidence=0.0, method="none"
                )

    low_conf = result.confidence < settings.parse_confidence_low or _looks_scanned(
        result.pages
    )

    if low_conf and settings.enable_llamaparse_fallback and settings.llamaparse_api_key:
        try:
            lp = await parse_with_llamaparse(path)
            if lp.confidence > result.confidence:
                return lp
        except Exception as e:
            logger.warning("LlamaParse fallback skipped: %s", e)

    return result
