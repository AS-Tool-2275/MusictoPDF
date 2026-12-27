"""SMuFL glyph registry for the native ScoreFlow engraving engine.

Code points and canonical names are sourced from the W3C Music Notation
Community Group's SMuFL glyphnames.json. This module resolves symbols only;
spacing, stem geometry, beam construction, and placement remain ScoreFlow-owned.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Glyph:
    name: str
    codepoint: int
    description: str

    @property
    def character(self) -> str:
        return chr(self.codepoint)

    @property
    def unicode_string(self) -> str:
        return f"U+{self.codepoint:04X}"


# Canonical SMuFL names and code points from the official glyphnames.json.
_GLYPH_DATA = {
    "noteheadDoubleWhole": (0xE0A0, "Double whole (breve) notehead"),
    "noteheadWhole": (0xE0A2, "Whole (semibreve) notehead"),
    "noteheadHalf": (0xE0A3, "Half (minim) notehead"),
    "noteheadBlack": (0xE0A4, "Black notehead"),
    "accidentalFlat": (0xE260, "Flat"),
    "accidentalNatural": (0xE261, "Natural"),
    "accidentalSharp": (0xE262, "Sharp"),
    "accidentalDoubleSharp": (0xE263, "Double sharp"),
    "accidentalDoubleFlat": (0xE264, "Double flat"),
    "augmentationDot": (0xE1E7, "Augmentation dot"),
    "gClef": (0xE050, "G clef"),
    "fClef": (0xE062, "F clef"),
    "cClef": (0xE05C, "C clef"),
    "restWhole": (0xE4E3, "Whole (semibreve) rest"),
    "restHalf": (0xE4E4, "Half (minim) rest"),
    "restQuarter": (0xE4E5, "Quarter (crotchet) rest"),
    "rest8th": (0xE4E6, "Eighth (quaver) rest"),
    "rest16th": (0xE4E7, "16th (semiquaver) rest"),
    "flag8thUp": (0xE240, "Combining flag 1 (8th) above"),
    "flag8thDown": (0xE241, "Combining flag 1 (8th) below"),
    "flag16thUp": (0xE242, "Combining flag 2 (16th) above"),
    "flag16thDown": (0xE243, "Combining flag 2 (16th) below"),
    "flag32ndUp": (0xE244, "Combining flag 3 (32nd) above"),
    "flag32ndDown": (0xE245, "Combining flag 3 (32nd) below"),
}
GLYPHS = {
    name: Glyph(name, codepoint, description)
    for name, (codepoint, description) in _GLYPH_DATA.items()
}


def get_glyph(name: str) -> Glyph:
    """Return a canonical SMuFL glyph or raise KeyError for unknown names."""
    try:
        return GLYPHS[name]
    except KeyError as exc:
        raise KeyError(f"Unsupported SMuFL glyph name: {name}") from exc


def notehead_for_type(note_type: str) -> Glyph:
    """Resolve MusicXML note type to its standard notehead.

    Unsupported note types are rejected rather than silently approximated.
    """
    mapping = {
        "long": "noteheadDoubleWhole",
        "breve": "noteheadDoubleWhole",
        "whole": "noteheadWhole",
        "half": "noteheadHalf",
        "quarter": "noteheadBlack",
        "eighth": "noteheadBlack",
        "16th": "noteheadBlack",
        "32nd": "noteheadBlack",
        "64th": "noteheadBlack",
        "128th": "noteheadBlack",
        "256th": "noteheadBlack",
    }
    try:
        return get_glyph(mapping[note_type])
    except KeyError as exc:
        raise ValueError(f"Unsupported MusicXML note type: {note_type!r}") from exc


def rest_for_type(note_type: str) -> Glyph:
    """Resolve rest symbols supported by the initial native glyph slice."""
    mapping = {
        "whole": "restWhole",
        "half": "restHalf",
        "quarter": "restQuarter",
        "eighth": "rest8th",
        "16th": "rest16th",
    }
    try:
        return get_glyph(mapping[note_type])
    except KeyError as exc:
        raise ValueError(f"Unsupported rest type: {note_type!r}") from exc


def flag_for_type(note_type: str, stem_direction: str) -> Glyph:
    """Resolve a single-note flag; beamed groups must be rendered as beams."""
    if stem_direction not in {"up", "down"}:
        raise ValueError("stem_direction must be 'up' or 'down'")
    flag_names = {"eighth": "8th", "16th": "16th", "32nd": "32nd"}
    if note_type not in flag_names:
        raise ValueError(f"No single flag mapping for note type: {note_type!r}")
    return get_glyph(f"flag{flag_names[note_type]}{stem_direction.title()}")


def glyph_character(name: str) -> str:
    """Return the Unicode character for a glyph, suitable for a SMuFL font."""
    return get_glyph(name).character
