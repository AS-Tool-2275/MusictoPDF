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


def _group_staff_systems(page) -> list[list[object]]:
    """Conservatively cluster nearby staff candidates that share horizontal extent."""
    groups = sorted(page.staff_groups, key=lambda item: item.line_y_positions[0])
    if not groups:
        return []
    systems: list[list[object]] = [[groups[0]]]
    for candidate in groups[1:]:
        previous = systems[-1][-1]
        gap = candidate.line_y_positions[0] - previous.line_y_positions[-1]
        overlap = max(0, min(candidate.x_end, previous.x_end) - max(candidate.x_start, previous.x_start))
        min_width = max(1, min(candidate.x_end - candidate.x_start, previous.x_end - previous.x_start))
        overlap_ratio = overlap / min_width
        spacing = max(1.0, (candidate.spacing_px + previous.spacing_px) / 2)
        # A close vertical pair with shared horizontal coverage is likely a
        # multi-staff system. Wider gaps begin a new system. This is geometry
        # only; it never infers measures or musical content.
        if gap <= 8.0 * spacing and overlap_ratio >= 0.55:
            systems[-1].append(candidate)
        else:
            systems.append([candidate])
    return systems


def export_staff_systems_presentation_pdf(
    analysis: SourceAnalysis,
    *,
    width: int = SLIDE_WIDTH_PX,
    height: int = SLIDE_HEIGHT_PX,
    margin: int = DEFAULT_MARGIN_PX,
    dpi: int = DEFAULT_DPI,
) -> bytes:
    """Export one 16:9 slide per conservatively detected staff system.

    Each system crop retains the full horizontal span of its source page to
    avoid cutting notes, chords or lyrics. The first and last crops retain the
    page edges so titles and footer credits are not silently discarded.
    Pages without detected systems fall back to a full-page slide.
    """
    if not analysis.pages:
        raise PresentationExportError("Không có trang nguồn để xuất.")
    if width < 320 or height < 180 or abs(width / height - SLIDE_RATIO) > 1e-6:
        raise PresentationExportError("Kích thước trang xuất phải theo tỷ lệ 16:9.")
    if margin < 0 or margin * 2 >= min(width, height):
        raise PresentationExportError("Lề trang không hợp lệ.")
    if dpi < 36 or dpi > 600:
        raise PresentationExportError("DPI xuất phải nằm trong khoảng 36–600.")

    slides: list[Image.Image] = []
    for page in analysis.pages:
        systems = _group_staff_systems(page)
        if len(systems) <= 1:
            slides.append(
                _fit_page(page.png_bytes, width=width, height=height, margin=margin)
            )
            continue
        with Image.open(BytesIO(page.png_bytes)) as source:
            source_image = source.convert("RGB")
            page_width, page_height = source_image.size
            for system_index, system in enumerate(systems):
                top_line = min(item.line_y_positions[0] for item in system)
                bottom_line = max(item.line_y_positions[-1] for item in system)
                spacing = max(1.0, sum(item.spacing_px for item in system) / len(system))
                top = 0 if system_index == 0 else max(0, int(top_line - 4.0 * spacing))
                bottom = page_height if system_index == len(systems) - 1 else min(
                    page_height, int(bottom_line + 10.0 * spacing)
                )
                # Keep a minimal gap from the next system while including the
                # lyric lane under the current system.
                if system_index < len(systems) - 1:
                    next_top = min(
                        item.line_y_positions[0] for item in systems[system_index + 1]
                    )
                    bottom = min(bottom, max(int(bottom_line + 3.0 * spacing), int(next_top - 1.5 * spacing)))
                if bottom <= top or bottom_line >= page_height:
                    raise PresentationExportError(
                        f"Không thể xác định vùng cắt an toàn cho hệ thống khuông {system_index + 1}."
                    )
                crop = source_image.crop((0, top, page_width, bottom))
                crop_buffer = BytesIO()
                crop.save(crop_buffer, format="PNG", optimize=True)
                slides.append(
                    _fit_page(
                        crop_buffer.getvalue(),
                        width=width,
                        height=height,
                        margin=margin,
                    )
                )

    if not slides:
        raise PresentationExportError("Không tạo được slide từ bản nhạc nguồn.")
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
            subject="Staff-system presentation export; source page crops",
        )
    except (OSError, ValueError) as exc:
        raise PresentationExportError("Không thể tạo PDF trình chiếu theo hệ thống khuông.") from exc
    payload = output.getvalue()
    if not payload.startswith(b"%PDF-"):
        raise PresentationExportError("PDF xuất theo hệ thống khuông không hợp lệ.")
    return payload


def count_pdf_pages(pdf_bytes: bytes) -> int:
    """Return the page count of a validated PDF payload."""
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
        raise PresentationExportError("Dữ liệu không phải PDF hợp lệ.")
    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
            return document.page_count
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise PresentationExportError("Không thể đọc số trang PDF.") from exc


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
