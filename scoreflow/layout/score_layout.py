"""Deterministic 16:9 layout planning for canonical ScoreDocument data.

Measure, event, pitch, duration and lyric content are immutable inputs. This
module creates geometry only; it never adds, removes, reorders or edits events.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Iterable

from PIL import ImageFont

from scoreflow.domain.models import ClefSign, ScoreDocument
from .anchored import (
    AnchoredLyricPlacement,
    AnchoredLyricToken,
    AnchoredVerseLayout,
    layout_anchored_verse_text,
)
from .text_first import (
    LyricToken, TextFirstLayoutConfig, TextLayoutOverflow, TextLineInput,
    VerseTextLayout, layout_verse_text, notes_phase_ready,
)


class ScoreLayoutError(ValueError):
    """Canonical score cannot be laid out without guessing or losing semantics."""


@dataclass(frozen=True, slots=True)
class ScoreLayoutConfig:
    page_width_px: int = 1920
    page_height_px: int = 1080
    margin_left_px: float = 88.0
    margin_right_px: float = 88.0
    margin_top_px: float = 70.0
    margin_bottom_px: float = 58.0
    staff_space_px: float = 12.0
    staff_gap_px: float = 22.0
    measure_gap_px: float = 22.0
    measures_per_system: int = 2
    system_gap_px: float = 18.0
    note_edge_inset_px: float = 46.0
    first_measure_inset_px: float = 270.0
    lyric_row_gap_px: float = 36.0
    lyric_first_baseline_gap_px: float = 38.0
    lyric: TextFirstLayoutConfig = TextFirstLayoutConfig()

    def __post_init__(self) -> None:
        if self.page_width_px < 640 or self.page_height_px < 360:
            raise ValueError("Widescreen page dimensions are too small")
        if abs(self.page_width_px / self.page_height_px - 16 / 9) > 1e-6:
            raise ValueError("Score layout page must be 16:9")
        if self.measures_per_system < 1 or self.staff_space_px <= 0:
            raise ValueError("Measure and staff geometry must be positive")
        if self.margin_left_px < 0 or self.margin_right_px < 0:
            raise ValueError("Page margins must be non-negative")
        if self.margin_left_px + self.margin_right_px >= self.page_width_px:
            raise ValueError("Horizontal margins leave no score area")
        if self.margin_top_px + self.margin_bottom_px >= self.page_height_px:
            raise ValueError("Vertical margins leave no score area")


@dataclass(frozen=True, slots=True)
class EventPosition:
    event_id: str
    measure_id: str
    page_index: int
    system_id: str
    staff: int
    x: float
    y: float
    onset: Fraction
    duration: Fraction
    is_rest: bool


@dataclass(frozen=True, slots=True)
class MeasurePosition:
    measure_id: str
    page_index: int
    system_id: str
    x: float
    width: float
    top_y: float
    time_signature: object | None
    key_signature: object | None


@dataclass(frozen=True, slots=True)
class ChordPosition:
    symbol_id: str
    text: str
    anchor_event_id: str
    page_index: int
    system_id: str
    x: float
    y: float


@dataclass(frozen=True, slots=True)
class LyricExtenderPosition:
    span_id: str
    verse_number: int
    start_event_id: str
    end_event_id: str
    page_index: int
    system_id: str


@dataclass(frozen=True, slots=True)
class StaffVerseTextLayout:
    staff_index: int
    verse_number: int
    layout: VerseTextLayout


@dataclass(frozen=True, slots=True)
class VerseSeparatorPosition:
    staff_index: int
    verse_number: int
    page_index: int
    system_id: str
    x_start: float
    x_end: float
    y: float
    gap_px: float


@dataclass(frozen=True, slots=True)
class SystemLayout:
    system_id: str
    page_index: int
    page_top_y: float
    height_px: float
    staff_tops: tuple[tuple[int, float], ...]
    measure_ids: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ScoreLayoutPlan:
    page_width_px: int
    page_height_px: int
    page_count: int
    systems: tuple[SystemLayout, ...]
    measures: tuple[MeasurePosition, ...]
    events: tuple[EventPosition, ...]
    chords: tuple[ChordPosition, ...]
    lyrics: tuple[AnchoredLyricPlacement, ...]
    lyric_layouts: tuple[AnchoredVerseLayout, ...]
    text_first_layouts: tuple[StaffVerseTextLayout, ...]
    verse_separators: tuple[VerseSeparatorPosition, ...]
    lyric_extenders: tuple[LyricExtenderPosition, ...]
    source_event_ids: tuple[str, ...]
    warnings: tuple[str, ...] = ()


def _measure_groups(score: ScoreDocument, config: ScoreLayoutConfig) -> list[tuple[str, ...]]:
    measure_ids = tuple(item.measure_id for item in score.measures)
    if not measure_ids:
        raise ScoreLayoutError("Score has no measures to engrave")
    if score.systems:
        groups: list[tuple[str, ...]] = []
        used: set[str] = set()
        for system in sorted(score.systems, key=lambda item: (item.source_page, item.source_order)):
            if not system.measure_ids:
                raise ScoreLayoutError(f"Source system {system.system_id} has no measures")
            for measure_id in system.measure_ids:
                if measure_id not in measure_ids or measure_id in used:
                    raise ScoreLayoutError("Source system mapping is missing or duplicates a measure")
                used.add(measure_id)
            groups.append(system.measure_ids)
        if used != set(measure_ids):
            raise ScoreLayoutError("Source systems do not cover every score measure; layout refuses to guess")
        return groups
    return [
        measure_ids[index:index + config.measures_per_system]
        for index in range(0, len(measure_ids), config.measures_per_system)
    ]


def _pitch_staff_position(score: ScoreDocument, staff: int, pitch) -> int:
    clef = score.clefs.get(staff)
    if clef is None:
        raise ScoreLayoutError(f"Staff {staff} has no confirmed clef; layout cannot infer note placement")
    if clef.sign is ClefSign.G:
        reference_step, reference_octave = "G", 4
    elif clef.sign is ClefSign.F:
        reference_step, reference_octave = "F", 3
    elif clef.sign is ClefSign.C:
        reference_step, reference_octave = "C", 4
    else:
        raise ScoreLayoutError(f"Clef {clef.sign.value} is not supported by pitched-note engraving")
    step_index = {"C": 0, "D": 1, "E": 2, "F": 3, "G": 4, "A": 5, "B": 6}
    value = pitch.octave * 7 + step_index[pitch.step]
    reference = reference_octave * 7 + step_index[reference_step]
    return value - reference + (clef.octave_change * 7)


def _lyric_items(score: ScoreDocument, measure_ids: set[str]):
    event_to_measure = {
        event.event_id: measure.measure_id
        for measure in score.measures
        for event in measure.events
    }
    measure_order = {
        measure.measure_id: index
        for index, measure in enumerate(score.measures)
    }
    for measure in score.measures:
        if measure.measure_id not in measure_ids:
            continue
        for event_index, event in enumerate(measure.events):
            for lyric_index, lyric in enumerate(event.lyrics):
                yield {
                    "text": lyric.text,
                    "verse": lyric.verse_number,
                    "staff": event.staff,
                    "event_id": event.event_id,
                    "order": (measure_order[measure.measure_id], event.onset, event_index, lyric_index),
                    "syllabic": lyric.syllabic,
                    "extender": lyric.extender,
                    "span_id": None,
                }
    for span in score.lyric_spans:
        if not span.event_ids:
            continue
        first_event_id = span.event_ids[0]
        if event_to_measure.get(first_event_id) not in measure_ids:
            continue
        first_event = next(
            event for measure in score.measures for event in measure.events
            if event.event_id == first_event_id
        )
        first_measure = next(
            measure for measure in score.measures if measure.measure_id == event_to_measure[first_event_id]
        )
        yield {
            "text": span.text,
            "verse": span.verse_number,
            "staff": first_event.staff,
            "event_id": first_event_id,
            "order": (measure_order[first_measure.measure_id], first_event.onset, 0, 1000),
            "syllabic": span.syllabic,
            "extender": "start",
            "span_id": span.span_id,
            "span_event_ids": span.event_ids,
        }


def _content_aware_measure_widths(
    score: ScoreDocument,
    measure_ids: tuple[str, ...],
    config: ScoreLayoutConfig,
) -> tuple[float, ...]:
    """Allocate system width from anchored lyric/chord geometry, without moving anchors.

    The minimum width for each measure is derived from the actual text metrics and
    rational onset distances between consecutive anchored tokens in each lyric lane.
    Remaining horizontal space is distributed proportionally to those minima.
    """
    if not measure_ids:
        return ()
    measure_by_id = {item.measure_id: item for item in score.measures}
    event_lookup = {
        event.event_id: (measure, event)
        for measure in score.measures
        for event in measure.events
    }
    lyric_font = ImageFont.truetype(config.lyric.font_path, config.lyric.font_size_px)
    chord_font = ImageFont.truetype(config.lyric.font_path, 22)

    minima: dict[str, float] = {}
    for index, measure_id in enumerate(measure_ids):
        left_inset = (
            config.first_measure_inset_px if index == 0
            else config.note_edge_inset_px
        )
        minima[measure_id] = left_inset + config.note_edge_inset_px + 72.0

    # Resolve inherited meter so written onset distances use the true measure span.
    measure_span: dict[str, Fraction] = {}
    active_meter = None
    for measure in score.measures:
        if measure.time_signature is not None:
            active_meter = measure.time_signature
        event_end = max(
            (event.onset + event.duration.quarter_units for event in measure.events),
            default=Fraction(0),
        )
        meter_span = active_meter.quarter_units if active_meter is not None else Fraction(0)
        measure_span[measure.measure_id] = max(meter_span, event_end, Fraction(1))

    # Lyric lines are evaluated independently by staff and verse. A long word or
    # a short rhythmic gap therefore increases only the measures that need room.
    lanes: dict[tuple[int, int], list[dict]] = {}
    for item in _lyric_items(score, set(measure_ids)):
        lanes.setdefault((item["staff"], item["verse"]), []).append(item)

    for lane_items in lanes.values():
        lane_items.sort(key=lambda item: item["order"])
        for left_item, right_item in zip(lane_items, lane_items[1:]):
            left_ref = event_lookup.get(left_item["event_id"])
            right_ref = event_lookup.get(right_item["event_id"])
            if left_ref is None or right_ref is None:
                raise ScoreLayoutError("A lyric token references an unknown event.")
            left_measure, left_event = left_ref
            right_measure, right_event = right_ref
            if left_measure.measure_id != right_measure.measure_id:
                continue
            onset_gap = right_event.onset - left_event.onset
            if onset_gap <= 0:
                raise ScoreLayoutError(
                    f"Lyric tokens {left_item['text']!r} and {right_item['text']!r} "
                    "share or reverse a note anchor; explicit melisma/anchor review is required."
                )
            fraction = onset_gap / measure_span[left_measure.measure_id]
            required_anchor_gap = (
                float(lyric_font.getlength(left_item["text"])) / 2.0
                + config.lyric.word_gap_px
                + float(lyric_font.getlength(right_item["text"])) / 2.0
            )
            if fraction <= 0:
                raise ScoreLayoutError("Lyric anchor timing is not strictly increasing.")
            index = measure_ids.index(left_measure.measure_id)
            left_inset = (
                config.first_measure_inset_px if index == 0
                else config.note_edge_inset_px
            )
            needed = (
                left_inset + config.note_edge_inset_px
                + required_anchor_gap / float(fraction)
            )
            minima[left_measure.measure_id] = max(
                minima[left_measure.measure_id], needed
            )

    # Chord labels also occupy real horizontal space above the staff. Keep chord
    # identity unchanged; this pass only sizes the measure that contains them.
    for index, measure_id in enumerate(measure_ids):
        measure = measure_by_id[measure_id]
        anchored = []
        for chord in measure.chords:
            if chord.anchor_event_id is None or chord.anchor_event_id not in event_lookup:
                raise ScoreLayoutError(
                    f"Chord {chord.symbol_id} has no event anchor; width cannot be estimated safely."
                )
            _, event = event_lookup[chord.anchor_event_id]
            anchored.append((event.onset, chord.text))
        anchored.sort(key=lambda item: item[0])
        for (left_onset, left_text), (right_onset, right_text) in zip(anchored, anchored[1:]):
            onset_gap = right_onset - left_onset
            if onset_gap <= 0:
                raise ScoreLayoutError(
                    f"Chord labels in measure {measure_id} share an onset; explicit anchor review is required."
                )
            fraction = onset_gap / measure_span[measure_id]
            gap = (
                float(chord_font.getlength(left_text)) / 2.0
                + 12.0
                + float(chord_font.getlength(right_text)) / 2.0
            )
            left_inset = (
                config.first_measure_inset_px if index == 0
                else config.note_edge_inset_px
            )
            needed = left_inset + config.note_edge_inset_px + gap / float(fraction)
            minima[measure_id] = max(minima[measure_id], needed)

    available_width = config.page_width_px - config.margin_left_px - config.margin_right_px
    gap_total = config.measure_gap_px * (len(measure_ids) - 1)
    usable_width = available_width - gap_total
    required_width = sum(minima.values())
    if required_width > usable_width + 1e-6:
        details = ", ".join(
            f"{measure_id}: {minima[measure_id]:.0f}px"
            for measure_id in measure_ids
        )
        raise ScoreLayoutError(
            "Content-aware measure widths exceed the 2027 system width; "
            "split at a measure boundary or review the lyric/chord anchors. "
            f"Required {required_width:.0f}px, available {usable_width:.0f}px ({details})."
        )
    extra = max(0.0, usable_width - required_width)
    total_minimum = max(required_width, 1.0)
    extra_per_measure = extra / len(measure_ids)
    return tuple(minima[measure_id] + extra_per_measure for measure_id in measure_ids)


def layout_score(
    score: ScoreDocument,
    *,
    config: ScoreLayoutConfig | None = None,
) -> ScoreLayoutPlan:
    """Create paginated score geometry without changing canonical music.

    Measures retain source order. Events retain exact onset/duration. Text
    syllables are centred on their mapped note events and are never reassigned.
    A collision, missing clef, missing anchor or unsupported clef blocks layout.
    """
    cfg = config or ScoreLayoutConfig()
    if score.verse_lines:
        raise ScoreLayoutError(
            "Unanchored VerseTextLine content must be mapped to canonical note event IDs before engraving"
        )
    event_ids = tuple(event.event_id for measure in score.measures for event in measure.events)
    if not event_ids:
        raise ScoreLayoutError("Score contains no note/rest events")

    measure_by_id = {measure.measure_id: measure for measure in score.measures}
    groups = _measure_groups(score, cfg)
    staff_numbers = sorted({
        event.staff for measure in score.measures for event in measure.events
    } | set(score.clefs))
    if not staff_numbers:
        raise ScoreLayoutError("Score has no staff data")

    effective_meter: dict[str, object | None] = {}
    effective_key: dict[str, object | None] = {}
    current_meter = None
    current_key = None
    for source_measure in score.measures:
        if source_measure.time_signature is not None:
            current_meter = source_measure.time_signature
        if source_measure.key_signature is not None:
            current_key = source_measure.key_signature
        effective_meter[source_measure.measure_id] = current_meter
        effective_key[source_measure.measure_id] = current_key

    groups_data = []
    for system_index, measure_ids in enumerate(groups, start=1):
        system_id = next(
            (s.system_id for s in score.systems if tuple(s.measure_ids) == tuple(measure_ids)),
            f"system-{system_index}",
        )
        event_sequence: list[tuple[str, object, object]] = []
        lyric_rows = list(_lyric_items(score, set(measure_ids)))
        verse_counts = {
            staff: len({item["verse"] for item in lyric_rows if item["staff"] == staff})
            for staff in staff_numbers
        }
        staff_height = cfg.staff_space_px * 8
        # System height is derived from the staves and lyric lanes that actually
        # exist in this system. The 2027 reference deliberately uses variable
        # density (including five systems on a page); a large fixed minimum
        # would make that reference impossible to reproduce.
        system_height = 20.0 + sum(
            staff_height + cfg.staff_gap_px
            + verse_counts[staff] * cfg.lyric_row_gap_px
            for staff in staff_numbers
        )
        groups_data.append({
            "system_id": system_id,
            "measure_ids": tuple(measure_ids),
            "lyric_rows": lyric_rows,
            "height": system_height,
        })

    available_height = cfg.page_height_px - cfg.margin_top_px - cfg.margin_bottom_px
    placed_systems: list[dict] = []
    page_index = 0
    page_y = cfg.margin_top_px
    for group in groups_data:
        if group["height"] > available_height:
            raise ScoreLayoutError(
                f"System {group['system_id']} with {len(group['lyric_rows'])} lyric spans "
                "does not fit a widescreen page without shrinking."
            )
        if page_y + group["height"] > cfg.page_height_px - cfg.margin_bottom_px:
            page_index += 1
            page_y = cfg.margin_top_px
        placed_systems.append({**group, "page_index": page_index, "page_y": page_y})
        page_y += group["height"] + cfg.system_gap_px

    # Text-first phase: measure every complete verse line in every system
    # before event/note geometry is calculated. Notes are unlocked only when
    # all system text for that staff/verse has passed the fixed-size layout.
    text_first_layouts: list[StaffVerseTextLayout] = []
    lane_keys = sorted({
        (item["staff"], item["verse"])
        for system in placed_systems for item in system["lyric_rows"]
    })
    for staff_index, verse_number in lane_keys:
        text_lines: list[TextLineInput] = []
        for system_order, system in enumerate(placed_systems):
            row_items = [
                item for item in system["lyric_rows"]
                if item["staff"] == staff_index and item["verse"] == verse_number
            ]
            if not row_items:
                continue
            row_items.sort(key=lambda item: item["order"])
            tokens = tuple(
                LyricToken(
                    text=item["text"],
                    source_order=index,
                    syllabic=item["syllabic"],
                    extender=item.get("extender"),
                )
                for index, item in enumerate(row_items)
            )
            text_lines.append(TextLineInput(
                verse_number=verse_number,
                system_id=system["system_id"],
                source_order=system_order,
                top_y=system["page_y"] + cfg.margin_top_px,
                available_width_px=cfg.page_width_px - cfg.margin_left_px - cfg.margin_right_px,
                tokens=tokens,
                left_x=cfg.margin_left_px,
            ))
        if text_lines:
            try:
                text_layout = layout_verse_text(text_lines, config=cfg.lyric)
            except TextLayoutOverflow as exc:
                raise ScoreLayoutError(
                    f"Text-first phase blocked verse {verse_number}, staff {staff_index}: {exc}"
                ) from exc
            if not notes_phase_ready((text_layout,), verse_number=verse_number):
                raise ScoreLayoutError(
                    f"Verse {verse_number}, staff {staff_index} text is not complete; notes phase is blocked."
                )
            text_first_layouts.append(StaffVerseTextLayout(
                staff_index=staff_index,
                verse_number=verse_number,
                layout=text_layout,
            ))

    event_positions: list[EventPosition] = []
    measure_positions: list[MeasurePosition] = []
    chord_positions: list[ChordPosition] = []
    lyric_placements: list[AnchoredLyricPlacement] = []
    lyric_layouts: list[AnchoredVerseLayout] = []
    verse_separators: list[VerseSeparatorPosition] = []
    extenders: list[LyricExtenderPosition] = []
    system_layouts: list[SystemLayout] = []

    for system in placed_systems:
        system_id = system["system_id"]
        page_idx = system["page_index"]
        local_top = system["page_y"]
        measure_ids = system["measure_ids"]
        staff_tops = {}
        staff_cursor = local_top + 20.0
        for staff in staff_numbers:
            staff_tops[staff] = staff_cursor
            staff_verse_count = len({
                item["verse"] for item in system["lyric_rows"]
                if item["staff"] == staff
            })
            staff_cursor += (
                cfg.staff_space_px * 8
                + cfg.staff_gap_px
                + staff_verse_count * cfg.lyric_row_gap_px
            )
        available_width = cfg.page_width_px - cfg.margin_left_px - cfg.margin_right_px
        measure_widths = _content_aware_measure_widths(score, measure_ids, cfg)
        current_x = cfg.margin_left_px
        position_lookup: dict[str, EventPosition] = {}

        for measure_index, measure_id in enumerate(measure_ids):
            measure = measure_by_id[measure_id]
            measure_width = measure_widths[measure_index]
            inherited_time = effective_meter[measure_id]
            length = inherited_time.quarter_units if inherited_time else Fraction(0)
            event_end = max(
                (event.onset + event.duration.quarter_units for event in measure.events),
                default=Fraction(0),
            )
            length = max(length, event_end, Fraction(1))
            measure_positions.append(MeasurePosition(
                measure_id=measure_id,
                page_index=page_idx,
                system_id=system_id,
                x=current_x,
                width=measure_width,
                top_y=local_top,
                time_signature=effective_meter[measure_id],
                key_signature=effective_key[measure_id],
            ))
            left_inset = cfg.first_measure_inset_px if measure_id == measure_ids[0] else cfg.note_edge_inset_px
            usable = measure_width - left_inset - cfg.note_edge_inset_px
            for event in measure.events:
                relative = float(event.onset / length)
                x = current_x + left_inset + min(1.0, max(0.0, relative)) * usable
                reference_y = staff_tops[event.staff] + cfg.staff_space_px * 8
                if event.is_rest:
                    y = reference_y - cfg.staff_space_px * 2
                else:
                    steps = _pitch_staff_position(score, event.staff, event.pitch)
                    y = reference_y - steps * cfg.staff_space_px / 2
                placed = EventPosition(
                    event_id=event.event_id,
                    measure_id=measure_id,
                    page_index=page_idx,
                    system_id=system_id,
                    staff=event.staff,
                    x=x,
                    y=y,
                    onset=event.onset,
                    duration=event.duration.quarter_units,
                    is_rest=event.is_rest,
                )
                event_positions.append(placed)
                position_lookup[event.event_id] = placed
            for chord in measure.chords:
                if chord.anchor_event_id is None or chord.anchor_event_id not in position_lookup:
                    raise ScoreLayoutError(
                        f"Chord {chord.symbol_id} has no supported note anchor in system {system_id}"
                    )
                anchor = position_lookup[chord.anchor_event_id]
                chord_positions.append(ChordPosition(
                    symbol_id=chord.symbol_id,
                    text=chord.text,
                    anchor_event_id=chord.anchor_event_id,
                    page_index=page_idx,
                    system_id=system_id,
                    x=anchor.x,
                    y=staff_tops[anchor.staff] - 22,
                ))
            current_x += measure_width + cfg.measure_gap_px

        for staff in staff_numbers:
            top = staff_tops[staff]
            for verse in sorted({item["verse"] for item in system["lyric_rows"] if item["staff"] == staff}):
                row_items = [item for item in system["lyric_rows"] if item["staff"] == staff and item["verse"] == verse]
                row_items.sort(key=lambda item: item["order"])
                tokens = []
                for item in row_items:
                    anchor = position_lookup.get(item["event_id"])
                    if anchor is None:
                        raise ScoreLayoutError(
                            f"Lyric {item['text']!r} references event outside its assigned source system"
                        )
                    tokens.append(AnchoredLyricToken(
                        text=item["text"],
                        verse_number=item["verse"],
                        staff_index=staff,
                        system_id=system_id,
                        event_id=item["event_id"],
                        source_order=len(tokens),
                        anchor_x=anchor.x,
                        baseline_y=top + cfg.staff_space_px * 8
                            + cfg.lyric_first_baseline_gap_px
                            + (sorted({entry['verse'] for entry in system['lyric_rows'] if entry['staff'] == staff}).index(verse)
                               * cfg.lyric_row_gap_px),
                        syllabic=item["syllabic"],
                        extender=item.get("extender"),
                    ))
                if tokens:
                    try:
                        layout = layout_anchored_verse_text(
                            tokens,
                            left_bound_px=cfg.margin_left_px,
                            right_bound_px=cfg.page_width_px - cfg.margin_right_px,
                            config=cfg.lyric,
                        )
                    except TextLayoutOverflow as exc:
                        raise ScoreLayoutError(str(exc)) from exc
                    lyric_layouts.append(layout)
                    lyric_placements.extend(layout.placements)
                    if layout.placements:
                        last_text_baseline = max(item.baseline_y for item in layout.placements)
                        verse_separators.append(VerseSeparatorPosition(
                            staff_index=staff,
                            verse_number=verse,
                            page_index=page_idx,
                            system_id=system_id,
                            x_start=cfg.margin_left_px,
                            x_end=cfg.page_width_px - cfg.margin_right_px,
                            y=last_text_baseline + cfg.lyric.separator_gap_px,
                            gap_px=cfg.lyric.separator_gap_px,
                        ))
                    for item in row_items:
                        if item.get("span_id") is not None:
                            span_ids = item["span_event_ids"]
                            if len(span_ids) > 1:
                                if any(event_id not in position_lookup for event_id in span_ids):
                                    raise ScoreLayoutError(
                                        "A lyric extender crosses a system/page boundary; split the lyric span in a reviewed mapping."
                                    )
                                extenders.append(LyricExtenderPosition(
                                    span_id=item["span_id"],
                                    verse_number=item["verse"],
                                    start_event_id=span_ids[0],
                                    end_event_id=span_ids[-1],
                                    page_index=page_idx,
                                    system_id=system_id,
                                ))

        system_layouts.append(SystemLayout(
            system_id=system_id,
            page_index=page_idx,
            page_top_y=local_top,
            height_px=system["height"],
            staff_tops=tuple(sorted(staff_tops.items())),
            measure_ids=measure_ids,
        ))

    if len({item.event_id for item in event_positions}) != len(event_positions):
        raise ScoreLayoutError("Every canonical event must map to exactly one engraving position")
    return ScoreLayoutPlan(
        page_width_px=cfg.page_width_px,
        page_height_px=cfg.page_height_px,
        page_count=page_index + 1,
        systems=tuple(system_layouts),
        measures=tuple(measure_positions),
        events=tuple(event_positions),
        chords=tuple(chord_positions),
        lyrics=tuple(lyric_placements),
        lyric_layouts=tuple(lyric_layouts),
        text_first_layouts=tuple(text_first_layouts),
        verse_separators=tuple(verse_separators),
        lyric_extenders=tuple(extenders),
        source_event_ids=event_ids,
    )
