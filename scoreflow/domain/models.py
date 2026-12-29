"""Immutable canonical music data structures for ScoreFlow.

The model preserves source semantics. Recognition proposes objects; validation
checks their relationships; engraving consumes them without mutating them.
All musical durations and pitch alterations remain exact rational values.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from types import MappingProxyType
from typing import Mapping, Optional


class Accidental(str, Enum):
    DOUBLE_FLAT = "double-flat"
    FLAT = "flat"
    NATURAL = "natural"
    SHARP = "sharp"
    DOUBLE_SHARP = "double-sharp"


class ClefSign(str, Enum):
    G = "G"
    F = "F"
    C = "C"
    PERCUSSION = "percussion"
    TAB = "TAB"


class EndingType(str, Enum):
    START = "start"
    STOP = "stop"
    DISCONTINUE = "discontinue"


class BarlineStyle(str, Enum):
    REGULAR = "regular"
    DOTTED = "dotted"
    DASHED = "dashed"
    HEAVY = "heavy"
    LIGHT_LIGHT = "light-light"
    LIGHT_HEAVY = "light-heavy"
    HEAVY_LIGHT = "heavy-light"
    HEAVY_HEAVY = "heavy-heavy"
    NONE = "none"


def _nonempty(value: str, name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must not be empty")


def _fraction_data(value: Fraction) -> dict[str, int]:
    return {"numerator": value.numerator, "denominator": value.denominator}


@dataclass(frozen=True, slots=True)
class Pitch:
    step: str
    octave: int
    alter: Fraction = Fraction(0)

    def __post_init__(self) -> None:
        if self.step not in {"A", "B", "C", "D", "E", "F", "G"}:
            raise ValueError("Pitch step must be A through G")
        if not isinstance(self.octave, int) or self.octave < 0:
            raise ValueError("Pitch octave must be a non-negative integer")
        object.__setattr__(self, "alter", Fraction(self.alter))

    def to_dict(self) -> dict:
        return {"step": self.step, "octave": self.octave, "alter": _fraction_data(self.alter)}


@dataclass(frozen=True, slots=True)
class Duration:
    """Exact duration in quarter-note units; never rounded for layout."""

    quarter_units: Fraction

    def __post_init__(self) -> None:
        value = Fraction(self.quarter_units)
        if value <= 0:
            raise ValueError("A note or rest duration must be positive")
        object.__setattr__(self, "quarter_units", value)

    def to_dict(self) -> dict:
        return {"quarter_units": _fraction_data(self.quarter_units)}


@dataclass(frozen=True, slots=True)
class TimeSignature:
    numerator: int
    denominator: int
    symbol: Optional[str] = None

    def __post_init__(self) -> None:
        if self.numerator < 1 or self.denominator < 1:
            raise ValueError("Time signature values must be positive")
        if self.denominator & (self.denominator - 1):
            raise ValueError("Time signature denominator must be a power of two")

    @property
    def quarter_units(self) -> Fraction:
        return Fraction(self.numerator * 4, self.denominator)


@dataclass(frozen=True, slots=True)
class KeySignature:
    fifths: int
    mode: str = "major"

    def __post_init__(self) -> None:
        if not -7 <= self.fifths <= 7:
            raise ValueError("Key signature fifths must be between -7 and 7")
        if self.mode not in {"major", "minor", "none", "other"}:
            raise ValueError("Unsupported key signature mode")


@dataclass(frozen=True, slots=True)
class Clef:
    sign: ClefSign
    line: int
    octave_change: int = 0

    def __post_init__(self) -> None:
        object.__setattr__(self, "sign", ClefSign(self.sign))
        if self.line < 1 or self.line > 5:
            raise ValueError("Clef line must be between 1 and 5")
        if self.sign in {ClefSign.PERCUSSION, ClefSign.TAB} and self.octave_change != 0:
            raise ValueError("Percussion and TAB clefs cannot carry octave changes")


@dataclass(frozen=True, slots=True)
class LyricSyllable:
    text: str
    verse_number: int
    syllabic: str = "single"
    extender: Optional[str] = None
    source_confidence: Optional[float] = None

    def __post_init__(self) -> None:
        _nonempty(self.text, "Lyric syllable text")
        if self.verse_number < 1:
            raise ValueError("verse_number must be at least 1")
        if self.syllabic not in {"single", "begin", "middle", "end"}:
            raise ValueError("Unsupported syllabic value")
        if self.extender not in {None, "start", "continue", "stop"}:
            raise ValueError("Unsupported lyric extender")
        if self.source_confidence is not None and not 0 <= self.source_confidence <= 1:
            raise ValueError("source_confidence must be between 0 and 1")



@dataclass(frozen=True, slots=True)
class LyricSpan:
    """One lyric syllable explicitly anchored across one or more note events."""
    span_id: str
    text: str
    verse_number: int
    event_ids: tuple[str, ...]
    syllabic: str = "single"
    extender: Optional[str] = None
    source_confidence: Optional[float] = None

    def __post_init__(self) -> None:
        _nonempty(self.span_id, "span_id")
        _nonempty(self.text, "lyric span text")
        if self.verse_number < 1:
            raise ValueError("verse_number must be at least 1")
        if not self.event_ids or len(self.event_ids) != len(set(self.event_ids)):
            raise ValueError("A lyric span needs unique event IDs")
        if self.syllabic not in {"single", "begin", "middle", "end"}:
            raise ValueError("Unsupported syllabic value")
        if self.extender not in {None, "start", "continue", "stop"}:
            raise ValueError("Unsupported lyric extender")
        if self.source_confidence is not None and not 0 <= self.source_confidence <= 1:
            raise ValueError("source_confidence must be between 0 and 1")


@dataclass(frozen=True, slots=True)
class NoteEvent:
    event_id: str
    duration: Duration
    pitch: Optional[Pitch] = None
    is_rest: bool = False
    voice: str = "1"
    staff: int = 1
    tie_start: bool = False
    tie_stop: bool = False
    articulations: tuple[str, ...] = ()
    lyrics: tuple[LyricSyllable, ...] = ()
    accidental: Optional[Accidental] = None
    onset: Fraction = Fraction(0)
    notated_type: Optional[str] = None
    dots: int = 0
    chord_tone: bool = False
    measure_rest: bool = False

    def __post_init__(self) -> None:
        _nonempty(self.event_id, "event_id")
        _nonempty(self.voice, "voice")
        if self.accidental is not None:
            object.__setattr__(self, "accidental", Accidental(self.accidental))
        if self.is_rest and (self.pitch is not None or self.accidental is not None):
            raise ValueError("A rest cannot carry pitch or accidental data")
        if self.measure_rest and not self.is_rest:
            raise ValueError("measure_rest is valid only for a rest")
        if not self.is_rest and self.pitch is None:
            raise ValueError("A pitched event must carry a pitch")
        if self.staff < 1:
            raise ValueError("staff must be at least 1")
        onset = Fraction(self.onset)
        if onset < 0:
            raise ValueError("onset must be non-negative")
        object.__setattr__(self, "onset", onset)
        if self.notated_type is not None and self.notated_type not in {
            "maxima", "long", "breve", "whole", "half", "quarter", "eighth",
            "16th", "32nd", "64th", "128th", "256th", "512th", "1024th",
        }:
            raise ValueError("Unsupported notated note type")
        if self.dots < 0 or self.dots > 4:
            raise ValueError("dots must be between 0 and 4")
        if self.tie_start or self.tie_stop:
            if self.is_rest:
                raise ValueError("A rest cannot start or stop a tie")


@dataclass(frozen=True, slots=True)
class BeamGroup:
    group_id: str
    event_ids: tuple[str, ...]
    level: int = 1
    states: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.group_id, "group_id")
        if len(self.event_ids) < 1 or len(set(self.event_ids)) != len(self.event_ids):
            raise ValueError("A beam group needs unique event IDs")
        if self.level < 1:
            raise ValueError("Beam level must be at least 1")
        allowed = {"begin", "continue", "end", "forward hook", "backward hook"}
        if self.states and (len(self.states) != len(self.event_ids) or any(state not in allowed for state in self.states)):
            raise ValueError("Beam states must match event IDs and use MusicXML beam values")
        if len(self.event_ids) == 1 and (not self.states or self.states[0] not in {"forward hook", "backward hook"}):
            raise ValueError("A single-event beam must be a forward or backward hook")


@dataclass(frozen=True, slots=True)
class TupletGroup:
    group_id: str
    event_ids: tuple[str, ...]
    actual_notes: int
    normal_notes: int
    number: int = 1

    def __post_init__(self) -> None:
        _nonempty(self.group_id, "group_id")
        if len(self.event_ids) < 2 or len(set(self.event_ids)) != len(self.event_ids):
            raise ValueError("A tuplet needs at least two unique event IDs")
        if self.actual_notes < 1 or self.normal_notes < 1 or self.number < 1:
            raise ValueError("Tuplet ratio and number must be positive")


@dataclass(frozen=True, slots=True)
class Slur:
    slur_id: str
    start_event_id: str
    end_event_id: str
    number: int = 1

    def __post_init__(self) -> None:
        _nonempty(self.slur_id, "slur_id")
        _nonempty(self.start_event_id, "start_event_id")
        _nonempty(self.end_event_id, "end_event_id")
        if self.start_event_id == self.end_event_id or self.number < 1:
            raise ValueError("Slur endpoints and number are invalid")


@dataclass(frozen=True, slots=True)
class ChordSymbol:
    symbol_id: str
    text: str
    anchor_event_id: Optional[str] = None
    source_order: int = 0

    def __post_init__(self) -> None:
        _nonempty(self.symbol_id, "symbol_id")
        _nonempty(self.text, "chord text")
        if self.anchor_event_id is not None:
            _nonempty(self.anchor_event_id, "anchor_event_id")
        if self.source_order < 0:
            raise ValueError("source_order must be non-negative")


@dataclass(frozen=True, slots=True)
class EndingMark:
    number: str
    type: EndingType
    location: str = "right"

    def __post_init__(self) -> None:
        _nonempty(self.number, "ending number")
        object.__setattr__(self, "type", EndingType(self.type))
        if self.location not in {"left", "right"}:
            raise ValueError("Ending location must be left or right")


@dataclass(frozen=True, slots=True)
class Measure:
    measure_id: str
    source_number: str
    events: tuple[NoteEvent, ...]
    implicit: bool = False
    source_system_id: Optional[str] = None
    time_signature: Optional[TimeSignature] = None
    key_signature: Optional[KeySignature] = None
    left_barline: BarlineStyle = BarlineStyle.REGULAR
    right_barline: BarlineStyle = BarlineStyle.REGULAR
    beams: tuple[BeamGroup, ...] = ()
    tuplets: tuple[TupletGroup, ...] = ()
    slurs: tuple[Slur, ...] = ()
    chords: tuple[ChordSymbol, ...] = ()
    repeat_forward: bool = False
    repeat_backward: bool = False
    repeat_times: Optional[int] = None
    endings: tuple[EndingMark, ...] = ()

    def __post_init__(self) -> None:
        _nonempty(self.measure_id, "measure_id")
        object.__setattr__(self, "left_barline", BarlineStyle(self.left_barline))
        object.__setattr__(self, "right_barline", BarlineStyle(self.right_barline))
        if self.repeat_times is not None and self.repeat_times < 2:
            raise ValueError("repeat_times must be at least 2")
        event_ids = [event.event_id for event in self.events]
        if len(event_ids) != len(set(event_ids)):
            raise ValueError("event_id values must be unique within a measure")
        known = set(event_ids)
        event_map = {event.event_id: event for event in self.events}
        event_order = {event.event_id: index for index, event in enumerate(self.events)}
        for relation in (*self.beams, *self.tuplets):
            if not set(relation.event_ids).issubset(known):
                raise ValueError("Beam/tuplet references an event outside its measure")
            selected = [event_map[event_id] for event_id in relation.event_ids]
            if len({(event.voice, event.staff) for event in selected}) != 1:
                raise ValueError("Beam/tuplet events must belong to one voice and staff")
            if any(event.is_rest for event in selected):
                raise ValueError("Rests cannot be members of beam or tuplet groups")
            positions = [event_order[event_id] for event_id in relation.event_ids]
            if positions != sorted(positions):
                raise ValueError("Beam/tuplet event IDs must follow source order")
        for slur in self.slurs:
            if slur.start_event_id not in known or slur.end_event_id not in known:
                raise ValueError("Slur references an event outside its measure")
        for chord in self.chords:
            if chord.anchor_event_id is not None and chord.anchor_event_id not in known:
                raise ValueError("Chord anchor references an event outside its measure")


@dataclass(frozen=True, slots=True)
class VerseTextLine:
    verse_number: int
    system_id: str
    text: str
    source_order: int

    def __post_init__(self) -> None:
        if self.verse_number < 1:
            raise ValueError("verse_number must be at least 1")
        _nonempty(self.system_id, "system_id")
        _nonempty(self.text, "verse text")
        if self.source_order < 0:
            raise ValueError("source_order must be non-negative")


@dataclass(frozen=True, slots=True)
class StaffSystem:
    system_id: str
    measure_ids: tuple[str, ...]
    source_page: int
    source_order: int
    staff_count: int = 1

    def __post_init__(self) -> None:
        _nonempty(self.system_id, "system_id")
        if self.source_page < 1 or self.source_order < 0 or self.staff_count < 1:
            raise ValueError("Invalid source page, system order, or staff count")
        if len(self.measure_ids) != len(set(self.measure_ids)):
            raise ValueError("A staff system cannot repeat a measure ID")


@dataclass(frozen=True, slots=True)
class ScoreDocument:
    title: str
    measures: tuple[Measure, ...] = ()
    systems: tuple[StaffSystem, ...] = ()
    verse_lines: tuple[VerseTextLine, ...] = ()
    source_uri: Optional[str] = None
    metadata: Mapping[str, str] = field(default_factory=dict)
    composer: Optional[str] = None
    part_id: Optional[str] = None
    part_name: Optional[str] = None
    source_sha256: Optional[str] = None
    clefs: Mapping[int, Clef] = field(default_factory=dict)
    lyric_spans: tuple[LyricSpan, ...] = ()
    slurs: tuple[Slur, ...] = ()

    def __post_init__(self) -> None:
        if self.title:
            _nonempty(self.title, "title")
        measure_ids = [measure.measure_id for measure in self.measures]
        if len(measure_ids) != len(set(measure_ids)):
            raise ValueError("measure_id values must be unique")
        system_ids = [system.system_id for system in self.systems]
        if len(system_ids) != len(set(system_ids)):
            raise ValueError("system_id values must be unique")
        known_measures = set(measure_ids)
        measure_membership = []
        for system in self.systems:
            if not set(system.measure_ids).issubset(known_measures):
                raise ValueError("Staff system references an unknown measure")
            measure_membership.extend(system.measure_ids)
        if len(measure_membership) != len(set(measure_membership)):
            raise ValueError("A measure cannot belong to more than one staff system")
        known_systems = set(system_ids)
        for measure in self.measures:
            if measure.source_system_id is not None and measure.source_system_id not in known_systems:
                raise ValueError("Measure references an unknown source staff system")
        event_id_list = [event.event_id for measure in self.measures for event in measure.events]
        if len(event_id_list) != len(set(event_id_list)):
            raise ValueError("event_id values must be unique across the score")
        event_ids = set(event_id_list)
        span_ids = [span.span_id for span in self.lyric_spans]
        if len(span_ids) != len(set(span_ids)):
            raise ValueError("lyric span IDs must be unique")
        for span in self.lyric_spans:
            if not set(span.event_ids).issubset(event_ids):
                raise ValueError("Lyric span references an unknown event")
        score_slur_ids = [slur.slur_id for slur in self.slurs]
        if len(score_slur_ids) != len(set(score_slur_ids)):
            raise ValueError("Score slur IDs must be unique")
        for slur in self.slurs:
            if slur.start_event_id not in event_ids or slur.end_event_id not in event_ids:
                raise ValueError("Score slur references an unknown event")
        if any(line.system_id not in known_systems for line in self.verse_lines):
            raise ValueError("Verse line references an unknown staff system")
        if any(not isinstance(staff, int) or staff < 1 for staff in self.clefs):
            raise ValueError("Clef staff numbers must be positive integers")
        if any(not isinstance(clef, Clef) for clef in self.clefs.values()):
            raise ValueError("Clef mappings must contain Clef values")
        if self.part_id is not None:
            _nonempty(self.part_id, "part_id")
        if self.part_name is not None:
            _nonempty(self.part_name, "part_name")
        if self.source_uri is not None:
            _nonempty(self.source_uri, "source_uri")
        if self.source_sha256 is not None:
            import re
            if re.fullmatch(r"[0-9a-f]{64}", self.source_sha256) is None:
                raise ValueError("source_sha256 must be a lowercase SHA-256 digest")
        if self.composer is not None:
            _nonempty(self.composer, "composer")
        frozen_metadata = dict(self.metadata)
        if any(not isinstance(k, str) or not isinstance(v, str) for k, v in frozen_metadata.items()):
            raise ValueError("metadata keys and values must be strings")
        object.__setattr__(self, "metadata", MappingProxyType(frozen_metadata))
        object.__setattr__(self, "clefs", MappingProxyType(dict(self.clefs)))

    def to_dict(self) -> dict:
        """Return deterministic JSON-compatible data without rounding fractions."""
        return {
            "title": self.title,
            "composer": self.composer,
            "part_id": self.part_id,
            "part_name": self.part_name,
            "source_uri": self.source_uri,
            "source_sha256": self.source_sha256,
            "metadata": dict(sorted(self.metadata.items())),
            "clefs": {
                str(staff): {"sign": clef.sign.value, "line": clef.line,
                             "octave_change": clef.octave_change}
                for staff, clef in sorted(self.clefs.items())
            },
            "measures": [
                {
                    "measure_id": m.measure_id,
                    "source_number": m.source_number,
                    "implicit": m.implicit,
                    "source_system_id": m.source_system_id,
                    "time_signature": None if m.time_signature is None else {
                        "numerator": m.time_signature.numerator,
                        "denominator": m.time_signature.denominator,
                        "symbol": m.time_signature.symbol,
                    },
                    "key_signature": None if m.key_signature is None else {
                        "fifths": m.key_signature.fifths, "mode": m.key_signature.mode,
                    },
                    "left_barline": m.left_barline.value,
                    "right_barline": m.right_barline.value,
                    "repeat_forward": m.repeat_forward,
                    "repeat_backward": m.repeat_backward,
                    "repeat_times": m.repeat_times,
                    "endings": [{"number": e.number, "type": e.type.value, "location": e.location}
                                for e in m.endings],
                    "events": [
                        {
                            "event_id": e.event_id,
                            "onset": _fraction_data(e.onset),
                            "notated_type": e.notated_type,
                            "dots": e.dots,
                            "chord_tone": e.chord_tone,
                            "measure_rest": e.measure_rest,
                            "pitch": None if e.pitch is None else e.pitch.to_dict(),
                            "duration": e.duration.to_dict(),
                            "is_rest": e.is_rest,
                            "voice": e.voice,
                            "staff": e.staff,
                            "tie_start": e.tie_start,
                            "tie_stop": e.tie_stop,
                            "accidental": None if e.accidental is None else e.accidental.value,
                            "articulations": list(e.articulations),
                            "lyrics": [
                                {"text": lyric.text, "verse_number": lyric.verse_number,
                                 "syllabic": lyric.syllabic, "extender": lyric.extender,
                                 "source_confidence": lyric.source_confidence}
                                for lyric in e.lyrics
                            ],
                        } for e in m.events
                    ],
                    "beams": [{"group_id": b.group_id, "event_ids": list(b.event_ids),
                               "level": b.level, "states": list(b.states)} for b in m.beams],
                    "tuplets": [{"group_id": t.group_id, "event_ids": list(t.event_ids),
                                 "actual_notes": t.actual_notes, "normal_notes": t.normal_notes, "number": t.number}
                                for t in m.tuplets],
                    "slurs": [{"slur_id": s.slur_id, "start_event_id": s.start_event_id,
                               "end_event_id": s.end_event_id, "number": s.number}
                              for s in m.slurs],
                    "chords": [{"symbol_id": c.symbol_id, "text": c.text,
                                "anchor_event_id": c.anchor_event_id,
                                "source_order": c.source_order} for c in m.chords],
                } for m in self.measures
            ],
            "systems": [
                {"system_id": s.system_id, "measure_ids": list(s.measure_ids),
                 "source_page": s.source_page, "source_order": s.source_order,
                 "staff_count": s.staff_count} for s in self.systems
            ],
            "lyric_spans": [
                {"span_id": span.span_id, "text": span.text,
                 "verse_number": span.verse_number, "event_ids": list(span.event_ids),
                 "syllabic": span.syllabic, "extender": span.extender,
                 "source_confidence": span.source_confidence}
                for span in self.lyric_spans
            ],
            "score_slurs": [
                {"slur_id": slur.slur_id, "start_event_id": slur.start_event_id,
                 "end_event_id": slur.end_event_id, "number": slur.number}
                for slur in self.slurs
            ],
            "verse_lines": [
                {"verse_number": line.verse_number, "system_id": line.system_id,
                 "text": line.text, "source_order": line.source_order}
                for line in self.verse_lines
            ],
        }
