"""Vector-preserving PDF presentation export and structural acceptance gate."""
from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass
from io import BytesIO
import re
from typing import Any

import pymupdf

VECTOR_SLIDE_WIDTH_PT = 1152.0
VECTOR_SLIDE_HEIGHT_PT = 648.0
VECTOR_SLIDE_RATIO = 16.0 / 9.0
DEFAULT_VECTOR_MARGIN_PT = 24.0
DEFAULT_MUSIC_FONT_PATTERN = r"Anastasia|Maestro|Petrucci|Opus|Bravura|Leland|MScore|Sonata|Jazz"
MAX_PDF_BYTES = 100 * 1024 * 1024
MAX_PDF_PAGES = 100


class VectorPreservationError(ValueError):
    """Raised when a PDF cannot be safely exported or audited."""


@dataclass(frozen=True, slots=True)
class VectorPageAudit:
    page_number: int
    music_glyphs_source: int
    music_glyphs_output: int
    music_glyph_sequence_equal: bool
    all_text_sequence_equal: bool
    vector_path_count_source: int
    vector_path_count_output: int
    vector_path_signature_equal: bool
    image_xobject_count_source: int
    image_xobject_count_output: int
    image_xobject_count_equal: bool
    output_is_16_9: bool
    status: str
    reasons: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class VectorPreservationReport:
    status: str
    source_page_count: int
    output_page_count: int
    recognized_music_glyph_count: int
    pages: tuple[VectorPageAudit, ...]
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "source_page_count": self.source_page_count,
            "output_page_count": self.output_page_count,
            "recognized_music_glyph_count": self.recognized_music_glyph_count,
            "pages": [asdict(page) for page in self.pages],
            "notes": list(self.notes),
        }


def _open_pdf(payload: bytes, label: str) -> pymupdf.Document:
    if not isinstance(payload, bytes) or not payload:
        raise VectorPreservationError(f"{label}: không có dữ liệu PDF.")
    if len(payload) > MAX_PDF_BYTES:
        raise VectorPreservationError(f"{label}: PDF vượt giới hạn 100 MB.")
    if not payload.startswith(b"%PDF-"):
        raise VectorPreservationError(f"{label}: chữ ký PDF không hợp lệ.")
    try:
        document = pymupdf.open(stream=payload, filetype="pdf")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise VectorPreservationError(f"{label}: không thể đọc PDF.") from exc
    if document.needs_pass:
        document.close()
        raise VectorPreservationError(f"{label}: PDF đang được bảo vệ bằng mật khẩu.")
    if not 1 <= document.page_count <= MAX_PDF_PAGES:
        document.close()
        raise VectorPreservationError("PDF phải có từ 1 đến 100 trang.")
    return document


def _compile_font_pattern(value: str | re.Pattern[str]) -> re.Pattern[str]:
    if isinstance(value, re.Pattern):
        return value
    try:
        return re.compile(value, re.IGNORECASE)
    except (TypeError, re.error) as exc:
        raise VectorPreservationError("Biểu thức nhận diện font nhạc không hợp lệ.") from exc


def _text_signature(page: pymupdf.Page, *, music_only: bool,
                    pattern: re.Pattern[str]) -> tuple[tuple[str, int, int], ...]:
    result = []
    for span in page.get_texttrace():
        font = str(span.get("font", ""))
        if music_only and not pattern.search(font):
            continue
        for char in span.get("chars", ()):
            if len(char) >= 2:
                result.append((font.casefold(), int(char[1]), int(char[0])))
    return tuple(result)


def _drawing_signature(page: pymupdf.Page) -> tuple[tuple[str, tuple[str, ...]], ...]:
    return tuple(
        (
            str(drawing.get("type", "")),
            tuple(str(item[0]) for item in drawing.get("items", ()) if item),
        )
        for drawing in page.get_drawings()
    )


