"""Canonical domain model for musical source data."""

from .models import (
    Accidental,
    BarlineStyle,
    BeamGroup,
    ChordSymbol,
    Clef,
    ClefSign,
    Duration,
    KeySignature,
    LyricSyllable,
    LyricSpan,
    Measure,
    NoteEvent,
    Pitch,
    ScoreDocument,
    Slur,
    StaffSystem,
    TimeSignature,
    TupletGroup,
    VerseTextLine,
)

__all__ = [
    "Accidental", "BarlineStyle", "BeamGroup", "ChordSymbol", "Clef",
    "ClefSign", "Duration", "KeySignature", "LyricSyllable", "LyricSpan", "Measure",
    "NoteEvent", "Pitch", "ScoreDocument", "Slur", "StaffSystem",
    "TimeSignature", "TupletGroup", "VerseTextLine",
]

from .serialization import score_from_dict
from .validation import ScoreValidationReport, ValidationIssue, validate_score

__all__ += ["score_from_dict", "ScoreValidationReport", "ValidationIssue", "validate_score"]

from .musicxml import (
    MusicXMLCodecError,
    UnsupportedMusicXMLFeature,
    export_musicxml,
    import_musicxml,
)

__all__ += [
    "MusicXMLCodecError", "UnsupportedMusicXMLFeature", "export_musicxml", "import_musicxml"
]
