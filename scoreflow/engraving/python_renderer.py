"""Python-native vector engraver for the supported canonical score profile.

The renderer consumes immutable ScoreDocument data only. It does not call
Verovio, MuseScore, LilyPond or Audiveris, and it never repairs musical events.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from fractions import Fraction
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from typing import Iterable

import pymupdf

from scoreflow.domain.models import (
    Accidental,
    BarlineStyle,
    ClefSign,
    ScoreDocument,
)
from scoreflow.domain.validation import ScoreValidationReport, validate_score
from scoreflow.layout.score_layout import (
    EventPosition,
    ScoreLayoutConfig,
    ScoreLayoutError,
    ScoreLayoutPlan,
)
from scoreflow.layout.controller import build_layout_plan
from scoreflow.engraving.font_manager import (
    FontAssetError,
    load_default_font_bytes,
)
from scoreflow.layout.anchored import AnchoredLyricPlacement


PAGE_WIDTH_PT = 960.0
PAGE_HEIGHT_PT = 540.0
PX_TO_PT = PAGE_WIDTH_PT / 1920.0

# SMuFL code points from the Bravura/SMuFL standard.
_GLYPHS = {
    "treble-clef": "\ue050",
    "bass-clef": "\ue062",
    "c-clef": "\ue05c",
    "sharp": "\ue262",
    "flat": "\ue260",
    "natural": "\ue261",
    "double-sharp": "\ue263",
    "double-flat": "\ue264",
    "flag-8-up": "\ue240",
    "flag-8-down": "\ue241",
    "flag-16-up": "\ue242",
    "flag-16-down": "\ue243",
    "flag-32-up": "\ue244",
    "flag-32-down": "\ue245",
    "flag-64-up": "\ue246",
    "flag-64-down": "\ue247",
}
_STEP_INDEX = {"C": 0, "D": 1, "E": 2, "F": 3, "G": 4, "A": 5, "B": 6}
_SHARP_ORDER = ("F", "C", "G", "D", "A", "E", "B")
_FLAT_ORDER = ("B", "E", "A", "D", "G", "C", "F")
_NOTE_BASE_QUARTERS = {
    "maxima": Fraction(32),
    "long": Fraction(16),
    "breve": Fraction(8),
    "whole": Fraction(4),
    "half": Fraction(2),
    "quarter": Fraction(1),
    "eighth": Fraction(1, 2),
    "16th": Fraction(1, 4),
    "32nd": Fraction(1, 8),
    "64th": Fraction(1, 16),
    "128th": Fraction(1, 32),
    "256th": Fraction(1, 64),
    "512th": Fraction(1, 128),
    "1024th": Fraction(1, 256),
}
_DOT_FACTOR = {
    0: Fraction(1),
    1: Fraction(3, 2),
    2: Fraction(7, 4),
    3: Fraction(15, 8),
    4: Fraction(31, 16),
}


class EngravingError(ValueError):
    """The canonical score cannot be safely engraved by the current renderer."""


@dataclass(frozen=True, slots=True)
class EngravingConfig:
    layout: ScoreLayoutConfig = ScoreLayoutConfig()
    notehead_width_px: float = 15.0
    notehead_height_px: float = 10.0
    stem_length_staff_spaces: float = 3.5
    lyric_font_path: str = "DejaVuSans.ttf"
    lyric_font_size_px: int = 31
    show_review_watermark: bool = True

    def __post_init__(self) -> None:
        if self.notehead_width_px <= 0 or self.notehead_height_px <= 0:
            raise ValueError("Notehead dimensions must be positive")
        if self.stem_length_staff_spaces <= 0:
            raise ValueError("Stem length must be positive")
        if self.lyric_font_size_px != 31:
            raise ValueError("The current projection lyric profile fixes text at 31 px")


@dataclass(frozen=True, slots=True)
class EngravingArtifact:
    pdf_bytes: bytes
    preview_png: bytes
    report: dict[str, object]


def _semantic_hash(score: ScoreDocument) -> str:
    payload = json.dumps(
        score.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return sha256(payload).hexdigest()


def _point(x_px: float, y_px: float) -> pymupdf.Point:
    return pymupdf.Point(x_px * PX_TO_PT, y_px * PX_TO_PT)


def _rect(x1: float, y1: float, x2: float, y2: float) -> pymupdf.Rect:
    return pymupdf.Rect(
        x1 * PX_TO_PT, y1 * PX_TO_PT, x2 * PX_TO_PT, y2 * PX_TO_PT
    )


def _draw_glyph(page, font_name: str, glyph: str, x_px: float, baseline_px: float,
                size_px: float, color=(0, 0, 0)) -> None:
    page.insert_text(
        _point(x_px, baseline_px),
        glyph,
        fontsize=size_px * PX_TO_PT,
        fontname=font_name,
        color=color,
    )


def _note_kind(event, measure=None) -> tuple[str, int]:
    tuplet = None
    if measure is not None:
        matches = [group for group in measure.tuplets if event.event_id in group.event_ids]
        if len(matches) > 1:
            raise EngravingError(
                f"Event {event.event_id} belongs to nested tuplets; this renderer profile cannot engrave nested tuplets."
            )
        tuplet = matches[0] if matches else None
    ratio = Fraction(1) if tuplet is None else Fraction(tuplet.normal_notes, tuplet.actual_notes)
    if event.notated_type is not None:
        kind = event.notated_type
        expected = _NOTE_BASE_QUARTERS[kind] * _DOT_FACTOR[event.dots] * ratio
        if expected != event.duration.quarter_units:
            raise EngravingError(
                f"Event {event.event_id}: stored duration does not match its written type, dots "
                "and tuplet ratio; note value is not guessed."
            )
    else:
        written_duration = event.duration.quarter_units / ratio
        kind = next(
            (name for name, value in _NOTE_BASE_QUARTERS.items()
             if value * _DOT_FACTOR[event.dots] == written_duration),
            None,
        )
        if kind is None:
            raise EngravingError(
                f"Event {event.event_id} has no notated type matching exact written duration "
                f"{written_duration}; note value is not guessed."
            )
    flags = {"eighth": 1, "16th": 2, "32nd": 3, "64th": 4,
             "128th": 5, "256th": 6, "512th": 7, "1024th": 8}.get(kind, 0)
    return kind, flags


def _check_supported_score(score: ScoreDocument) -> None:
    for measure in score.measures:
        for event in measure.events:
            kind, flag_count = _note_kind(event, measure)
            if flag_count > 4:
                raise EngravingError(
                    f"Event {event.event_id} uses {kind}, beyond the current 8th-to-64th flag glyph profile."
                )
            if not event.is_rest:
                if event.pitch.alter not in {Fraction(-2), Fraction(-1), Fraction(0), Fraction(1), Fraction(2)}:
                    raise EngravingError(
                        f"Event {event.event_id}: microtonal pitch alteration {event.pitch.alter} "
                        "is not supported by this Bravura renderer profile."
                    )
                expected_alter = {
                    Accidental.DOUBLE_FLAT: Fraction(-2),
                    Accidental.FLAT: Fraction(-1),
                    Accidental.NATURAL: Fraction(0),
                    Accidental.SHARP: Fraction(1),
                    Accidental.DOUBLE_SHARP: Fraction(2),
                }
                if event.accidental is not None and event.pitch.alter != expected_alter[event.accidental]:
                    raise EngravingError(
                        f"Event {event.event_id}: printed accidental and pitch alteration disagree."
                    )
                if event.accidental not in {
                    None, Accidental.DOUBLE_FLAT, Accidental.FLAT, Accidental.NATURAL,
                    Accidental.SHARP, Accidental.DOUBLE_SHARP,
                }:
                    raise EngravingError(f"Event {event.event_id} has an unsupported accidental.")
            if event.is_rest and event.measure_rest:
                if kind not in {"whole", "breve", "long", "maxima"}:
                    raise EngravingError("Full-measure rest display is inconsistent with its note type.")
            supported_articulations = {
                "accent", "strong-accent", "staccato", "tenuto",
                "detached-legato", "staccatissimo",
            }
            unknown_articulations = set(event.articulations) - supported_articulations
            if unknown_articulations:
                raise EngravingError(
                    f"Event {event.event_id} has unsupported articulations: "
                    + ", ".join(sorted(unknown_articulations))
                )
        for beam in measure.beams:
            if beam.level > 4:
                raise EngravingError("Beam levels above four are outside the current renderer profile.")
        for tuplet in measure.tuplets:
            if tuplet.actual_notes < 1 or tuplet.normal_notes < 1:
                raise EngravingError("Tuplet ratio is invalid.")
        for chord in measure.chords:
            if chord.anchor_event_id is None:
                raise EngravingError(
                    f"Chord symbol {chord.symbol_id} has no event anchor; chord placement is not guessed."
                )


def _draw_staff(page, top_px: float, left_px: float, right_px: float, staff_space: float) -> None:
    for line_index in range(5):
        y = top_px + line_index * staff_space * 2
        page.draw_line(_point(left_px, y), _point(right_px, y),
                       color=(0.08, 0.08, 0.08), width=0.42)


def _staff_reference_y(score: ScoreDocument, staff: int, top_px: float,
                       staff_space: float) -> float:
    clef = score.clefs.get(staff)
    if clef is None:
        raise EngravingError(f"Staff {staff} has no clef; note pitch cannot be positioned safely.")
    bottom = top_px + staff_space * 8
    if clef.sign is ClefSign.G:
        if clef.line != 2:
            raise EngravingError("Only the standard treble clef on line 2 is currently supported.")
        reference_line_from_bottom = 1
    elif clef.sign is ClefSign.F:
        if clef.line != 4:
            raise EngravingError("Only the standard bass clef on line 4 is currently supported.")
        reference_line_from_bottom = 3
    elif clef.sign is ClefSign.C:
        reference_line_from_bottom = clef.line - 1
    else:
        raise EngravingError(f"Clef {clef.sign.value} is not supported by pitched note engraving.")
    return bottom - reference_line_from_bottom * staff_space * 2


def _note_y(score: ScoreDocument, event, staff_top: float, staff_space: float) -> float:
    clef = score.clefs[event.staff]
    if clef.sign is ClefSign.G:
        reference_step, reference_octave = "G", 4
    elif clef.sign is ClefSign.F:
        reference_step, reference_octave = "F", 3
    else:
        reference_step, reference_octave = "C", 4
    current_index = event.pitch.octave * 7 + _STEP_INDEX[event.pitch.step]
    reference_index = reference_octave * 7 + _STEP_INDEX[reference_step]
    diatonic_offset = current_index - reference_index + clef.octave_change * 7
    return _staff_reference_y(score, event.staff, staff_top, staff_space) - diatonic_offset * staff_space


def _draw_ledger_lines(page, x_px: float, y_px: float, top_px: float,
                       staff_space: float, width_px: float) -> None:
    top = top_px
    bottom = top_px + staff_space * 8
    if y_px < top - 1e-6:
        line_y = top - staff_space * 2
        while line_y >= y_px - staff_space * 0.45:
            page.draw_line(_point(x_px - width_px, line_y), _point(x_px + width_px, line_y),
                           color=(0.05, 0.05, 0.05), width=0.45)
            line_y -= staff_space * 2
    elif y_px > bottom + 1e-6:
        line_y = bottom + staff_space * 2
        while line_y <= y_px + staff_space * 0.45:
            page.draw_line(_point(x_px - width_px, line_y), _point(x_px + width_px, line_y),
                           color=(0.05, 0.05, 0.05), width=0.45)
            line_y += staff_space * 2


def _draw_accidental(page, font_name: str, accidental: Accidental | None,
                     pitch_alter: Fraction, x_px: float, y_px: float, staff_space: float) -> float:
    # A pitch alteration is sounding semantics and may come from a key
    # signature. Only the explicit accidental field represents a printed glyph.
    actual = accidental
    if actual is None:
        return x_px
    glyph = {
        Accidental.SHARP: _GLYPHS["sharp"],
        Accidental.FLAT: _GLYPHS["flat"],
        Accidental.NATURAL: _GLYPHS["natural"],
        Accidental.DOUBLE_SHARP: _GLYPHS["double-sharp"],
        Accidental.DOUBLE_FLAT: _GLYPHS["double-flat"],
    }[actual]
    _draw_glyph(page, font_name, glyph, x_px - staff_space * 1.45, y_px + staff_space * 0.7,
                staff_space * 3.2)
    return x_px - staff_space * 1.7


def _draw_barline(page, style: BarlineStyle, x_px: float, top_px: float,
                  staff_space: float) -> None:
    bottom = top_px + staff_space * 8
    if style is BarlineStyle.NONE:
        return
    widths = {
        BarlineStyle.REGULAR: (1.0,),
        BarlineStyle.DOTTED: (0.8,),
        BarlineStyle.DASHED: (0.8,),
        BarlineStyle.HEAVY: (2.8,),
        BarlineStyle.LIGHT_LIGHT: (0.8, 0.8),
        BarlineStyle.LIGHT_HEAVY: (0.8, 2.8),
        BarlineStyle.HEAVY_LIGHT: (2.8, 0.8),
        BarlineStyle.HEAVY_HEAVY: (2.8, 2.8),
    }
    for i, line_width in enumerate(widths[style]):
        x = x_px + i * staff_space * 0.42
        if style is BarlineStyle.DOTTED:
            y = top_px
            while y < bottom:
                page.draw_line(_point(x, y), _point(x, min(y + 2, bottom)), width=line_width)
                y += 5
        elif style is BarlineStyle.DASHED:
            y = top_px
            while y < bottom:
                page.draw_line(_point(x, y), _point(x, min(y + 4, bottom)), width=line_width)
                y += 7
        else:
            page.draw_line(_point(x, top_px), _point(x, bottom), width=line_width)


def _draw_key_signature(page, font_name: str, fifths: int, x_px: float,
                        top_px: float, staff_space: float, clef_sign: ClefSign) -> float:
    if not -7 <= fifths <= 7:
        raise EngravingError("Key signature outside the supported circle-of-fifths range.")
    if fifths == 0:
        return x_px
    order = _SHARP_ORDER if fifths > 0 else _FLAT_ORDER
    glyph = _GLYPHS["sharp"] if fifths > 0 else _GLYPHS["flat"]
    # Conventional alternating staff positions for the common G/F/C clefs.
    # Positions are octave-independent; key signatures do not modify note pitch.
    y_positions = {
        ClefSign.G: (1.0, -0.5, 1.5, 0.0, 2.0, 0.5, 2.5),
        ClefSign.F: (2.5, 1.0, 3.0, 1.5, 3.5, 2.0, 4.0),
        ClefSign.C: (1.5, 0.0, 2.0, 0.5, 2.5, 1.0, 3.0),
    }
    positions = y_positions.get(clef_sign)
    if positions is None:
        raise EngravingError(f"Key signature engraving is unsupported for clef {clef_sign.value}.")
    for index in range(abs(fifths)):
        baseline = top_px + (4.0 - positions[index]) * staff_space
        _draw_glyph(page, font_name, glyph, x_px, baseline, staff_space * 3.0)
        x_px += staff_space * 1.25
    return x_px + staff_space * 0.4


def _draw_note(page, font_name: str, score: ScoreDocument, measure, event, position: EventPosition,
               staff_top: float, cfg: EngravingConfig, beam_stem_override: float | None = None) -> tuple[float, float]:
    staff_space = cfg.layout.staff_space_px
    kind, flags = _note_kind(event, measure)
    x, y = position.x, position.y
    if event.is_rest:
        # Source rest type is preserved. This minimal glyph set uses a separate
        # vector shape for whole/half and Bravura's standard quarter/eighth flags.
        if kind == "whole":
            page.draw_rect(_rect(x - 7, y - staff_space * 1.9, x + 7, y - staff_space * 1.1),
                           color=None, fill=(0.05, 0.05, 0.05))
        elif kind == "half":
            page.draw_rect(_rect(x - 7, y - staff_space * 0.8, x + 7, y),
                           color=None, fill=(0.05, 0.05, 0.05))
        elif kind == "quarter":
            # Compact vector zig-zag quarter rest.
            p = [
                _point(x + 2, y - 18), _point(x - 3, y - 7),
                _point(x + 5, y + 1), _point(x - 4, y + 12),
            ]
            shape = page.new_shape()
            for start, end in zip(p, p[1:]):
                shape.draw_line(start, end)
            shape.finish(color=(0.02, 0.02, 0.02), width=1.6)
            shape.commit()
        else:
            flag_count = max(1, flags)
            glyph = _GLYPHS["flag-8-up"] if flag_count == 1 else _GLYPHS["flag-16-up"] if flag_count == 2 else _GLYPHS["flag-32-up"] if flag_count == 3 else _GLYPHS["flag-64-up"]
            _draw_glyph(page, font_name, glyph, x - 3, y + staff_space * 0.9, staff_space * 3.2)
        return x, y

    x = _draw_accidental(page, font_name, event.accidental, event.pitch.alter, x, y, staff_space)
    _draw_ledger_lines(page, position.x, y, staff_top, staff_space, cfg.notehead_width_px * 0.75)
    hollow = kind in {"whole", "half", "breve", "long", "maxima"}
    note_rect = _rect(
        position.x - cfg.notehead_width_px / 2,
        y - cfg.notehead_height_px / 2,
        position.x + cfg.notehead_width_px / 2,
        y + cfg.notehead_height_px / 2,
    )
    page.draw_oval(
        note_rect,
        color=(0.02, 0.02, 0.02),
        fill=None if hollow else (0.02, 0.02, 0.02),
        width=1.2,
    )
    if event.dots:
        dot_x = note_rect.x1 + note_rect.width + 5
        dot_y = y - staff_space * 0.12
        for dot in range(event.dots):
            page.draw_circle(_point(dot_x + dot * 5, dot_y), 1.3 * PX_TO_PT, color=None,
                             fill=(0.02, 0.02, 0.02))
    if kind in {"breve", "long", "maxima"}:
        for side in (-1, 1):
            x_bar = position.x + side * (cfg.notehead_width_px * 0.58)
            page.draw_line(_point(x_bar, y - staff_space * 0.55),
                           _point(x_bar, y + staff_space * 0.55),
                           color=(0.02, 0.02, 0.02), width=1.0)
    stem_up = y >= staff_top + staff_space * 4
    stem_x = note_rect.x1 + 1.2 if stem_up else note_rect.x2 - 1.2
    stem_end = beam_stem_override if beam_stem_override is not None else (
        y - cfg.stem_length_staff_spaces * staff_space
        if stem_up else y + cfg.stem_length_staff_spaces * staff_space
    )
    if kind not in {"whole", "breve", "long", "maxima"}:
        page.draw_line(_point(stem_x, y), _point(stem_x, stem_end),
                       color=(0.02, 0.02, 0.02), width=1.15)
        if flags:
            glyph = _GLYPHS[f"flag-{(8, 16, 32, 64)[flags-1]}-{'up' if stem_up else 'down'}"]
            _draw_glyph(page, font_name, glyph, stem_x - (0 if stem_up else 2),
                        stem_end + (0 if stem_up else staff_space * 2),
                        staff_space * 3.2)
    if event.articulations:
        glyph_y = y - staff_space * 1.3 if stem_up else y + staff_space * 1.3
        for articulation in event.articulations:
            if articulation in {"staccato", "staccatissimo"}:
                radius = 1.3 if articulation == "staccato" else 2.0
                page.draw_circle(_point(position.x, glyph_y), radius * PX_TO_PT,
                                 color=None, fill=(0.02, 0.02, 0.02))
                glyph_y -= staff_space * 0.55
            elif articulation == "tenuto" or articulation == "detached-legato":
                page.draw_line(_point(position.x - 5, glyph_y),
                               _point(position.x + 5, glyph_y), width=0.8)
                glyph_y -= staff_space * 0.55
            elif articulation in {"accent", "strong-accent"}:
                offset = 5 if articulation == "accent" else 8
                page.draw_line(_point(position.x - offset, glyph_y - 3),
                               _point(position.x + offset, glyph_y), width=0.9)
                page.draw_line(_point(position.x + offset, glyph_y),
                               _point(position.x - offset, glyph_y + 3), width=0.9)
                glyph_y -= staff_space * 0.65
    return stem_x, stem_end


def _draw_tie_or_slur(page, start: EventPosition, end: EventPosition, *, below: bool) -> None:
    if start.page_index != end.page_index or start.system_id != end.system_id:
        raise EngravingError("Tie/slur crosses a system or page; cross-system curve routing requires review.")
    if end.x <= start.x:
        raise EngravingError("Tie/slur endpoints are not in left-to-right musical order.")
    direction = 1 if below else -1
    span = end.x - start.x
    y = max(start.y, end.y) + direction * 14
    p1 = _point(start.x + 7, y)
    p2 = _point(start.x + span * 0.25, y + direction * min(16, span * 0.08))
    p3 = _point(start.x + span * 0.75, y + direction * min(16, span * 0.08))
    p4 = _point(end.x - 7, y)
    page.draw_bezier(p1, p2, p3, p4, color=(0.03, 0.03, 0.03), width=0.9)


def _event_map(plan: ScoreLayoutPlan) -> dict[str, EventPosition]:
    return {item.event_id: item for item in plan.events}


def _draw_system(page, score: ScoreDocument, plan: ScoreLayoutPlan, system,
                 cfg: EngravingConfig, bravura_name: str, lyric_name: str) -> None:
    positions = _event_map(plan)
    measure_positions = [item for item in plan.measures if item.system_id == system.system_id]
    staff_tops = dict(system.staff_tops)
    staff_space = cfg.layout.staff_space_px
    for staff, top in sorted(staff_tops.items()):
        _draw_staff(
            page, top, cfg.layout.margin_left_px,
            cfg.layout.page_width_px - cfg.layout.margin_right_px, staff_space,
        )
        clef = score.clefs.get(staff)
        if clef is None:
            raise EngravingError(f"Staff {staff} has no clef.")
        glyph = {
            ClefSign.G: _GLYPHS["treble-clef"],
            ClefSign.F: _GLYPHS["bass-clef"],
            ClefSign.C: _GLYPHS["c-clef"],
        }.get(clef.sign)
        if glyph is None:
            raise EngravingError(f"Unsupported clef {clef.sign.value}.")
        _draw_glyph(page, bravura_name, glyph, cfg.layout.margin_left_px - 12,
                    top + staff_space * 5.2, staff_space * 7.0)
        staff_measures = [item for item in measure_positions]
        first_measure_pos = next(
            item for item in measure_positions
            if staff in {
                event.staff for measure in score.measures if measure.measure_id == item.measure_id
                for event in measure.events
            }
        ) if any(
            staff in {event.staff for event in measure.events}
            for measure in score.measures if measure.measure_id in system.measure_ids
        ) else None
        if first_measure_pos is not None:
            first_measure = next(
                measure for measure in score.measures
                if measure.measure_id == first_measure_pos.measure_id
            )
            key_x = cfg.layout.margin_left_px + 52
            if first_measure_pos.key_signature is not None:
                key_x = _draw_key_signature(
                    page, bravura_name, first_measure_pos.key_signature.fifths,
                    key_x, top, staff_space, clef.sign,
                )
            if first_measure_pos.time_signature is not None:
                if first_measure_pos.time_signature.symbol not in {None, "common", "cut"}:
                    raise EngravingError(
                        f"Unsupported time-signature display symbol: {first_measure_pos.time_signature.symbol}"
                    )
                if first_measure_pos.time_signature.symbol in {"common", "cut"}:
                    time_glyph = "\\ue08b" if first_measure_pos.time_signature.symbol == "cut" else "\\ue08a"
                    _draw_glyph(page, bravura_name, time_glyph, key_x + 4,
                                top + staff_space * 5.4, staff_space * 4.5)
                else:
                    numerator = str(first_measure_pos.time_signature.numerator)
                    denominator = str(first_measure_pos.time_signature.denominator)
                    page.insert_text(_point(key_x + 8, top + staff_space * 3.3), numerator,
                                     fontsize=staff_space * 2.8 * PX_TO_PT, fontname="helv")
                    page.insert_text(_point(key_x + 8, top + staff_space * 6.0), denominator,
                                     fontsize=staff_space * 2.8 * PX_TO_PT, fontname="helv")

    # Draw source barlines, repeats and endings; no measure boundary is invented.
    for measure_index, measure_position in enumerate(measure_positions):
        measure = next(item for item in score.measures if item.measure_id == measure_position.measure_id)
        for staff, top in staff_tops.items():
            right_x = measure_position.x + measure_position.width
            _draw_barline(page, measure.right_barline, right_x, top, staff_space)
            if measure.left_barline is not BarlineStyle.REGULAR or measure.repeat_forward:
                _draw_barline(page, measure.left_barline, measure_position.x, top, staff_space)
            if measure.repeat_forward:
                for dot_y in (top + staff_space * 3, top + staff_space * 5):
                    page.draw_circle(_point(measure_position.x + 9, dot_y), 1.3 * PX_TO_PT,
                                     color=None, fill=(0.02, 0.02, 0.02))
            if measure.repeat_backward:
                for dot_y in (top + staff_space * 3, top + staff_space * 5):
                    page.draw_circle(_point(right_x - 9, dot_y), 1.3 * PX_TO_PT,
                                     color=None, fill=(0.02, 0.02, 0.02))
            for ending in measure.endings:
                bracket_y = top - 18
                x1 = measure_position.x + 5 if ending.location == "left" else right_x - 90
                x2 = right_x - 5 if ending.location == "left" else right_x - 5
                page.draw_line(_point(x1, bracket_y), _point(x2, bracket_y), width=0.75)
                page.draw_line(_point(x1, bracket_y), _point(x1, bracket_y + 10), width=0.75)
                page.insert_text(_point(x1 + 2, bracket_y - 2), ending.number,
                                 fontsize=8, fontname="helv")
        # Keep pickup/implicit measures visually labelled by their original number.
        page.insert_text(
            _point(measure_position.x + 4, system.page_top_y + 16),
            measure.source_number,
            fontsize=8.5,
            fontname="helv",
            color=(0.25, 0.25, 0.25),
        )
    for previous, current in zip(measure_positions, measure_positions[1:]):
        if current.key_signature != previous.key_signature or current.time_signature != previous.time_signature:
            raise EngravingError(
                "Mid-system key/time signature changes require a system break; "
                "automatic reflow is not yet implemented."
            )

    note_stems: dict[str, tuple[float, float]] = {}
    events_by_id = {
        event.event_id: event for measure in score.measures for event in measure.events
    }
    measures_by_event_id = {
        event.event_id: measure for measure in score.measures for event in measure.events
    }
    for position in (item for item in plan.events if item.system_id == system.system_id):
        event = events_by_id[position.event_id]
        staff_top = staff_tops[event.staff]
        note_stems[event.event_id] = _draw_note(
            page, bravura_name, score, measures_by_event_id[position.event_id], event, position, staff_top, cfg
        )

    for measure_position in measure_positions:
        measure = next(item for item in score.measures if item.measure_id == measure_position.measure_id)
        for beam in measure.beams:
            if any(event_id not in note_stems for event_id in beam.event_ids):
                raise EngravingError(f"Beam {beam.group_id} references an event outside its system.")
            if len(beam.event_ids) == 1:
                event_id = beam.event_ids[0]
                position = positions[event_id]
                stem_x, stem_y = note_stems[event_id]
                state = beam.states[0] if beam.states else "forward hook"
                direction = 1 if state == "forward hook" else -1
                page.draw_line(
                    _point(stem_x, stem_y),
                    _point(stem_x + direction * 20, stem_y + 8),
                    color=(0.02, 0.02, 0.02), width=2.2 * PX_TO_PT,
                )
                continue
            for previous_id, next_id in zip(beam.event_ids, beam.event_ids[1:]):
                start_stem = note_stems[previous_id]
                end_stem = note_stems[next_id]
                for level in range(beam.level):
                    offset = level * 5.0
                    page.draw_line(
                        _point(start_stem[0], start_stem[1] + offset),
                        _point(end_stem[0], end_stem[1] + offset),
                        color=(0.02, 0.02, 0.02), width=3.0 * PX_TO_PT,
                    )
        for tuplet in measure.tuplets:
            if any(event_id not in positions for event_id in tuplet.event_ids):
                raise EngravingError(f"Tuplet {tuplet.group_id} crosses a system boundary.")
            selected = [positions[event_id] for event_id in tuplet.event_ids]
            x1 = min(item.x for item in selected) - 8
            x2 = max(item.x for item in selected) + 8
            y = min(item.y for item in selected) - cfg.layout.staff_space_px * 3.8
            if x2 <= x1:
                raise EngravingError(f"Tuplet {tuplet.group_id} has invalid geometry.")
            page.draw_line(_point(x1, y), _point(x2, y), width=0.65)
            page.draw_line(_point(x1, y), _point(x1, y + 5), width=0.65)
            page.draw_line(_point(x2, y), _point(x2, y + 5), width=0.65)
            label = f"{tuplet.actual_notes}:{tuplet.normal_notes}"
            text_width = pymupdf.get_text_length(label, fontname="helv", fontsize=8)
            page.draw_rect(
                pymupdf.Rect((x1 + x2) / 2 * PX_TO_PT - text_width / 2 - 2,
                             (y - 9) * PX_TO_PT,
                             (x1 + x2) / 2 * PX_TO_PT + text_width / 2 + 2,
                             (y + 1) * PX_TO_PT),
                color=None, fill=(1, 1, 1), overlay=True,
            )
            page.insert_text(_point((x1 + x2) / 2 - text_width / (2 * PX_TO_PT), y - 1),
                             label, fontsize=8, fontname="helv")
        for chord in measure.chords:
            chord_pos = next((item for item in plan.chords if item.symbol_id == chord.symbol_id), None)
            if chord_pos is not None:
                page.insert_text(
                    _point(chord_pos.x - 10, chord_pos.y + 8),
                    chord.text,
                    fontsize=11,
                    fontname="helv",
                )

    for placement in (item for item in plan.lyrics if item.system_id == system.system_id):
        page.insert_text(
            _point(placement.x, placement.baseline_y),
            placement.text,
            fontsize=cfg.lyric_font_size_px * PX_TO_PT,
            fontname=lyric_name,
        )
    for separator in (item for item in plan.verse_separators if item.system_id == system.system_id):
        page.draw_line(
            _point(separator.x_start, separator.y),
            _point(separator.x_end, separator.y),
            color=(0.78, 0.78, 0.78),
            width=0.45,
        )
    for extender in (item for item in plan.lyric_extenders if item.system_id == system.system_id):
        start = positions[extender.start_event_id]
        end = positions[extender.end_event_id]
        if end.x > start.x:
            page.draw_line(
                _point(start.x + 4, start.y + staff_space * 8 + 18),
                _point(end.x - 4, end.y + staff_space * 8 + 18),
                color=(0.02, 0.02, 0.02), width=0.6,
            )




def _draw_curve_segment(page, x1_px: float, y1_px: float, x2_px: float, y2_px: float,
                        *, below: bool) -> None:
    if x2_px - x1_px < 8:
        return
    direction = 1 if below else -1
    span = x2_px - x1_px
    lift = min(16.0, max(5.0, span * 0.07))
    p1 = _point(x1_px, y1_px)
    p2 = _point(x1_px + span * 0.3, y1_px + direction * lift)
    p3 = _point(x1_px + span * 0.7, y2_px + direction * lift)
    p4 = _point(x2_px, y2_px)
    page.draw_bezier(p1, p2, p3, p4, color=(0.03, 0.03, 0.03), width=0.9)


def _route_curve(
    start: EventPosition,
    end: EventPosition,
    *,
    plan: ScoreLayoutPlan,
    document,
    below: bool,
) -> None:
    systems = {item.system_id: item for item in plan.systems}
    start_system = systems[start.system_id]
    end_system = systems[end.system_id]
    if start.system_id == end.system_id:
        if start.page_index != end.page_index:
            raise EngravingError("A system cannot span PDF pages.")
        _draw_tie_or_slur(document.load_page(start.page_index), start, end, below=below)
        return

    start_measures = [item for item in plan.measures if item.system_id == start.system_id]
    end_measures = [item for item in plan.measures if item.system_id == end.system_id]
    if not start_measures or not end_measures:
        raise EngravingError("Cross-system tie/slur has no measure boundary geometry.")
    right_edge = max(item.x + item.width for item in start_measures) - 8
    left_edge = min(item.x for item in end_measures) + 8
    if right_edge <= start.x or end.x <= left_edge:
        raise EngravingError("Cross-system tie/slur endpoint geometry is invalid.")
    _draw_curve_segment(
        document.load_page(start.page_index), start.x + 6, start.y + (8 if below else -8),
        right_edge, start.y + (8 if below else -8), below=below,
    )
    _draw_curve_segment(
        document.load_page(end.page_index), left_edge, end.y + (8 if below else -8),
        end.x - 6, end.y + (8 if below else -8), below=below,
    )


def _draw_all_slurs_and_ties(
    score: ScoreDocument,
    plan: ScoreLayoutPlan,
    document,
) -> None:
    positions = {item.event_id: item for item in plan.events}
    all_slurs = list(score.slurs)
    for measure in score.measures:
        all_slurs.extend(measure.slurs)
    for slur in all_slurs:
        start = positions.get(slur.start_event_id)
        end = positions.get(slur.end_event_id)
        if start is None or end is None:
            raise EngravingError(f"Slur {slur.slur_id} has no layout endpoint.")
        _route_curve(start, end, plan=plan, document=document, below=True)

    ordered = []
    for measure_index, measure in enumerate(score.measures):
        for event_index, event in enumerate(measure.events):
            ordered.append((measure_index, event.onset, event_index, event))
    ordered.sort(key=lambda item: (item[0], item[1], item[2]))
    pending: dict[tuple[int, str, object], list[str]] = {}
    for _measure_index, _onset, _event_index, event in ordered:
        key = (event.staff, event.voice, event.pitch)
        if event.tie_stop:
            starts = pending.get(key, [])
            if starts:
                start_id = starts.pop(0)
                if not starts:
                    pending.pop(key, None)
                start = positions.get(start_id)
                end = positions.get(event.event_id)
                if start is None or end is None:
                    raise EngravingError("Tie has no layout endpoint.")
                _route_curve(start, end, plan=plan, document=document, below=True)
        if event.tie_start:
            pending.setdefault(key, []).append(event.event_id)


def render_score_pdf(
    score: ScoreDocument,
    *,
    config: EngravingConfig | None = None,
) -> EngravingArtifact:
    """Engrave a canonical score to a vector 16:9 PDF and report its gate status.

    PASS scores are release-eligible by the current validator profile.
    REVIEW scores may be inspected as watermarked previews only. FAIL scores
    and unsupported notation never produce an output PDF.
    """
    cfg = config or EngravingConfig()
    source_hash_before = _semantic_hash(score)
    validation: ScoreValidationReport = validate_score(score)
    if validation.status == "FAIL":
        issues = [asdict(issue) for issue in validation.issues]
        raise EngravingError(
            "Canonical music validation failed; no PDF was produced: " +
            "; ".join(issue["code"] for issue in issues)
        )
    _check_supported_score(score)
    try:
        layout_control = build_layout_plan(score, config=cfg.layout)
        plan = layout_control.plan
        bravura_bytes = load_default_font_bytes()
        lyric_font = __import__("PIL.ImageFont", fromlist=["ImageFont"]).truetype(
            cfg.lyric_font_path, cfg.lyric_font_size_px
        )
        lyric_font_path = Path(lyric_font.path).resolve()
        lyric_font_bytes = lyric_font_path.read_bytes()
        lyric_name = "ScoreFlowLyrics"
    except (FontAssetError, OSError, ValueError, ScoreLayoutError) as exc:
        raise EngravingError(f"Score layout/font preflight failed: {exc}") from exc

    document = pymupdf.open()
    try:
        # Create the complete page tree first. PyMuPDF invalidates Page handles
        # when the document page tree changes, so no old handle is kept across
        # new_page() calls.
        for _page_index in range(plan.page_count):
            document.new_page(width=PAGE_WIDTH_PT, height=PAGE_HEIGHT_PT)
        for page_index in range(plan.page_count):
            page = document.load_page(page_index)
            page.insert_font(fontname="BravuraScore", fontbuffer=bravura_bytes)
            page.insert_font(fontname=lyric_name, fontbuffer=lyric_font_bytes)
            for system in (item for item in plan.systems if item.page_index == page_index):
                _draw_system(page, score, plan, system, cfg, "BravuraScore", lyric_name)
        _draw_all_slurs_and_ties(score, plan, document)
        if validation.status == "REVIEW" and cfg.show_review_watermark:
            for page_index in range(plan.page_count):
                page = document.load_page(page_index)
                page.insert_text(
                    pymupdf.Point(20, PAGE_HEIGHT_PT - 18),
                    "REVIEW PREVIEW — NOT RELEASE READY",
                    fontsize=9,
                    fontname="helv",
                    color=(0.68, 0.08, 0.08),
                )
        metadata = {
            "title": score.title or "ScoreFlow Engraving",
            "author": score.composer or "ScoreFlow",
            "subject": "Python-native 16:9 vector score engraving",
            "keywords": "ScoreFlow, MusicXML, vector PDF, review-first",
        }
        document.set_metadata(metadata)
        pdf_bytes = document.tobytes(garbage=4, deflate=True)
    except Exception as exc:
        if isinstance(exc, EngravingError):
            raise
        raise EngravingError(f"Python-native vector renderer failed: {exc}") from exc
    finally:
        document.close()

    source_hash_after = _semantic_hash(score)
    if source_hash_after != source_hash_before:
        raise EngravingError("Score semantic hash changed during layout/render; output is rejected.")
    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as check:
            if check.page_count != plan.page_count:
                raise EngravingError("Rendered PDF page count does not match the layout plan.")
            for page in check:
                ratio = page.rect.width / page.rect.height
                if abs(ratio - 16 / 9) > 0.002:
                    raise EngravingError("Rendered PDF contains a non-16:9 page.")
            preview = check[0].get_pixmap(matrix=pymupdf.Matrix(0.5, 0.5), alpha=False).tobytes("png")
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        if isinstance(exc, EngravingError):
            raise
        raise EngravingError(f"Rendered PDF failed structural verification: {exc}") from exc

    report = {
        "status": validation.status,
        "release_ready": validation.status == "PASS",
        "preview_only": validation.status != "PASS",
        "validation_issues": [asdict(issue) for issue in validation.issues],
        "renderer": "ScoreFlow Python-native vector engraver",
        "renderer_backend": "PyMuPDF drawing primitives + embedded Bravura SMuFL",
        "page_count": plan.page_count,
        "page_size_px": [plan.page_width_px, plan.page_height_px],
        "page_ratio": "16:9",
        "measure_count": len(score.measures),
        "event_count": sum(len(measure.events) for measure in score.measures),
        "pitched_note_count": sum(1 for measure in score.measures for event in measure.events if not event.is_rest),
        "rest_count": sum(1 for measure in score.measures for event in measure.events if event.is_rest),
        "lyric_placement_count": len(plan.lyrics),
        "lyric_verses": sorted({item.verse_number for item in plan.lyrics}),
        "text_first_verse_line_count": sum(len(item.layout.lines) for item in plan.text_first_layouts),
        "text_first_verse_lanes_complete": all(
            item.layout.text_complete for item in plan.text_first_layouts
        ),
        "verse_separator_count": len(plan.verse_separators),
        "verse_separator_gap_px": cfg.layout.lyric.separator_gap_px,
        "system_count": len(plan.systems),
        "systems_per_page": [
            sum(1 for item in plan.systems if item.page_index == page_index)
            for page_index in range(plan.page_count)
        ],
        "source_event_ids": list(plan.source_event_ids),
        "source_semantic_sha256_before": source_hash_before,
        "source_semantic_sha256_after": source_hash_after,
        "semantic_hash_preserved": source_hash_before == source_hash_after,
        "layout_status": layout_control.status,
        "layout_authority": layout_control.authority,
        "layout_warnings": list(layout_control.warnings),
        "warnings": list(plan.warnings),
    }
    return EngravingArtifact(pdf_bytes=pdf_bytes, preview_png=preview, report=report)