def inspect_vector_music_content(
    source_pdf: bytes,
    *,
    music_font_pattern: str | re.Pattern[str] = DEFAULT_MUSIC_FONT_PATTERN,
) -> dict[str, Any]:
    """Detect notation-font glyphs and basic vector inventory without modifying input."""
    document = _open_pdf(source_pdf, "PDF nguồn")
    pattern = _compile_font_pattern(music_font_pattern)
    fonts: Counter[str] = Counter()
    pages = []
    try:
        total = 0
        for index, page in enumerate(document):
            count = 0
            for span in page.get_texttrace():
                font = str(span.get("font", ""))
                if pattern.search(font):
                    glyphs = len(span.get("chars", ()))
                    count += glyphs
                    fonts[font] += glyphs
            total += count
            pages.append({
                "page_number": index + 1,
                "music_glyph_count": count,
                "vector_path_count": len(page.get_drawings()),
                "image_xobject_count": len(page.get_images(full=True)),
            })
        return {
            "page_count": document.page_count,
            "recognized_music_glyph_count": total,
            "recognized_music_fonts": dict(sorted(fonts.items())),
            "has_recognized_music_font": total > 0,
            "pages": pages,
        }
    except (RuntimeError, ValueError) as exc:
        raise VectorPreservationError("Không thể phân tích cấu trúc vector PDF.") from exc
    finally:
        document.close()


def export_vector_preserving_pdf(
    source_pdf: bytes,
    *,
    source_name: str = "score.pdf",
    width: float = VECTOR_SLIDE_WIDTH_PT,
    height: float = VECTOR_SLIDE_HEIGHT_PT,
    margin: float = DEFAULT_VECTOR_MARGIN_PT,
) -> bytes:
    """Fit each complete source page on a 16:9 slide as vector content.

    This is a safe preservation mode, not a notation re-engraver: it does not
    crop systems, run OCR/OMR, infer lyric anchors, or rearrange measures.
    """
    if width <= 0 or height <= 0 or abs(width / height - VECTOR_SLIDE_RATIO) > 1e-6:
        raise VectorPreservationError("Canvas xuất phải có tỷ lệ 16:9.")
    if margin < 0 or margin * 2 >= min(width, height):
        raise VectorPreservationError("Lề xuất không hợp lệ.")

    source = _open_pdf(source_pdf, "PDF nguồn")
    output = pymupdf.open()
    try:
        for index, source_page in enumerate(source):
            if source_page.first_annot is not None or source_page.first_widget is not None:
                raise VectorPreservationError(
                    f"Trang {index + 1} có annotation/widget; cần xử lý riêng."
                )
            if source_page.get_links():
                raise VectorPreservationError(
                    f"Trang {index + 1} có liên kết tương tác; không thể bỏ qua."
                )
            slide = output.new_page(width=width, height=height)
            source_rect = source_page.rect
            scale = min(
                (width - 2 * margin) / source_rect.width,
                (height - 2 * margin) / source_rect.height,
            )
            placed_width = source_rect.width * scale
            placed_height = source_rect.height * scale
            destination = pymupdf.Rect(
                (width - placed_width) / 2,
                (height - placed_height) / 2,
                (width + placed_width) / 2,
                (height + placed_height) / 2,
            )
            slide.show_pdf_page(
                destination, source, index, keep_proportion=True, overlay=True
            )

        metadata = dict(source.metadata or {})
        metadata.update({
            "title": f"ScoreFlow 2027 — {source_name.rsplit('.', 1)[0]}",
            "author": metadata.get("author") or "ScoreFlow",
            "subject": "16:9 vector-preserving presentation PDF",
            "keywords": "ScoreFlow 2027, vector preservation, 16:9",
        })
        output.set_metadata(metadata)
        buffer = BytesIO()
        output.save(buffer, garbage=4, deflate=True, clean=True)
        result = buffer.getvalue()
        if not result.startswith(b"%PDF-"):
            raise VectorPreservationError("PDF vector xuất ra không hợp lệ.")
        return result
    except VectorPreservationError:
        raise
    except (RuntimeError, ValueError, pymupdf.FileDataError) as exc:
        raise VectorPreservationError("Không thể xuất PDF theo nhánh vector-preserving.") from exc
    finally:
        output.close()
        source.close()


