"""SMuFL flag preview renderer backed by a user-supplied Bravura font.

The renderer draws the SMuFL flag glyph from the font; it does not recreate
flag contours with hand-authored paths. Staff-space is the layout unit.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from io import BytesIO
from pathlib import Path
from typing import BinaryIO

from PIL import Image, ImageDraw, ImageFont


class FlagDirection(str, Enum):
    UP = "up"
    DOWN = "down"


# SMuFL Private Use Area code points (SMuFL 1.4 flag table).
FLAG_GLYPHS: dict[tuple[int, FlagDirection], str] = {
    (1, FlagDirection.UP): "\\uE240",
    (1, FlagDirection.DOWN): "\\uE241",
    (2, FlagDirection.UP): "\\uE242",
    (2, FlagDirection.DOWN): "\\uE243",
    (3, FlagDirection.UP): "\\uE244",
    (3, FlagDirection.DOWN): "\\uE245",
    (4, FlagDirection.UP): "\\uE246",
    (4, FlagDirection.DOWN): "\\uE247",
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


class FlagRenderer:
    """Render isolated flagged notes using an uploaded SMuFL-compatible font."""

    def __init__(self, font_bytes: bytes):
        if not font_bytes:
            raise ValueError("A Bravura or other SMuFL font file is required.")
        self._font_bytes = font_bytes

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

        # SMuFL glyph size is tied to staff-space. A four-space em is a practical
        # preview scale; the font's own outlines determine the flag contour.
        font_size = max(8, round(4 * ss))
        try:
            font = ImageFont.truetype(BytesIO(self._font_bytes), font_size)
        except OSError as exc:
            raise ValueError("Cannot read this font. Please upload Bravura.otf or a valid SMuFL font.") from exc

        labels_font = ImageFont.load_default()
        entries = [(1, FlagDirection.UP), (2, FlagDirection.UP),
                   (3, FlagDirection.UP), (4, FlagDirection.UP),
                   (1, FlagDirection.DOWN), (2, FlagDirection.DOWN),
                   (3, FlagDirection.DOWN), (4, FlagDirection.DOWN)]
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
            glyph = FLAG_GLYPHS[(count, direction)]
            # Place the SMuFL flag glyph at the stem tip. This is a visual lab;
            # production engraving will additionally consume font anchor metadata.
            draw.text((stem_x, stem_tip), glyph, font=font, fill="#111111", anchor="ls")
            label = f"{count} flag{'s' if count > 1 else ''} / {direction.value}"
            draw.text((x-round(35*scale), note_y+round(55*scale)), label, fill="#333333", font=labels_font)

        title_font = ImageFont.load_default()
        draw.text((round(35*scale), round(25*scale)), "ScoreFlow — SMuFL Flag Lab (isolated notes)", fill="#111111", font=title_font)
        draw.text((round(35*scale), height-round(25*scale)), "Preview scale: 3.5 staff spaces per stem; glyph outline comes from uploaded font.", fill="#555555", font=title_font)
        return image

    def render_png(self, staff_space: int = 14, dpi_scale: float = 1.0) -> bytes:
        buffer = BytesIO()
        self.render_sheet(staff_space=staff_space, dpi_scale=dpi_scale).save(buffer, format="PNG")
        return buffer.getvalue()
