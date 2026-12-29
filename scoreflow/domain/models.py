"""Immutable canonical music data structures.

Recognition and engraving must exchange these objects rather than modifying
one another's internal representations. Durations are exact rational values.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from fractions import Fraction
from typing import Optional


class Accidental(str, Enum):
    DOUBLE_FLAT = "double-flat"
    FLAT = "flat"
    NATURAL = "natural"
    SHARP = "sharp"
    DOUBLE_SHARP = "double-sharp"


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


@dataclass(frozen=True, slots=True)
class Duration:
    """Exact duration in quarter-note units; never rounded for layout."""

    quarter_units: Fraction

    def __post_init__(self) -> None:
        value = Fraction(self.quarter_units)
        if value <= 0:
            raise ValueError("A note or rest duration must be positive")
        object.__setattr__(self, "quarter_units", value)


@dataclass(frozen=True, slots=True)
class LyricSyllable:
    text: str
    verse_number: int
    syllabic: str = "single"
    extender: Optional[str] = None
    source_confidence: Optional[float] = None

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("Lyric syllable text must not be empty")
        if self.verse_number < 1:
            raise ValueError("verse_number must be at least 1")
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

    def __post_init__(self) -> None:
        if not self.event_id:
            raise ValueError("event_id must not be empty")
        if self.is_rest and self.pitch is not None:
            raise ValueError("A rest cannot carry a pitch")
        if not self.is_rest and self.pitch is None:
            raise ValueError("A pitched event must carry a pitch")
        if self.staff < 1:
            raise ValueError("staff must be at least 1")


@dataclass(frozen=True, slots=True)
class Measure:
    measure_id: str
    source_number: str
    events: tuple[NoteEvent, ...]
    implicit: bool = False
    source_system_id: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.measure_id:
            raise ValueError("measure_id must not be empty")


@dataclass(frozen=True, slots=True)
class VerseTextLine:
    verse_number: int
    system_id: str
    text: str
    source_order: int

    def __post_init__(self) -> None:
        if self.verse_number < 1:
            raise ValueError("verse_number must be at least 1")
        if not self.system_id:
            raise ValueError("system_id must not be empty")
        if self.source_order < 0:
            raise ValueError("source_order must be non-negative")


@dataclass(frozen=True, slots=True)
class StaffSystem:
    system_id: str
    measure_ids: tuple[str, ...]
    source_page: int
    source_order: int

    def __post_init__(self) -> None:
        if not self.system_id:
            raise ValueError("system_id must not be empty")
        if self.source_page < 1 or self.source_order < 0:
            raise ValueError("Invalid source page or system order")


@dataclass(frozen=True, slots=True)
class ScoreDocument:
    title: str
    measures: tuple[Measure, ...] = ()
    systems: tuple[StaffSystem, ...] = ()
    verse_lines: tuple[VerseTextLine, ...] = ()
    source_uri: Optional[str] = None
    metadata: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        measure_ids = [measure.measure_id for measure in self.measures]
        if len(measure_ids) != len(set(measure_ids)):
            raise ValueError("measure_id values must be unique")
        system_ids = [system.system_id for system in self.systems]
        if len(system_ids) != len(set(system_ids)):
            raise ValueError("system_id values must be unique")
