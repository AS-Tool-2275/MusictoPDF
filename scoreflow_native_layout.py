"""Native ScoreFlow vertical layout primitives.

This module is the first independent foundation for the native engraving
engine. It deliberately contains no Verovio imports and does not render glyphs.
It owns one narrow responsibility: place complete staff+lyrics blocks in
reading order using measured extents, with page breaks and bounded lyric
scaling. Musical semantics remain in MusicXML and are not modified here.

The production pipeline is switched to this module only after the native
MusicXML model, glyph renderer, PDF backend, and visual regression suite exist.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import Iterable


@dataclass(frozen=True)
class SystemBlock:
    """Measured vertical demand for one complete musical system."""

    system_id: str
    staff_height_mm: float
    lyric_row_heights_mm: tuple[float, ...] = ()
    chord_lane_height_mm: float = 0.0
    gap_before_mm: float = 0.0
    gap_after_mm: float = 0.0

    def __post_init__(self) -> None:
        if not self.system_id:
            raise ValueError("system_id must not be empty")
        values = (
            self.staff_height_mm,
            self.chord_lane_height_mm,
            self.gap_before_mm,
            self.gap_after_mm,
            *self.lyric_row_heights_mm,
        )
        if any(not isfinite(value) for value in values):
            raise ValueError("System dimensions and gaps must be finite numbers")
        if any(value < 0 for value in values):
            raise ValueError("System dimensions and gaps must be non-negative")
        if self.staff_height_mm <= 0:
            raise ValueError("staff_height_mm must be positive")

    @property
    def lyric_height_mm(self) -> float:
        return sum(self.lyric_row_heights_mm)

    @property
    def content_height_mm(self) -> float:
        return (
            self.chord_lane_height_mm
            + self.staff_height_mm
            + self.lyric_height_mm
        )

    @property
    def total_height_mm(self) -> float:
        return self.gap_before_mm + self.content_height_mm + self.gap_after_mm


@dataclass(frozen=True)
class PlacedSystem:
    system_id: str
    page_number: int
    top_mm: float
    chord_lane_height_mm: float
    staff_top_mm: float
    staff_height_mm: float
    lyric_top_mm: float
    lyric_row_heights_mm: tuple[float, ...]
    lyric_scale: float
    bottom_mm: float

    @property
    def lyric_bottom_mm(self) -> float:
        return self.lyric_top_mm + sum(self.lyric_row_heights_mm) * self.lyric_scale


@dataclass(frozen=True)
class NativeLayoutResult:
    placements: tuple[PlacedSystem, ...]
    page_count: int
    warnings: tuple[str, ...] = ()


def layout_systems_sequentially(
    systems: Iterable[SystemBlock],
    *,
    page_height_mm: float,
    top_margin_mm: float,
    bottom_margin_mm: float,
    minimum_lyric_scale: float = 0.85,
    scale_step: float = 0.05,
) -> NativeLayoutResult:
    """Place each complete staff+lyrics block before considering the next.

    Lyrics are scaled only when the unscaled complete block cannot fit in the
    remaining page height. Staff and chord geometry are never scaled. If the
    block still cannot fit at the configured minimum scale, it moves intact to
    the next page. A block taller than the usable page is reported as a warning
    rather than clipped or silently altered.
    """
    page_geometry = (page_height_mm, top_margin_mm, bottom_margin_mm)
    if any(not isfinite(value) for value in page_geometry):
        raise ValueError("Page dimensions and margins must be finite numbers")
    if page_height_mm <= 0:
        raise ValueError("page_height_mm must be positive")
    if min(top_margin_mm, bottom_margin_mm) < 0:
        raise ValueError("Page margins must be non-negative")
    if top_margin_mm + bottom_margin_mm >= page_height_mm:
        raise ValueError("Page margins leave no usable vertical area")
    if not isfinite(minimum_lyric_scale) or not 0 < minimum_lyric_scale <= 1:
        raise ValueError("minimum_lyric_scale must be finite and in (0, 1]")
    if not isfinite(scale_step) or not 0 < scale_step < 1:
        raise ValueError("scale_step must be finite and in (0, 1)")

    blocks = tuple(systems)
    if not blocks:
        return NativeLayoutResult((), 0)

    usable_bottom = page_height_mm - bottom_margin_mm
    page = 1
    cursor = top_margin_mm
    placed: list[PlacedSystem] = []
    warnings: list[str] = []

    for block in blocks:
        scale = 1.0

        def required_height(candidate_scale: float) -> float:
            return (
                block.gap_before_mm
                + block.chord_lane_height_mm
                + block.staff_height_mm
                + block.lyric_height_mm * candidate_scale
                + block.gap_after_mm
            )

        available = usable_bottom - cursor
        while required_height(scale) > available + 1e-9 and scale > minimum_lyric_scale:
            scale = max(minimum_lyric_scale, round(scale - scale_step, 6))

        if required_height(scale) > available + 1e-9:
            if cursor > top_margin_mm:
                page += 1
                cursor = top_margin_mm
                available = usable_bottom - cursor
                scale = 1.0
                while required_height(scale) > available + 1e-9 and scale > minimum_lyric_scale:
                    scale = max(minimum_lyric_scale, round(scale - scale_step, 6))

        total = required_height(scale)
        if total > usable_bottom - cursor + 1e-9:
            warnings.append(
                f"{block.system_id}: complete system block exceeds usable page "
                f"height at minimum lyric scale {minimum_lyric_scale:.2f}"
            )

        top = cursor + block.gap_before_mm
        staff_top = top + block.chord_lane_height_mm
        lyric_top = staff_top + block.staff_height_mm
        bottom = top + block.content_height_mm - block.lyric_height_mm + block.lyric_height_mm * scale
        placed.append(
            PlacedSystem(
                system_id=block.system_id,
                page_number=page,
                top_mm=top,
                chord_lane_height_mm=block.chord_lane_height_mm,
                staff_top_mm=staff_top,
                staff_height_mm=block.staff_height_mm,
                lyric_top_mm=lyric_top,
                lyric_row_heights_mm=block.lyric_row_heights_mm,
                lyric_scale=scale,
                bottom_mm=bottom,
            )
        )
        cursor = cursor + total

    return NativeLayoutResult(tuple(placed), page, tuple(warnings))
