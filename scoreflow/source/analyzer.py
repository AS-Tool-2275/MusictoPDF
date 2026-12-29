"""Public orchestration API for immutable source ingestion and analysis."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO

from PIL import Image

from .models import PageAnalysis, SourceAnalysis, SourceFormat
from .rasterize import identify_source_format, rasterize_image, rasterize_pdf
from .staff_detection import detect_staff_groups


class SourceAnalysisError(ValueError):
    """A source file cannot safely be accepted or analyzed."""


@dataclass(frozen=True, slots=True)
class SourceAnalyzerConfig:
    dpi: int = 200
    max_upload_bytes: int = 50 * 1024 * 1024
    max_pages: int = 20
    max_pixels_per_page: int = 40_000_000
    staff_threshold: int = 185
    minimum_line_coverage: float = 0.18

    def __post_init__(self) -> None:
        if not 72 <= self.dpi <= 300:
            raise ValueError("dpi must be between 72 and 300")
        if self.max_upload_bytes < 1:
            raise ValueError("max_upload_bytes must be positive")
        if self.max_pages < 1:
            raise ValueError("max_pages must be positive")
        if self.max_pixels_per_page < 80 * 80:
            raise ValueError("max_pixels_per_page is too small for score analysis")


def _png_bytes(image: Image.Image) -> bytes:
    buffer = BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def analyze_source(
    payload: bytes,
    filename: str,
    *,
    config: SourceAnalyzerConfig | None = None,
) -> SourceAnalysis:
    """Validate, rasterize, and inventory pages without modifying source bytes."""
    settings = config or SourceAnalyzerConfig()
    if not isinstance(payload, bytes) or not payload:
        raise SourceAnalysisError("Tệp nguồn rỗng hoặc không phải dữ liệu bytes.")
    if len(payload) > settings.max_upload_bytes:
        raise SourceAnalysisError(
            f"Tệp nguồn vượt giới hạn {settings.max_upload_bytes // (1024 * 1024)} MB."
        )
    safe_name = (filename or "source").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not safe_name:
        safe_name = "source"

    try:
        source_format = identify_source_format(payload)
        if source_format is SourceFormat.PDF:
            raster_pages = rasterize_pdf(
                payload,
                dpi=settings.dpi,
                max_pages=settings.max_pages,
                max_pixels_per_page=settings.max_pixels_per_page,
            )
        else:
            raster_pages = rasterize_image(
                payload,
                max_pages=settings.max_pages,
                max_pixels_per_page=settings.max_pixels_per_page,
            )

        pages: list[PageAnalysis] = []
        for page_index, raster_page in enumerate(raster_pages):
            image = raster_page.image
            staff_groups = detect_staff_groups(
                image,
                threshold=settings.staff_threshold,
                minimum_line_coverage=settings.minimum_line_coverage,
            )
            page_png = _png_bytes(image)
            pages.append(
                PageAnalysis(
                    page_index=page_index,
                    source_page_number=raster_page.source_page_number,
                    pixel_width=image.width,
                    pixel_height=image.height,
                    dpi=settings.dpi if source_format is SourceFormat.PDF else None,
                    page_width_points=raster_page.page_width_points,
                    page_height_points=raster_page.page_height_points,
                    rotation_degrees=raster_page.rotation_degrees,
                    image_sha256=sha256(page_png).hexdigest(),
                    staff_groups=staff_groups,
                    png_bytes=page_png,
                )
            )
        if not pages:
            raise SourceAnalysisError("Không tìm thấy trang nguồn để phân tích.")

        any_staff = any(page.staff_groups for page in pages)
        return SourceAnalysis(
            source_name=safe_name,
            source_format=source_format,
            source_sha256=sha256(payload).hexdigest(),
            source_size_bytes=len(payload),
            status="PASS",
            staff_detection_status="PASS" if any_staff else "REVIEW",
            pages=tuple(pages),
            warnings=(),
        )
    except SourceAnalysisError:
        raise
    except (ValueError, OSError, RuntimeError) as exc:
        raise SourceAnalysisError(str(exc)) from exc