def audit_vector_preservation(
    source_pdf: bytes,
    output_pdf: bytes,
    *,
    music_font_pattern: str | re.Pattern[str] = DEFAULT_MUSIC_FONT_PATTERN,
) -> VectorPreservationReport:
    """Compare source/output text glyph order, vector-path inventory and slide geometry.

    PASS requires exact text and notation glyph sequences, matching vector-path
    and image inventories, 16:9 output pages, and at least one recognized music
    font glyph. Unrecognized notation is REVIEW, never silently promoted to PASS.
    """
    source = _open_pdf(source_pdf, "PDF nguồn")
    output = _open_pdf(output_pdf, "PDF đầu ra")
    pattern = _compile_font_pattern(music_font_pattern)
    try:
        if source.page_count != output.page_count:
            return VectorPreservationReport(
                "FAIL", source.page_count, output.page_count, 0, (),
                ("Số trang nguồn và đầu ra không khớp.",),
            )

        page_reports = []
        total_music = 0
        hard_failure = False
        for index, (src_page, out_page) in enumerate(zip(source, output)):
            src_music = _text_signature(src_page, music_only=True, pattern=pattern)
            out_music = _text_signature(out_page, music_only=True, pattern=pattern)
            src_text = _text_signature(src_page, music_only=False, pattern=pattern)
            out_text = _text_signature(out_page, music_only=False, pattern=pattern)
            src_paths = _drawing_signature(src_page)
            out_paths = _drawing_signature(out_page)
            src_images = len(src_page.get_images(full=True))
            out_images = len(out_page.get_images(full=True))
            is_16_9 = abs(
                out_page.rect.width / out_page.rect.height - VECTOR_SLIDE_RATIO
            ) <= 0.002
            checks = {
                "music_glyph_sequence_equal": src_music == out_music,
                "all_text_sequence_equal": src_text == out_text,
                "vector_path_signature_equal": src_paths == out_paths,
                "image_xobject_count_equal": src_images == out_images,
                "output_is_16_9": is_16_9,
            }
            reasons = tuple(key for key, passed in checks.items() if not passed)
            page_status = "FAIL" if reasons else "PASS"
            hard_failure = hard_failure or bool(reasons)
            total_music += len(src_music)
            page_reports.append(VectorPageAudit(
                page_number=index + 1,
                music_glyphs_source=len(src_music),
                music_glyphs_output=len(out_music),
                music_glyph_sequence_equal=checks["music_glyph_sequence_equal"],
                all_text_sequence_equal=checks["all_text_sequence_equal"],
                vector_path_count_source=len(src_paths),
                vector_path_count_output=len(out_paths),
                vector_path_signature_equal=checks["vector_path_signature_equal"],
                image_xobject_count_source=src_images,
                image_xobject_count_output=out_images,
                image_xobject_count_equal=checks["image_xobject_count_equal"],
                output_is_16_9=is_16_9,
                status=page_status,
                reasons=reasons,
            ))

        if hard_failure:
            status = "FAIL"
            notes = ("Ít nhất một kiểm tra cấu trúc nguồn/đầu ra không khớp.",)
        elif total_music == 0:
            status = "REVIEW"
            notes = (
                "Không nhận diện được font notation đã biết; có thể ký hiệu là vector path, font lạ hoặc ảnh scan.",
            )
        else:
            status = "PASS"
            notes = (
                "Thứ tự glyph nhạc và text, vector-path inventory, image XObject count và tỷ lệ 16:9 đều khớp.",
            )
        return VectorPreservationReport(
            status, source.page_count, output.page_count, total_music,
            tuple(page_reports), notes,
        )
    except (RuntimeError, ValueError, pymupdf.FileDataError) as exc:
        raise VectorPreservationError("Không thể hoàn tất kiểm định vector PDF.") from exc
    finally:
        source.close()
        output.close()
