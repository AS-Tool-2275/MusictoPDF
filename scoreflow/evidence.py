"""Reusable source provenance and normalized geometric evidence."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class NormalizedBoundingBox:
    """A page-relative rectangle with coordinates in the closed interval [0, 1]."""

    x: float
    y: float
    width: float
    height: float

    def __post_init__(self) -> None:
        values = (self.x, self.y, self.width, self.height)
        if not all(math.isfinite(value) for value in values):
            raise ValueError("Bounding-box coordinates must be finite")
        if self.width <= 0 or self.height <= 0:
            raise ValueError("Bounding-box width and height must be positive")
        if self.x < 0 or self.y < 0 or self.x + self.width > 1 or self.y + self.height > 1:
            raise ValueError("Bounding box must stay inside the normalized page")


@dataclass(frozen=True, slots=True)
class SourceEvidence:
    """Traceable reference to a region of one immutable source-page raster."""

    source_sha256: str
    page_image_sha256: str
    page_index: int
    bbox: NormalizedBoundingBox
    region_label: str = "unspecified"
    polygon: tuple[tuple[float, float], ...] = ()

    def __post_init__(self) -> None:
        if not _SHA256.fullmatch(self.source_sha256):
            raise ValueError("source_sha256 must be a lowercase SHA-256 hex digest")
        if not _SHA256.fullmatch(self.page_image_sha256):
            raise ValueError("page_image_sha256 must be a lowercase SHA-256 hex digest")
        if self.page_index < 0:
            raise ValueError("page_index is zero-based and must be non-negative")
        if not self.region_label.strip():
            raise ValueError("region_label must not be empty")
        if self.polygon:
            if len(self.polygon) < 3:
                raise ValueError("A source polygon needs at least three points")
            normalized_points = []
            for point in self.polygon:
                if not isinstance(point, (tuple, list)) or len(point) != 2:
                    raise ValueError("Polygon points must be coordinate pairs")
                x, y = float(point[0]), float(point[1])
                if not math.isfinite(x) or not math.isfinite(y):
                    raise ValueError("Polygon points must contain two finite coordinates")
                if not 0.0 <= x <= 1.0 or not 0.0 <= y <= 1.0:
                    raise ValueError("Polygon points must stay inside the normalized page")
                normalized_points.append((x, y))
            object.__setattr__(self, "polygon", tuple(normalized_points))
            left, top = self.bbox.x, self.bbox.y
            right, bottom = left + self.bbox.width, top + self.bbox.height
            for x, y in normalized_points:
                if x < left - 1e-6 or x > right + 1e-6 or y < top - 1e-6 or y > bottom + 1e-6:
                    raise ValueError("Bounding box must enclose every polygon point")
