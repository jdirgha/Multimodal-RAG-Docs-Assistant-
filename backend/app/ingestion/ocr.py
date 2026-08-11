"""OCR wrapper for scanned PDFs and photographed documents.

Prefers PaddleOCR when available; falls back to pytesseract / raw image stub.
"""

from __future__ import annotations

import logging
from pathlib import Path

from app.ingestion.parser import PageContent, ParseResult

logger = logging.getLogger(__name__)


def _ocr_with_paddle(image_path: Path) -> str:
    try:
        from paddleocr import PaddleOCR

        ocr = PaddleOCR(use_angle_cls=True, lang="en", show_log=False)
        result = ocr.ocr(str(image_path), cls=True)
        lines: list[str] = []
        if result:
            for block in result:
                if not block:
                    continue
                for line in block:
                    if line and len(line) >= 2:
                        lines.append(str(line[1][0]))
        return "\n".join(lines)
    except Exception as e:
        logger.warning("PaddleOCR unavailable/failed: %s", e)
        return ""


def _ocr_with_tesseract(image_path: Path) -> str:
    try:
        import pytesseract
        from PIL import Image

        return pytesseract.image_to_string(Image.open(image_path))
    except Exception as e:
        logger.warning("Tesseract OCR unavailable/failed: %s", e)
        return ""


def ocr_image(image_path: Path) -> str:
    text = _ocr_with_paddle(image_path)
    if text.strip():
        return text
    return _ocr_with_tesseract(image_path)


def ocr_pdf_pages(pdf_path: Path) -> list[PageContent]:
    """Rasterize PDF pages and OCR each. Requires pypdfium2 or pdf2image if available."""
    pages: list[PageContent] = []
    try:
        import pypdfium2 as pdfium
        from PIL import Image
        import tempfile

        pdf = pdfium.PdfDocument(str(pdf_path))
        for i in range(len(pdf)):
            page = pdf[i]
            bitmap = page.render(scale=2)
            pil = bitmap.to_pil()
            with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
                pil.save(tmp.name)
                text = ocr_image(Path(tmp.name))
            pages.append(
                PageContent(
                    page_no=i + 1,
                    text=text,
                    markdown=f"## Page {i + 1}\n\n{text}",
                    has_text_layer=bool(text.strip()),
                )
            )
        return pages
    except Exception as e:
        logger.warning("PDF OCR rasterization failed: %s", e)
        return pages


def maybe_ocr(path: Path, parse: ParseResult) -> ParseResult:
    """If parse looks scanned / image-based, run OCR and merge."""
    settings_ok = True
    try:
        from app.config import get_settings

        settings_ok = get_settings().enable_ocr
    except Exception:
        pass
    if not settings_ok:
        return parse

    suffix = path.suffix.lower()
    needs_ocr = parse.confidence < 0.45 or any(not p.has_text_layer for p in parse.pages)

    if not needs_ocr and suffix == ".pdf":
        return parse

    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"}:
        text = ocr_image(path)
        if text.strip():
            page = PageContent(
                page_no=1,
                text=text,
                markdown=f"## Page 1\n\n{text}",
                has_text_layer=True,
            )
            return ParseResult(
                markdown=page.markdown,
                pages=[page],
                confidence=0.7,
                method=f"{parse.method}+ocr",
            )
        return parse

    if suffix == ".pdf" and needs_ocr:
        ocr_pages = ocr_pdf_pages(path)
        if not ocr_pages:
            return parse
        merged: list[PageContent] = []
        by_no = {p.page_no: p for p in parse.pages}
        for op in ocr_pages:
            existing = by_no.get(op.page_no)
            if existing and len(existing.text.strip()) >= len(op.text.strip()):
                merged.append(existing)
            else:
                merged.append(op)
        markdown = "\n\n".join(p.markdown for p in merged)
        return ParseResult(
            markdown=markdown,
            pages=merged,
            confidence=0.65,
            method=f"{parse.method}+ocr",
        )

    return parse
