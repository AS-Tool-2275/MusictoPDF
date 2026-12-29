"""Typed, traceable results from source ingestion and page analysis."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum


class SourceFormat(str, Enum):
    PDF = "PDF"
    PNG = "PNG"
    JPEG = "JPEG"
    TIFF = "TIFF"


@dataclass(frozen=True, slots=True)
class StaffGroupCandidate:
    """A geometrically detected five-line staff candidate, not an OMR result."""

    staff_index: int
    line_y_positions: tuple[int, int, int, int, int]
    x_start: int
    x_end: int
    spacing_px: float
    confidence: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PageAnalysis:
    """One normalized page raster plus its source geometry and diagnostics."""

    page_index: int
    source_page_number: int
    pixel_width: int
    pixel_height: int
    dpi: int | None
    page_width_points: float | None
    page_height_points: float | None
    rotation_degrees: int
    image_sha256: str
    staff_groups: tuple[StaffGroupCandidate, ...]
    png_bytes: bytes = field(repr=False, compare=False)

    def to_dict(self) -> dict[str, object]:
        return {
            "page_index": self.page_index,
            "source_page_number": self.source_page_number,
            "pixel_width": self.pixel_width,
            "pixel_height": self.pixel_height,
            "dpi": self.dpi,
            "page_width_points": self.page_width_points,
            "page_height_points": self.page_height_points,
            "rotation_degrees": self.rotation_degrees,
            "image_sha256": self.image_sha256,
            "staff_group_count": len(self.staff_groups),
            "staff_groups": [item.to_dict() for item in self.staff_groups],
        }


@dataclass(frozen=True, slots=True)
class SourceAnalysis:
    source_name: str
    source_format: SourceFormat
    source_sha256: str
    source_size_bytes: int
    status: str
    staff_detection_status: str
    pages: tuple[PageAnalysis, ...]
    warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "source_name": self.source_name,
            "source_format": self.source_format.value,
            "source_sha256": self.source_sha256,
            "source_size_bytes": self.source_size_bytes,
            "status": self.status,
            "staff_detection_status": self.staff_detection_status,
            "page_count": len(self.pages),
            "staff_group_count": sum(len(page.staff_groups) for page in self.pages),
            "warnings": list(self.warnings),
            "pages": [page.to_dict() for page in self.pages],
            "source_immutable": True,
        }
