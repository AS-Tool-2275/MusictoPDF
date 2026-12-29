"""Text-first lyric layout with fixed typography and collision-safe placement.

This module positions recognized lyric tokens only. It does not infer syllable
boundaries, map lyrics to notes, or alter musical events.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from hashlib import sha256
from pathlib import Path
from typing import Sequence

from PIL import ImageFont


class LayoutStatus(str, Enum):
    PASS = "PASS"
    REVIEW = "REVIEW"


class TextLayoutOverflow(ValueError):
    """Raised when fixed-size text cannot fit without overlap or clipping."""


@dataclass(frozen=True, slots=True)
class LyricToken:
    text: str
    source_order: int
    syllabic: str = "single"
    extender: str | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("Lyric token text must not be empty")
        if self.source_order < 0:
            raise ValueError("source_order must be non-negative")
        if self.syllabic not in {"single", "begin", "middle", "end"}:
            raise ValueError("Unsupported syllabic value")
        if self.extender not in {None, "start", "continue", "stop"}:
            raise ValueError("Unsupported lyric extender")


@dataclass(frozen=True, slots=True)
class TextLineInput:
    verse_number: int
    system_id: str
    source_order: int
    top_y: float
    available_width_px: float
    tokens: tuple[LyricToken, ...]
    left_x: float = 0.0

    def __post_init__(self) -> None:
        if self.verse_number < 1:
            raise ValueError("verse_number must be at least 1")
        if not self.system_id.strip():
            raise ValueError("system_id must not be empty")
        if self.source_order < 0:
            raise ValueError("source_order must be non-negative")
        if self.top_y < 0:
            raise ValueError("top_y must be non-negative")
        if self.left_x < 0:
            raise ValueError("left_x must be non-negative")
        if self.available_width_px <= 0:
            raise ValueError("available_width_px must be positive")
        if not self.tokens:
            raise ValueError("A text line must contain at least one token")
        orders = [token.source_order for token in self.tokens]
        if orders != sorted(orders) or len(orders) != len(set(orders)):
            raise ValueError("Lyric tokens must have unique, ascending source order")


@dataclass(frozen=True, slots=True)
class TextPlacement:
    text: str
    verse_number: int
    system_id: str
    source_order: int
    x: float
    y: float
    width: float
    height: float
    syllabic: str
    extender: str | None

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def bottom(self) -> float:
        return self.y + self.height


@dataclass(frozen=True, slots=True)
class TextLineLayout:
    verse_number: int
    system_id: str
    source_order: int
    top_y: float
    available_width_px: float
    placements: tuple[TextPlacement, ...]
    used_width_px: float


@dataclass(frozen=True, slots=True)
class VerseTextLayout:
    verse_number: int
    lines: tuple[TextLineLayout, ...]
    font_size_px: int
    font_name: str
    font_sha256: str
    word_gap_px: float
    separator_y: float
    separator_gap_px: float
    status: LayoutStatus

    @property
    def text_complete(self) -> bool:
        return self.status is LayoutStatus.PASS and bool(self.lines)


@dataclass(frozen=True, slots=True)
class TextFirstLayoutConfig:
    font_size_px: int = 31
    word_gap_px: float = 8.0
    separator_gap_px: float = 20.0
    font_path: str = "DejaVuSans.ttf"

    def __post_init__(self) -> None:
        if self.font_size_px != 31:
            raise ValueError("The current text-first profile fixes lyric text at 31 px")
        if self.word_gap_px < 0:
            raise ValueError("word_gap_px must be non-negative")
        if self.separator_gap_px < 0:
            raise ValueError("separator_gap_px must be non-negative")
        if not self.font_path.strip():
            raise ValueError("font_path must not be empty")


def tokenize_vietnamese_lyric(
    text: str,
    *,
    source_order_start: int = 0,
) -> tuple[LyricToken, ...]:
    """Split a recognized Vietnamese lyric line into whitespace-delimited syllables.

    Vietnamese orthographic spaces separate syllable units. Punctuation stays
    attached to its source syllable. This does not infer melisma, syllabic
    begin/middle/end values, or note anchors.
    """
    if source_order_start < 0:
        raise ValueError("source_order_start must be non-negative")
    syllables = text.split()
    if not syllables:
        raise ValueError("Lyric text must contain at least one syllable")
    return tuple(
        LyricToken(text=value, source_order=source_order_start + index)
        for index, value in enumerate(syllables)
    )


def _load_font(config: TextFirstLayoutConfig) -> tuple[ImageFont.FreeTypeFont, str, str]:
    path = Path(config.font_path)
    font = ImageFont.truetype(str(path), config.font_size_px)
    resolved = Path(font.path).resolve()
    digest = sha256(resolved.read_bytes()).hexdigest()
    return font, resolved.name, digest


def _measure_token(font: ImageFont.FreeTypeFont, text: str) -> tuple[float, float]:
    left, top, right, bottom = font.getbbox(text)
    width = float(font.getlength(text))
    height = float(bottom - top)
    if width <= 0 or height <= 0:
        raise ValueError(f"Font returned invalid metrics for lyric token {text!r}")
    return width, height


def layout_verse_text(
    lines: Sequence[TextLineInput],
    *,
    config: TextFirstLayoutConfig | None = None,
) -> VerseTextLayout:
    """Lay out every source system for one verse before notes are authorized.

    The caller supplies recognized lyric tokens and system-specific top coordinates.
    Tokens are positioned left-to-right using actual font metrics. Font size is
    fixed at 31 px; if the line does not fit, this function raises rather than
    shrinking, overlapping, wrapping, or changing the text.
    """
    if not lines:
        raise ValueError("At least one text line is required")
    verse_numbers = {line.verse_number for line in lines}
    if len(verse_numbers) != 1:
        raise ValueError("layout_verse_text accepts exactly one verse at a time")
    system_order = [line.source_order for line in lines]
    if system_order != sorted(system_order) or len(system_order) != len(set(system_order)):
        raise ValueError("Text lines must have unique, ascending source order")
    config = config or TextFirstLayoutConfig()
    font, font_name, font_digest = _load_font(config)

    layouts: list[TextLineLayout] = []
    max_bottom = 0.0
    for line in lines:
        x = line.left_x
        placements: list[TextPlacement] = []
        for index, token in enumerate(line.tokens):
            width, height = _measure_token(font, token.text)
            if index:
                x += config.word_gap_px
            placement = TextPlacement(
                text=token.text,
                verse_number=line.verse_number,
                system_id=line.system_id,
                source_order=token.source_order,
                x=x,
                y=line.top_y,
                width=width,
                height=height,
                syllabic=token.syllabic,
                extender=token.extender,
            )
            if placement.right > line.left_x + line.available_width_px + 1e-6:
                raise TextLayoutOverflow(
                    f"Verse {line.verse_number}, system {line.system_id}: "
                    f"31 px text needs {placement.right:.2f} px but only "
                    f"{line.available_width_px:.2f} px is available. "
                    "No shrinking or overlapping was applied."
                )
            if placements and placement.x + 1e-6 < placements[-1].right + config.word_gap_px:
                raise AssertionError("Internal text collision detected")
            placements.append(placement)
            max_bottom = max(max_bottom, placement.bottom)
            x = placement.right
        layouts.append(
            TextLineLayout(
                verse_number=line.verse_number,
                system_id=line.system_id,
                source_order=line.source_order,
                top_y=line.top_y,
                available_width_px=line.available_width_px,
                placements=tuple(placements),
                used_width_px=x - line.left_x,
            )
        )

    return VerseTextLayout(
        verse_number=next(iter(verse_numbers)),
        lines=tuple(layouts),
        font_size_px=config.font_size_px,
        font_name=font_name,
        font_sha256=font_digest,
        word_gap_px=config.word_gap_px,
        separator_y=max_bottom + config.separator_gap_px,
        separator_gap_px=config.separator_gap_px,
        status=LayoutStatus.PASS,
    )


def notes_phase_ready(
    completed_verses: Sequence[VerseTextLayout],
    *,
    verse_number: int,
) -> bool:
    """Permit note placement for one verse after all its system text is laid out.

    The workflow is intentionally stanza-by-stanza: finish all text systems for
    verse 1, place verse 1 notes, then proceed to verse 2, and so on.
    """
    if verse_number < 1:
        raise ValueError("verse_number must be at least 1")
    matches = [layout for layout in completed_verses if layout.verse_number == verse_number]
    if len(matches) > 1:
        raise ValueError("Duplicate verse text layouts are not allowed")
    return len(matches) == 1 and matches[0].text_complete
