"""Source-preserving 16:9 PDF presentation export.

This is deliberately not a music re-engraver: every source page is fitted intact
onto a widescreen slide so no pitch, duration, lyric, or notation is inferred.
"""
from __future__ import annotations

import base64
from html import escape
from io import BytesIO

from PIL import Image
import pymupdf

from scoreflow.source.models import SourceAnalysis


SLIDE_WIDTH_PX = 1920
SLIDE_HEIGHT_PX = 1080
SLIDE_RATIO = 16 / 9
DEFAULT_MARGIN_PX = 48
DEFAULT_DPI = 144


class PresentationExportError(ValueError):
    """The analyzed source cannot be exported as a presentation PDF."""


def render_image_preview_html(
    image_bytes: bytes,
    caption: str,
    *,
    max_dimension: int = 1600,
) -> str:
    """Build a self-contained, sanitized-HTML-friendly image preview.

    Streamlit's media endpoint can fail to load on some proxied/mobile sessions.
    This helper embeds a bounded JPEG preview as a data URI, avoiding a separate
    media request. The original source bytes are never modified or used for export.
    """
    if not isinstance(image_bytes, bytes) or not image_bytes:
        raise PresentationExportError("Không có dữ liệu ảnh để xem trước.")
    if not isinstance(caption, str):
        raise PresentationExportError("Chú thích ảnh xem trước không hợp lệ.")
    if not 320 <= max_dimension <= 4096:
        raise PresentationExportError("Kích thước ảnh xem trước không hợp lệ.")

    try:
        with Image.open(BytesIO(image_bytes)) as source:
            source.load()
            preview = source.convert("RGB")
        preview.thumbnail(
            (max_dimension, max_dimension),
            Image.Resampling.LANCZOS,
        )
        buffer = BytesIO()
        preview.save(
            buffer,
            format="JPEG",
            quality=88,
            optimize=True,
            progressive=True,
        )
    except (OSError, ValueError) as exc:
        raise PresentationExportError("Không thể giải mã ảnh xem trước.") from exc

    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    safe_caption = escape(caption, quote=True)
    return (
        '<figure style="margin:0;width:100%;display:flex;flex-direction:column;'
        'align-items:center;gap:.5rem;">'
        f'<img src="data:image/jpeg;base64,{encoded}" alt="{safe_caption}" '
        'style="display:block;max-width:100%;max-height:72vh;width:auto;'
        'height:auto;object-fit:contain;margin:0 auto;">'
        f'<figcaption style="text-align:center;color:#808495;font-size:.9rem;">'
        f'{safe_caption}</figcaption></figure>'
    )


def _fit_page(
    source_png: bytes,
    *,
    width: int,
    height: int,
    margin: int,
) -> Image.Image:
    if margin < 0 or margin * 2 >= min(width, height):
        raise PresentationExportError("Lề trang không hợp lệ.")
    try:
        with Image.open(BytesIO(source_png)) as source:
            page = source.convert("RGB")
            page.thumbnail(
                (width - margin * 2, height - margin * 2),
                Image.Resampling.LANCZOS,
            )
            slide = Image.new("RGB", (width, height), "white")
            x = (width - page.width) // 2
            y = (height - page.height) // 2
            slide.paste(page, (x, y))
            return slide
    except (OSError, ValueError) as exc:
        raise PresentationExportError("Không thể giải mã ảnh trang nguồn để xuất PDF.") from exc


def export_source_preserving_pdf(
    analysis: SourceAnalysis,
    *,
    width: int = SLIDE_WIDTH_PX,
    height: int = SLIDE_HEIGHT_PX,
    margin: int = DEFAULT_MARGIN_PX,
    dpi: int = DEFAULT_DPI,
) -> bytes:
    """Return one 16:9 landscape PDF page per analyzed source page.

    Source page imagery is centered and scaled proportionally; it is never cropped
    or reinterpreted. This output is suitable for projection, but is not editable
    note-level engraving and does not rearrange lyrics or measures.
    """
    if not analysis.pages:
        raise PresentationExportError("Không có trang nguồn để xuất.")
    if width < 320 or height < 180 or abs(width / height - SLIDE_RATIO) > 1e-6:
        raise PresentationExportError("Kích thước trang xuất phải theo tỷ lệ 16:9.")
    if dpi < 36 or dpi > 600:
        raise PresentationExportError("DPI xuất phải nằm trong khoảng 36–600.")

    slides = [
        _fit_page(page.png_bytes, width=width, height=height, margin=margin)
        for page in analysis.pages
    ]
    output = BytesIO()
    try:
        slides[0].save(
            output,
            format="PDF",
            save_all=True,
            append_images=slides[1:],
            resolution=dpi,
            title=f"ScoreFlow 16:9 — {analysis.source_name}",
            author="ScoreFlow",
            subject="Source-preserving widescreen presentation export",
        )
    except (OSError, ValueError) as exc:
        raise PresentationExportError("Không thể tạo file PDF trình chiếu.") from exc
    payload = output.getvalue()
    if not payload.startswith(b"%PDF-"):
        raise PresentationExportError("PDF xuất ra không hợp lệ.")
    return payload


def render_pdf_preview(pdf_bytes: bytes, *, scale: float = 0.5) -> bytes:
    """Render the first exported slide as PNG for an in-app visual preview."""
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
        raise PresentationExportError("Dữ liệu xem trước không phải PDF hợp lệ.")
    if not 0.1 <= scale <= 2.0:
        raise PresentationExportError("Tỷ lệ xem trước phải nằm trong khoảng 0.1–2.0.")
    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
            if document.page_count < 1:
                raise PresentationExportError("PDF không có trang để xem trước.")
            page = document.load_page(0)
            ratio = page.rect.width / page.rect.height
            if abs(ratio - SLIDE_RATIO) > 0.002:
                raise PresentationExportError("Trang PDF xem trước không đúng tỷ lệ 16:9.")
            pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
            return pixmap.tobytes("png")
    except PresentationExportError:
        raise
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise PresentationExportError("Không thể tạo ảnh xem trước từ PDF.") from exc
