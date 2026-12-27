"""Font-backed SMuFL metrics for ScoreFlow.

Reads the actual font file selected by the caller. It never substitutes
approximate widths or glyphs when a code point is missing. Coordinates are
font design units; use GlyphMetrics.scaled() to convert to page units.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TypeAlias

from fontTools.pens.boundsPen import BoundsPen
from fontTools.ttLib import TTFont

from scoreflow_glyphs import Glyph

Bounds: TypeAlias = tuple[float, float, float, float]


@dataclass(frozen=True)
class GlyphMetrics:
    glyph_name: str
    codepoint: int
    units_per_em: int
    advance_width: int
    bounds: Bounds | None

    @property
    def width(self) -> float:
        return 0.0 if self.bounds is None else self.bounds[2] - self.bounds[0]

    @property
    def height(self) -> float:
        return 0.0 if self.bounds is None else self.bounds[3] - self.bounds[1]

    def scaled(self, em_size: float) -> "ScaledGlyphMetrics":
        if em_size <= 0:
            raise ValueError("em_size must be positive")
        factor = float(em_size) / self.units_per_em
        bounds = None if self.bounds is None else tuple(v * factor for v in self.bounds)
        return ScaledGlyphMetrics(
            glyph_name=self.glyph_name,
            advance_width=self.advance_width * factor,
            bounds=bounds,
        )


@dataclass(frozen=True)
class ScaledGlyphMetrics:
    glyph_name: str
    advance_width: float
    bounds: Bounds | None


class SMuFLFontMetrics:
    """Read glyph mapping, advance widths, and outline bounds from a font."""

    def __init__(self, font_path: str | Path) -> None:
        self.font_path = Path(font_path)
        if not self.font_path.is_file():
            raise FileNotFoundError(f"SMuFL font not found: {self.font_path}")
        self._font = TTFont(str(self.font_path), lazy=False)
        try:
            self.units_per_em = int(self._font["head"].unitsPerEm)
            if self.units_per_em <= 0:
                raise ValueError("Font unitsPerEm must be positive")
            self._cmap = self._font.getBestCmap() or {}
            self._hmtx = self._font["hmtx"].metrics
            self._glyph_set = self._font.getGlyphSet()
        except Exception:
            self._font.close()
            raise

    def measure(self, glyph: Glyph) -> GlyphMetrics:
        """Measure one registered SMuFL glyph; fail explicitly if absent."""
        if not isinstance(glyph, Glyph):
            raise TypeError("glyph must be a registered Glyph")
        glyph_name = self._cmap.get(glyph.codepoint)
        if glyph_name is None:
            raise KeyError(
                f"Font {self.font_path.name!r} has no cmap entry for "
                f"{glyph.name} ({glyph.unicode_string})"
            )
        if glyph_name not in self._hmtx:
            raise ValueError(f"Font has no horizontal metrics for {glyph_name!r}")
        advance_width = int(self._hmtx[glyph_name][0])
        pen = BoundsPen(self._glyph_set)
        self._glyph_set[glyph_name].draw(pen)
        bounds = None if pen.bounds is None else tuple(float(v) for v in pen.bounds)
        return GlyphMetrics(
            glyph_name=glyph_name,
            codepoint=glyph.codepoint,
            units_per_em=self.units_per_em,
            advance_width=advance_width,
            bounds=bounds,
        )

    def close(self) -> None:
        self._font.close()

    def __enter__(self) -> "SMuFLFontMetrics":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
