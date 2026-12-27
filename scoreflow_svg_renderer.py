"""Small, deterministic SVG primitives for the native ScoreFlow renderer.

This module draws geometry only. It does not infer musical meaning, perform
horizontal engraving, or replace the production Verovio pipeline.
"""
from __future__ import annotations

from math import isfinite
from xml.etree import ElementTree as ET

from scoreflow_glyphs import Glyph, notehead_for_type

SVG_NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", SVG_NS)


def _finite(name: str, value: float) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a finite number") from exc
    if not isfinite(number):
        raise ValueError(f"{name} must be a finite number")
    return number


def _tag(name: str) -> str:
    return f"{{{SVG_NS}}}{name}"


class SVGRenderer:
    """Build a minimal SVG score fragment using millimetre coordinates."""

    def __init__(self, width_mm: float, height_mm: float) -> None:
        self.width_mm = _finite("width_mm", width_mm)
        self.height_mm = _finite("height_mm", height_mm)
        if self.width_mm <= 0 or self.height_mm <= 0:
            raise ValueError("SVG dimensions must be positive")
        self.root = ET.Element(_tag("svg"), {
            "version": "1.1",
            "width": f"{self.width_mm:g}mm",
            "height": f"{self.height_mm:g}mm",
            "viewBox": f"0 0 {self.width_mm:g} {self.height_mm:g}",
        })

    def _line(self, x1: float, y1: float, x2: float, y2: float,
              stroke: str, stroke_width: float, role: str) -> None:
        values = {
            "x1": _finite("x1", x1), "y1": _finite("y1", y1),
            "x2": _finite("x2", x2), "y2": _finite("y2", y2),
            "stroke_width": _finite("stroke_width", stroke_width),
        }
        if values["stroke_width"] <= 0:
            raise ValueError("stroke_width must be positive")
        ET.SubElement(self.root, _tag("line"), {
            "x1": f'{values["x1"]:g}', "y1": f'{values["y1"]:g}',
            "x2": f'{values["x2"]:g}', "y2": f'{values["y2"]:g}',
            "stroke": str(stroke), "stroke-width": f'{values["stroke_width"]:g}',
            "data-role": role,
        })

    def staff(self, x: float, y_top: float, width: float,
              line_spacing: float, line_count: int = 5,
              stroke: str = "#000000", stroke_width: float = 0.18) -> tuple[float, ...]:
        """Draw staff lines and return their y coordinates, top to bottom."""
        x = _finite("x", x)
        y_top = _finite("y_top", y_top)
        width = _finite("width", width)
        line_spacing = _finite("line_spacing", line_spacing)
        if width <= 0 or line_spacing <= 0:
            raise ValueError("staff width and line spacing must be positive")
        if not isinstance(line_count, int) or line_count < 1:
            raise ValueError("line_count must be a positive integer")
        ys = tuple(y_top + index * line_spacing for index in range(line_count))
        for y in ys:
            self._line(x, y, x + width, y, stroke, stroke_width, "staff-line")
        return ys

    def ledger_line(self, x1: float, x2: float, y: float,
                    stroke: str = "#000000", stroke_width: float = 0.18) -> None:
        """Draw one ledger line; callers determine pitch and required position."""
        x1 = _finite("x1", x1)
        x2 = _finite("x2", x2)
        if x2 <= x1:
            raise ValueError("ledger line x2 must be greater than x1")
        self._line(x1, y, x2, y, stroke, stroke_width, "ledger-line")

    def barline(self, x: float, y_top: float, y_bottom: float,
                stroke: str = "#000000", stroke_width: float = 0.22) -> None:
        y_top = _finite("y_top", y_top)
        y_bottom = _finite("y_bottom", y_bottom)
        if y_bottom <= y_top:
            raise ValueError("barline bottom must be below its top")
        self._line(x, y_top, x, y_bottom, stroke, stroke_width, "barline")

    def glyph(self, glyph: Glyph, x: float, y: float, font_size: float,
              color: str = "#000000", font_family: str = "Bravura, Noto Music, serif") -> None:
        """Place one SMuFL glyph by its registered code point.

        x/y are SVG text anchor coordinates; actual font metrics are not yet
        loaded, so callers must not treat this as metric-aware engraving.
        """
        if not isinstance(glyph, Glyph):
            raise TypeError("glyph must be a registered Glyph")
        x = _finite("x", x)
        y = _finite("y", y)
        font_size = _finite("font_size", font_size)
        if font_size <= 0:
            raise ValueError("font_size must be positive")
        node = ET.SubElement(self.root, _tag("text"), {
            "x": f"{x:g}", "y": f"{y:g}",
            "font-family": str(font_family), "font-size": f"{font_size:g}",
            "fill": str(color), "data-role": "smufl-glyph",
            "data-glyph": glyph.name,
        })
        node.text = glyph.character

    def notehead(self, note_type: str, x: float, y: float, font_size: float,
                 color: str = "#000000") -> None:
        """Place the canonical notehead for a MusicXML note type."""
        self.glyph(notehead_for_type(note_type), x, y, font_size, color)

    def to_string(self) -> str:
        """Serialize valid, namespace-qualified SVG XML."""
        return ET.tostring(self.root, encoding="unicode", xml_declaration=True)
