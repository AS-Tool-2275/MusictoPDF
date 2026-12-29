"""Text-first lyric layout anchored to canonical musical events.

This stage measures and places lyric text before note engraving. It never
changes syllable text, note events, pitch, duration, or source order.
"""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Sequence

from PIL import ImageFont

from .text_first import TextFirstLayoutConfig, TextLayoutOverflow


@dataclass(frozen=True, slots=True)
class AnchoredLyricToken:
    text: str
    verse_number: int
    staff_index: int
    system_id: str
    event_id: str
    source_order: int
    anchor_x: float
    baseline_y: float
    syllabic: str = "single"
    extender: str | None = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("Lyric text must not be empty")
        if self.verse_number < 1 or self.staff_index < 1:
            raise ValueError("Verse and staff numbers must be positive")
        if not self.system_id.strip() or not self.event_id.strip():
            raise ValueError("System and event identifiers must not be empty")
        if self.source_order < 0 or self.anchor_x < 0 or self.baseline_y < 0:
            raise ValueError("Lyric source order and anchor coordinates must be non-negative")
        if self.syllabic not in {"single", "begin", "middle", "end"}:
            raise ValueError("Unsupported syllabic value")
        if self.extender not in {None, "start", "continue", "stop"}:
            raise ValueError("Unsupported lyric extender")


@dataclass(frozen=True, slots=True)
class AnchoredLyricPlacement:
    text: str
    verse_number: int
    staff_index: int
    system_id: str
    event_id: str
    source_order: int
    x: float
    baseline_y: float
    width: float
    height: float
    syllabic: str
    extender: str | None

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def top(self) -> float:
        return self.baseline_y - self.height


@dataclass(frozen=True, slots=True)
class AnchoredVerseLayout:
    verse_number: int
    staff_index: int
    system_id: str
    placements: tuple[AnchoredLyricPlacement, ...]
    font_size_px: int
    font_name: str
    font_sha256: str
    word_gap_px: float
    status: str = "PASS"


def layout_anchored_verse_text(
    tokens: Sequence[AnchoredLyricToken],
    *,
    left_bound_px: float,
    right_bound_px: float,
    config: TextFirstLayoutConfig | None = None,
) -> AnchoredVerseLayout:
    """Centre syllables on their note anchors and reject any word collision.

    The anchors are calculated from exact musical onsets by the score layout
    planner. Text is never moved to a different note to make a line fit.
    """
    if not tokens:
        raise ValueError("At least one anchored lyric token is required")
    if left_bound_px < 0 or right_bound_px <= left_bound_px:
        raise ValueError("Lyric line bounds are invalid")
    verses = {item.verse_number for item in tokens}
    staves = {item.staff_index for item in tokens}
    systems = {item.system_id for item in tokens}
    if len(verses) != 1 or len(staves) != 1 or len(systems) != 1:
        raise ValueError("One anchored layout call must contain one verse, staff and system")
    orders = [item.source_order for item in tokens]
    if orders != sorted(orders) or len(orders) != len(set(orders)):
        raise ValueError("Anchored lyric tokens must have unique ascending source order")

    settings = config or TextFirstLayoutConfig()
    try:
        font = ImageFont.truetype(settings.font_path, settings.font_size_px)
    except OSError as exc:
        raise TextLayoutOverflow(
            f"Lyric font {settings.font_path!r} is unavailable; no fallback font or shrinking was applied."
        ) from exc
    font_path = Path(font.path).resolve()
    try:
        font_digest = sha256(font_path.read_bytes()).hexdigest()
    except OSError as exc:
        raise TextLayoutOverflow("Cannot verify the selected lyric font file.") from exc

    placements: list[AnchoredLyricPlacement] = []
    previous: AnchoredLyricPlacement | None = None
    for token in tokens:
        width = float(font.getlength(token.text))
        bbox = font.getbbox(token.text)
        height = float(bbox[3] - bbox[1])
        if width <= 0 or height <= 0:
            raise TextLayoutOverflow(f"Lyric font returned invalid metrics for {token.text!r}.")
        x = token.anchor_x - width / 2
        placement = AnchoredLyricPlacement(
            text=token.text,
            verse_number=token.verse_number,
            staff_index=token.staff_index,
            system_id=token.system_id,
            event_id=token.event_id,
            source_order=token.source_order,
            x=x,
            baseline_y=token.baseline_y,
            width=width,
            height=height,
            syllabic=token.syllabic,
            extender=token.extender,
        )
        if x < left_bound_px - 1e-6 or placement.right > right_bound_px + 1e-6:
            raise TextLayoutOverflow(
                f"Verse {token.verse_number}, system {token.system_id}: "
                f"syllable {token.text!r} exceeds the available line width. "
                "No shrinking or anchor reassignment was applied."
            )
        if previous is not None and x < previous.right + settings.word_gap_px - 1e-6:
            raise TextLayoutOverflow(
                f"Verse {token.verse_number}, system {token.system_id}: "
                f"syllables {previous.text!r} and {token.text!r} collide at their note anchors. "
                "Reflow the system or review the lyric-to-note mapping."
            )
        placements.append(placement)
        previous = placement

    return AnchoredVerseLayout(
        verse_number=next(iter(verses)),
        staff_index=next(iter(staves)),
        system_id=next(iter(systems)),
        placements=tuple(placements),
        font_size_px=settings.font_size_px,
        font_name=font_path.name,
        font_sha256=font_digest,
        word_gap_px=settings.word_gap_px,
    )
