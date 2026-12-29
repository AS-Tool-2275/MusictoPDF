"""Source-preserving 16:9 PDF presentation export.

This is deliberately not a music re-engraver: every source page is fitted intact
onto a widescreen slide so no pitch, duration, lyric, or notation is inferred.
"""
from __future__ import annotations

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
