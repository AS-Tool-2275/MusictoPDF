"""SMuFL flag preview renderer using bundled Bravura outlines and anchors."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from .font_manager import load_default_metadata, load_default_font_bytes


class FlagDirection(str, Enum):
    UP = "up"
    DOWN = "down"


# Unicode code points from the SMuFL standard, not textual backslash-u strings.
FLAG_SUFFIXES = {1: "8th", 2: "16th", 3: "32nd", 4: "64th"}


def _flag_glyph_name(count: int, direction: FlagDirection) -> str:
    suffix = "Up" if direction is FlagDirection.UP else "Down"
    return f"flag{FLAG_SUFFIXES[count]}{suffix}"


FLAG_GLYPHS: dict[tuple[int, FlagDirection], str] = {
    (1, FlagDirection.UP): "\uE240",
    (1, FlagDirection.DOWN): "\uE241",
    (2, FlagDirection.UP): "\uE242",
    (2, FlagDirection.DOWN): "\uE243",
    (3, FlagDirection.UP): "\uE244",
    (3, FlagDirection.DOWN): "\uE245",
    (4, FlagDirection.UP): "\uE246",
    (4, FlagDirection.DOWN): "\uE247",
}


@dataclass(frozen=True)
class FlagSpec:
    beams_or_flags: int
    direction: FlagDirection = FlagDirection.UP

    def __post_init__(self) -> None:
        if self.beams_or_flags not in (1, 2, 3, 4):
            raise ValueError("Flag count must be between 1 and 4.")

    @property
    def glyph(self) -> str:
        return FLAG_GLYPHS[(self.beams_or_flags, self.direction)]

    @property
    def glyph_name(self) -> str:
        return _flag_glyph_name(self.beams_or_flags, self.direction)


class FlagRenderer:
    """Render isolated flagged notes with Bravura's font-specific SMuFL anchors."""

    def __init__(self, font_bytes: bytes | None = None, metadata: dict | None = None):
        self._font_bytes = font_bytes if font_bytes is not None else load_default_font_bytes()
        self._metadata = metadata if metadata is not None else load_default_metadata()
        if not self._font_bytes:
            raise ValueError("Bravura font data is empty.")
        if self._metadata.get("fontName") != "Bravura":
            raise ValueError("FlagRenderer requires Bravura SMuFL metadata.")

    def render_sheet(self, staff_space: int = 14, dpi_scale: float = 1.0) -> Image.Image:
        if staff_space < 6:
            raise ValueError("staff_space must be at least 6 pixels for a readable preview.")
        if dpi_scale <= 0:
            raise ValueError("dpi_scale must be positive.")
        scale = float(dpi_scale)
        ss = max(1, round(staff_space * scale))
        width, height = round(900 * scale), round(520 * scale)
        image = Image.new("RGB", (width, height), "white")
        draw = ImageDraw.Draw(image)
        line_gap = ss * 2
        staff_top = round(85 * scale)
        staff_left, staff_right = round(35 * scale), width - round(35 * scale)
        for i in range(5):
            y = staff_top + i * line_gap
            draw.line((staff_left, y, staff_right, y), fill="#333333", width=max(1, round(scale)))

        font_size = max(8, round(4 * ss))
        try:
            font = ImageFont.truetype(BytesIO(self._font_bytes), font_size)
        except OSError as exc:
            raise ValueError("Cannot read bundled Bravura OpenType font.") from exc

        entries = [(n, d) for d in (FlagDirection.UP, FlagDirection.DOWN) for n in (1, 2, 3, 4)]
        col_x = [round(x * scale) for x in (95, 295, 495, 695)]
        row_y = [round(170 * scale), round(355 * scale)]
        for idx, (count, direction) in enumerate(entries):
            row, col = divmod(idx, 4)
            x, note_y = col_x[col], row_y[row]
            stem_up = direction is FlagDirection.UP
            note_rx, note_ry = round(13 * scale), round(8 * scale)
            draw.ellipse((x-note_rx, note_y-note_ry, x+note_rx, note_y+note_ry), fill="#111111")
            stem_x = x + round(12 * scale) if stem_up else x - round(12 * scale)
            stem_tip = note_y - round(3.5 * ss) if stem_up else note_y + round(3.5 * ss)
            draw.line((stem_x, note_y, stem_x, stem_tip), fill="#111111", width=max(2, round(1.1 * scale)))

            glyph_name = _flag_glyph_name(count, direction)
            anchor_name = "stemUpNW" if stem_up else "stemDownSW"
            anchor = self._metadata.get("glyphsWithAnchors", {}).get(glyph_name, {}).get(anchor_name)
            if not anchor or len(anchor) != 2:
                raise ValueError(f"Missing Bravura anchor {anchor_name} for {glyph_name}.")
            baseline_x = stem_x - anchor[0] * ss
            baseline_y = stem_tip + anchor[1] * ss
            draw.text((round(baseline_x), round(baseline_y)), FLAG_GLYPHS[(count, direction)],
                      font=font, fill="#111111", anchor="ls")
            draw.text((x-round(35*scale), note_y+round(55*scale)),
                      f"{count} flag{'s' if count > 1 else ''} / {direction.value}",
                      fill="#333333", font=ImageFont.load_default())

        draw.text((round(35*scale), round(25*scale)),
                  f"ScoreFlow — Bravura {self._metadata.get('fontVersion', '')} Flag Lab",
                  fill="#111111", font=ImageFont.load_default())
        draw.text((round(35*scale), height-round(25*scale)),
                  "Glyph outlines and stem anchors from bundled Bravura SMuFL assets.",
                  fill="#555555", font=ImageFont.load_default())
        return image

    def render_png(self, staff_space: int = 14, dpi_scale: float = 1.0) -> bytes:
        buffer = BytesIO()
        self.render_sheet(staff_space=staff_space, dpi_scale=dpi_scale).save(buffer, format="PNG")
        return buffer.getvalue()
