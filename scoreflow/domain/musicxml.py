"""Strict MusicXML 4.0 partwise interchange for the ScoreFlow canonical model.

This codec deliberately supports a documented semantic subset. It rejects
multi-part, grace/cue, transposing and unsupported notation instead of silently
dropping source semantics. It uses only Python's standard XML library.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from fractions import Fraction
from math import lcm
from typing import Optional
import xml.etree.ElementTree as ET

from .models import (
    Accidental, BarlineStyle, BeamGroup, ChordSymbol, Clef, ClefSign,
    Duration, EndingMark, EndingType, KeySignature, LyricSpan, LyricSyllable,
    Measure, NoteEvent, Pitch, ScoreDocument, Slur, StaffSystem,
    TimeSignature, TupletGroup, VerseTextLine,
)


class MusicXMLCodecError(ValueError):
    """Base error for invalid or unsupported MusicXML interchange."""


class UnsupportedMusicXMLFeature(MusicXMLCodecError):
    """The source contains semantics not represented by the current model."""


_NOTE_TYPES = {
    "maxima", "long", "breve", "whole", "half", "quarter", "eighth",
    "16th", "32nd", "64th", "128th", "256th", "512th", "1024th",
}
_ACCIDENTAL_IN = {
    "flat": Accidental.FLAT,
    "natural": Accidental.NATURAL,
    "sharp": Accidental.SHARP,
    "double-flat": Accidental.DOUBLE_FLAT,
    "flat-flat": Accidental.DOUBLE_FLAT,
    "double-sharp": Accidental.DOUBLE_SHARP,
    "sharp-sharp": Accidental.DOUBLE_SHARP,
}
_ACCIDENTAL_OUT = {
    Accidental.FLAT: "flat",
    Accidental.NATURAL: "natural",
    Accidental.SHARP: "sharp",
    Accidental.DOUBLE_FLAT: "flat-flat",
    Accidental.DOUBLE_SHARP: "double-sharp",
}
_BAR_IN = {
    "regular": BarlineStyle.REGULAR, "dotted": BarlineStyle.DOTTED,
    "dashed": BarlineStyle.DASHED, "heavy": BarlineStyle.HEAVY,
    "light-light": BarlineStyle.LIGHT_LIGHT, "light-heavy": BarlineStyle.LIGHT_HEAVY,
    "heavy-light": BarlineStyle.HEAVY_LIGHT, "heavy-heavy": BarlineStyle.HEAVY_HEAVY,
    "none": BarlineStyle.NONE, "": BarlineStyle.REGULAR,
}
_BAR_OUT = {value: key for key, value in _BAR_IN.items()}


def _tag(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1]


def _children(element: ET.Element, name: str):
    return [child for child in element if _tag(child) == name]


def _child(element: ET.Element, name: str) -> Optional[ET.Element]:
    return next((child for child in element if _tag(child) == name), None)


def _text(element: ET.Element, name: str, default: Optional[str] = None) -> Optional[str]:
    child = _child(element, name)
    return default if child is None or child.text is None else child.text.strip()


def _required_text(element: ET.Element, name: str, context: str) -> str:
    value = _text(element, name)
    if value is None or value == "":
        raise MusicXMLCodecError(f"{context}: missing <{name}>")
    return value


def _fraction_text(value: Fraction) -> str:
    """Convert a Fraction to an exact finite decimal, never rounded."""
    value = Fraction(value)
    denominator = value.denominator
    while denominator % 2 == 0:
        denominator //= 2
    while denominator % 5 == 0:
        denominator //= 5
    if denominator != 1:
        raise UnsupportedMusicXMLFeature(
            f"MusicXML decimal representation cannot encode {value} exactly"
        )
    # Decimal conversion is exact for denominators containing only 2 and 5.
    from decimal import Decimal, localcontext
    remaining = value.denominator
    twos = fives = 0
    while remaining % 2 == 0:
        twos += 1
        remaining //= 2
    while remaining % 5 == 0:
        fives += 1
        remaining //= 5
    scale = max(twos, fives)
    digits = max(10, len(str(abs(value.numerator))) + scale + 4)
    with localcontext() as ctx:
        ctx.prec = digits
        out = Decimal(value.numerator) / Decimal(value.denominator)
    return format(out, "f").rstrip("0").rstrip(".") if "." in format(out, "f") else format(out, "f")


def _parse_fraction(text: Optional[str], context: str) -> Fraction:
    if text is None:
        raise MusicXMLCodecError(f"{context}: missing numeric value")
    try:
        return Fraction(text)
    except (ValueError, ZeroDivisionError) as exc:
        raise MusicXMLCodecError(f"{context}: invalid rational value {text!r}") from exc


def _parse_clef(element: ET.Element) -> Clef:
    extra = {_tag(item) for item in element} - {"sign", "line", "clef-octave-change"}
    if extra:
        raise UnsupportedMusicXMLFeature("Unsupported clef data: " + ", ".join(sorted(extra)))
    sign_text = _required_text(element, "sign", "clef")
    try:
        sign = ClefSign(sign_text)
        line = int(_required_text(element, "line", "clef"))
        octave_change = int(_text(element, "clef-octave-change", "0"))
        return Clef(sign, line, octave_change)
    except (ValueError, TypeError) as exc:
        raise MusicXMLCodecError(f"Unsupported clef: {exc}") from exc


def _parse_time(element: ET.Element) -> TimeSignature:
    if set(element.attrib) - {"symbol"}:
        raise UnsupportedMusicXMLFeature("Staff-specific or display time attributes are not yet modeled")
    extra = {_tag(item) for item in element} - {"beats", "beat-type"}
    if extra:
        raise UnsupportedMusicXMLFeature("Unsupported time signature data: " + ", ".join(sorted(extra)))
    if element.get("number") is not None:
        raise UnsupportedMusicXMLFeature("Staff-specific time signatures are not yet modeled")
    beats = _required_text(element, "beats", "time signature")
    beat_type = int(_required_text(element, "beat-type", "time signature"))
    if not beats.isdigit():
        raise UnsupportedMusicXMLFeature("Additive or composite time signatures are not yet modeled")
    return TimeSignature(int(beats), beat_type, element.get("symbol"))


def _parse_barline(element: ET.Element, location: str):
    if location not in {"left", "right"}:
        raise UnsupportedMusicXMLFeature(f"Unsupported barline location: {location}")
    if set(element.attrib) - {"location"}:
        raise UnsupportedMusicXMLFeature("Barline display attributes are not yet modeled")
    extra = {_tag(item) for item in element} - {"bar-style", "repeat", "ending"}
    if extra:
        raise UnsupportedMusicXMLFeature("Unsupported barline data: " + ", ".join(sorted(extra)))
    bar_style = _text(element, "bar-style", "regular") or "regular"
    try:
        style = _BAR_IN[bar_style]
    except KeyError as exc:
        raise UnsupportedMusicXMLFeature(f"Unsupported barline style: {bar_style}") from exc
    repeat = _child(element, "repeat")
    if repeat is not None and set(repeat.attrib) - {"direction", "times"}:
        raise UnsupportedMusicXMLFeature("Repeat winging/display attributes are not yet modeled")
    for ending in _children(element, "ending"):
        if set(ending.attrib) - {"number", "type"}:
            raise UnsupportedMusicXMLFeature("Ending display attributes are not yet modeled")
    forward = bool(repeat is not None and repeat.get("direction") == "forward")
    backward = bool(repeat is not None and repeat.get("direction") == "backward")
    times = None
    if repeat is not None and repeat.get("times"):
        times = int(repeat.get("times"))
    endings = tuple(
        EndingMark(item.get("number", "1"), EndingType(item.get("type", "start")), location)
        for item in _children(element, "ending")
    )
    return style, forward, backward, times, endings


def _parse_note(note: ET.Element, measure_id: str, event_index: int,
                cursor: Fraction, last_onset: dict, divisions: int):
    if _child(note, "grace") is not None:
        raise UnsupportedMusicXMLFeature("Grace notes are not represented by the current canonical model")
    if _child(note, "cue") is not None:
        raise UnsupportedMusicXMLFeature("Cue notes are not represented by the current canonical model")
    if note.attrib:
        raise UnsupportedMusicXMLFeature("Per-note layout/performance attributes are not yet modeled")
    chord_tone = _child(note, "chord") is not None
    raw_rest = _child(note, "rest")
    is_rest = raw_rest is not None
    if raw_rest is not None and set(raw_rest.attrib) - {"measure"}:
        raise UnsupportedMusicXMLFeature("Rest display-position attributes are not yet modeled")
    if _child(note, "chord") is not None and _child(note, "chord").attrib:
        raise UnsupportedMusicXMLFeature("Chord-tone display offsets are not yet modeled")
    measure_rest = is_rest and raw_rest.get("measure", "no") == "yes"
    if _child(note, "unpitched") is not None:
        raise UnsupportedMusicXMLFeature("Unpitched percussion is not yet modeled")
    duration_text = _text(note, "duration")
    if duration_text is None:
        raise MusicXMLCodecError(f"{measure_id}: non-grace note is missing duration")
    duration = Fraction(int(duration_text), divisions)
    if duration <= 0:
        raise MusicXMLCodecError(f"{measure_id}: note duration must be positive")
    voice = _text(note, "voice", "1") or "1"
    staff = int(_text(note, "staff", "1") or "1")
    if staff < 1:
        raise MusicXMLCodecError(f"{measure_id}: staff number must be positive")
    key = (voice, staff)
    onset = last_onset.get(key, cursor) if chord_tone else cursor
    pitch = None
    supported_note_children = {
        "chord", "grace", "cue", "pitch", "unpitched", "rest", "duration",
        "tie", "instrument", "footnote", "level", "voice", "type", "dot",
        "accidental", "time-modification", "stem", "notehead", "notehead-text",
        "staff", "beam", "notations", "lyric", "play", "listen",
    }
    unsupported_children = {_tag(item) for item in note} - supported_note_children
    if unsupported_children:
        raise UnsupportedMusicXMLFeature(
            "Unsupported note elements: " + ", ".join(sorted(unsupported_children))
        )
    if _child(note, "instrument") is not None or _child(note, "play") is not None or _child(note, "listen") is not None:
        raise UnsupportedMusicXMLFeature("Per-note instrument/playback data is not yet modeled")
    if any(_child(note, name) is not None for name in {"footnote", "level", "stem", "notehead", "notehead-text"}):
        raise UnsupportedMusicXMLFeature("Note engraving/editorial overrides are not yet modeled")
    if not is_rest:
        raw_pitch = _child(note, "pitch")
        if raw_pitch is None:
            raise MusicXMLCodecError(f"{measure_id}: note must have pitch or rest")
        if {_tag(item) for item in raw_pitch} - {"step", "alter", "octave"}:
            raise UnsupportedMusicXMLFeature("Unsupported pitch transposition or display data")
        if any(item.attrib for item in raw_pitch):
            raise UnsupportedMusicXMLFeature("Pitch element display attributes are not yet modeled")
        step = _required_text(raw_pitch, "step", "pitch")
        octave = int(_required_text(raw_pitch, "octave", "pitch"))
        alter = _parse_fraction(_text(raw_pitch, "alter", "0"), "pitch alter")
        pitch = Pitch(step, octave, alter)
    accidental_node = _child(note, "accidental")
    if accidental_node is not None and (accidental_node.attrib or list(accidental_node)):
        raise UnsupportedMusicXMLFeature("Cautionary/editorial accidental display attributes are not yet modeled")
    accidental_text = None if accidental_node is None else (accidental_node.text or "").strip()
    accidental = None
    if accidental_text:
        try:
            accidental = _ACCIDENTAL_IN[accidental_text]
        except KeyError as exc:
            raise UnsupportedMusicXMLFeature(f"Unsupported accidental: {accidental_text}") from exc
    note_type = _text(note, "type")
    if note_type is not None and note_type not in _NOTE_TYPES:
        raise UnsupportedMusicXMLFeature(f"Unsupported note type: {note_type}")
    dots = len(_children(note, "dot"))
    raw_ties = _children(note, "tie")
    if any(set(item.attrib) - {"type"} for item in raw_ties):
        raise UnsupportedMusicXMLFeature("Conditional/time-specific ties are not yet modeled")
    ties = [item.get("type") for item in raw_ties]
    if any(value not in {"start", "stop"} for value in ties):
        raise MusicXMLCodecError(f"{measure_id}: invalid tie type")
    notations_node = _child(note, "notations")
    tied_types = [] if notations_node is None else [
        item.get("type") for item in _children(notations_node, "tied")
    ]
    ties = ties + tied_types
    tie_start = "start" in ties
    tie_stop = "stop" in ties
    articulations = []
    if notations_node is not None:
        for group in _children(notations_node, "articulations"):
            articulations.extend(_tag(item) for item in group)
        allowed_notations = {"tied", "slur", "tuplet", "articulations"}
        unknown_notations = {_tag(item) for item in notations_node} - allowed_notations
        if unknown_notations:
            raise UnsupportedMusicXMLFeature(
                "Unsupported note notation: " + ", ".join(sorted(unknown_notations))
            )
    lyrics = []
    for lyric in _children(note, "lyric"):
        if set(lyric.attrib) - {"number"}:
            raise UnsupportedMusicXMLFeature("Lyric naming/placement attributes are not yet modeled")
        if {_tag(item) for item in lyric} - {"syllabic", "text", "extend"}:
            raise UnsupportedMusicXMLFeature("Elision, humming/laughing and advanced lyric forms are not yet modeled")
        verse = int(lyric.get("number", "1"))
        lyric_text = _text(lyric, "text")
        syllabic = _text(lyric, "syllabic", "single") or "single"
        extend = _child(lyric, "extend")
        extender = None if extend is None else extend.get("type")
        if lyric_text and extender is None:
            lyrics.append(LyricSyllable(lyric_text, verse, syllabic, None))
        elif not lyric_text and extender not in {"start", "continue", "stop"}:
            raise UnsupportedMusicXMLFeature("Empty lyric without a lyric extender is not modeled")
    return NoteEvent(
        event_id=f"{measure_id}-e{event_index}",
        duration=Duration(duration),
        pitch=pitch,
        is_rest=is_rest,
        voice=voice,
        staff=staff,
        tie_start=tie_start,
        tie_stop=tie_stop,
        articulations=tuple(articulations),
        lyrics=tuple(lyrics),
        accidental=accidental,
        onset=onset,
        notated_type=note_type,
        dots=dots,
        chord_tone=chord_tone,
        measure_rest=measure_rest,
    ), cursor if chord_tone else cursor + duration


def import_musicxml(xml_data: bytes | str, *, max_bytes: int = 20_000_000) -> ScoreDocument:
    """Import one-part MusicXML score-partwise into canonical ScoreDocument.

    Unsupported semantics raise UnsupportedMusicXMLFeature. This fail-closed
    behavior prevents apparently successful but lossy conversions.
    """
    raw = xml_data.encode("utf-8") if isinstance(xml_data, str) else bytes(xml_data)
    if not raw or len(raw) > max_bytes:
        raise MusicXMLCodecError("MusicXML input is empty or exceeds the configured size limit")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise MusicXMLCodecError(f"Invalid MusicXML: {exc}") from exc
    if _tag(root) != "score-partwise":
        raise UnsupportedMusicXMLFeature("Only score-partwise MusicXML is currently supported")
    if root.get("version") != "4.0":
        raise UnsupportedMusicXMLFeature("Only MusicXML 4.0 input is supported by this codec profile")
    root_children = {_tag(item) for item in root}
    allowed_root_children = {"work", "movement-title", "identification", "part-list", "part"}
    unsupported_root = root_children - allowed_root_children
    if unsupported_root:
        raise UnsupportedMusicXMLFeature(
            "Unsupported score-level MusicXML elements: " + ", ".join(sorted(unsupported_root))
        )
    parts = _children(root, "part")
    if len(parts) != 1:
        raise UnsupportedMusicXMLFeature("Current canonical interchange supports exactly one MusicXML part")
    part = parts[0]
    if set(part.attrib) - {"id"}:
        raise UnsupportedMusicXMLFeature("Part display/transposition attributes are not yet modeled")
    part_id = part.get("id", "P1")
    part_name = None
    part_list = _child(root, "part-list")
    if part_list is None:
        raise MusicXMLCodecError("MusicXML score-partwise input requires a part-list")
    score_parts = _children(part_list, "score-part")
    if len(score_parts) != 1 or any(_tag(item) != "score-part" for item in part_list):
        raise UnsupportedMusicXMLFeature("Current canonical interchange requires one score-part entry")
    score_part = next((p for p in score_parts if p.get("id") == part_id), None)
    if score_part is None:
        raise MusicXMLCodecError("Part ID does not match the single score-part declaration")
    if any(_tag(item) != "part-name" for item in score_part):
        raise UnsupportedMusicXMLFeature("Part abbreviations/instruments are not yet modeled")
    part_name = _text(score_part, "part-name")
    work_node = _child(root, "work")
    if work_node is not None and any(_tag(item) != "work-title" for item in work_node):
        raise UnsupportedMusicXMLFeature("Work number/opus metadata is not yet modeled")
    title = _text(work_node or root, "work-title") or _text(root, "movement-title", "") or ""
    identification = _child(root, "identification")
    composer = None
    source_hash = None
    source_uri = None
    score_metadata: dict[str, str] = {}
    if identification is not None:
        allowed_identification = {"creator", "miscellaneous"}
        unsupported_identification = {_tag(item) for item in identification} - allowed_identification
        if unsupported_identification:
            raise UnsupportedMusicXMLFeature(
                "Unsupported identification data: " + ", ".join(sorted(unsupported_identification))
            )
        for creator in _children(identification, "creator"):
            if creator.get("type") != "composer":
                raise UnsupportedMusicXMLFeature("Only composer creator metadata is currently modeled")
            if creator.text:
                composer = creator.text.strip()
        miscellaneous = _child(identification, "miscellaneous")
        if miscellaneous is not None:
            if any(_tag(item) != "miscellaneous-field" for item in miscellaneous):
                raise UnsupportedMusicXMLFeature("Unsupported miscellaneous identification content")
            for field in _children(miscellaneous, "miscellaneous-field"):
                name = field.get("name", "")
                value = (field.text or "").strip()
                if name == "source-sha256":
                    source_hash = value or None
                elif name == "source-uri":
                    source_uri = value or None
                elif name.startswith("metadata:") and name.removeprefix("metadata:"):
                    score_metadata[name.removeprefix("metadata:")] = value
                else:
                    raise UnsupportedMusicXMLFeature(f"Unsupported miscellaneous field: {name or '<unnamed>'}")

    divisions = 1
    global_clefs: dict[int, Clef] = {}
    measures: list[Measure] = []
    systems: list[StaffSystem] = []
    encoded_system_breaks: dict[int, bool] = {}
    has_encoded_system_layout = False
    lyric_open: dict[int, dict] = {}
    pending_lyric_spans: list[tuple[int, dict]] = []
    slur_open: dict[tuple[int, int, str], str] = {}
    score_slurs: list[Slur] = []

    for measure_index, raw_measure in enumerate(_children(part, "measure")):
        if set(raw_measure.attrib) - {"number", "implicit"}:
            raise UnsupportedMusicXMLFeature("Measure width/non-controlling metadata is not yet modeled")
        measure_id = f"m{measure_index + 1}"
        number = raw_measure.get("number", str(measure_index + 1))
        implicit = raw_measure.get("implicit", "no") == "yes"
        cursor = Fraction(0)
        last_onset: dict[tuple[str, int], Fraction] = {}
        events: list[NoteEvent] = []
        beams_open: dict[tuple[str, int, int], dict] = {}
        beams: list[BeamGroup] = []
        tuplet_groups: list[TupletGroup] = []
        tuplets_open: dict[tuple[str, int, int], dict] = {}
        slur_markers: list[tuple[NoteEvent, ET.Element]] = []
        pending_chords: list[str] = []
        chords: list[ChordSymbol] = []
        time_signature = None
        key_signature = None
        left_style = BarlineStyle.REGULAR
        right_style = BarlineStyle.REGULAR
        repeat_forward = repeat_backward = False
        repeat_times = None
        endings: list[EndingMark] = []
        event_counter = 0

        for child in raw_measure:
            tag = _tag(child)
            if tag == "attributes":
                allowed_attributes = {"divisions", "key", "time", "clef", "transpose", "measure-style"}
                unsupported_attributes = {_tag(item) for item in child} - allowed_attributes
                if unsupported_attributes:
                    raise UnsupportedMusicXMLFeature(
                        "Unsupported MusicXML attributes: " + ", ".join(sorted(unsupported_attributes))
                    )
                if _child(child, "measure-style") is not None:
                    raise UnsupportedMusicXMLFeature("Measure repeats and multiple-rest styles are not yet modeled")
                raw_divisions = _text(child, "divisions")
                if raw_divisions is not None:
                    divisions = int(raw_divisions)
                    if divisions < 1:
                        raise MusicXMLCodecError("MusicXML divisions must be positive")
                times = _children(child, "time")
                keys = _children(child, "key")
                if len(times) > 1 or len(keys) > 1:
                    raise UnsupportedMusicXMLFeature("Multiple simultaneous time/key signatures are not modeled")
                if times:
                    time_signature = _parse_time(times[0])
                if keys:
                    if keys[0].get("number") is not None:
                        raise UnsupportedMusicXMLFeature("Staff-specific key signatures are not yet modeled")
                    if keys[0].attrib:
                        raise UnsupportedMusicXMLFeature("Key signature display attributes are not yet modeled")
                    extra_key = {_tag(item) for item in keys[0]} - {"fifths", "mode"}
                    if extra_key:
                        raise UnsupportedMusicXMLFeature("Nonstandard key signature data is not yet modeled")
                    fifths = int(_required_text(keys[0], "fifths", "key signature"))
                    mode = _text(keys[0], "mode", "major") or "major"
                    key_signature = KeySignature(fifths, mode)
                for raw_clef in _children(child, "clef"):
                    if set(raw_clef.attrib) - {"number"}:
                        raise UnsupportedMusicXMLFeature("Clef display attributes are not yet modeled")
                    staff = int(raw_clef.get("number", "1"))
                    clef = _parse_clef(raw_clef)
                    if staff in global_clefs and global_clefs[staff] != clef:
                        raise UnsupportedMusicXMLFeature("Mid-score clef changes are not yet represented")
                    global_clefs[staff] = clef
                if _child(child, "transpose") is not None:
                    raise UnsupportedMusicXMLFeature("Instrument transposition is not yet modeled")
            elif tag in {"backup", "forward"}:
                displacement = Fraction(int(_required_text(child, "duration", tag)), divisions)
                if displacement <= 0:
                    raise MusicXMLCodecError(f"{tag} duration must be positive")
                cursor = cursor - displacement if tag == "backup" else cursor + displacement
                if cursor < 0:
                    raise MusicXMLCodecError("MusicXML backup moves before the start of a measure")
            elif tag == "note":
                event_counter += 1
                event, new_cursor = _parse_note(child, measure_id, event_counter, cursor, last_onset, divisions)
                if not event.chord_tone:
                    last_onset[(event.voice, event.staff)] = event.onset
                cursor = new_cursor
                events.append(event)
                for beam in _children(child, "beam"):
                    if set(beam.attrib) - {"number"}:
                        raise UnsupportedMusicXMLFeature("Beam fan/repeater metadata is not yet modeled")
                    level = int(beam.get("number", "1"))
                    key = (event.voice, event.staff, level)
                    state = (beam.text or "").strip()
                    if state in {"forward hook", "backward hook"}:
                        beams.append(BeamGroup(f"{measure_id}-beam{len(beams)+1}", (event.event_id,), level, (state,)))
                    elif state == "begin":
                        if key in beams_open:
                            raise MusicXMLCodecError("Nested begin beam without closing previous beam")
                        beams_open[key] = {"ids": [event.event_id], "states": [state]}
                    elif state in {"continue", "end"}:
                        if key not in beams_open:
                            raise MusicXMLCodecError(f"Beam {level} {state} without begin")
                        beams_open[key]["ids"].append(event.event_id)
                        beams_open[key]["states"].append(state)
                        if state == "end":
                            record = beams_open.pop(key)
                            beams.append(BeamGroup(
                                f"{measure_id}-beam{len(beams)+1}", tuple(record["ids"]),
                                level, tuple(record["states"])
                            ))
                    else:
                        raise UnsupportedMusicXMLFeature(f"Unsupported beam state: {state}")
                time_mod = _child(child, "time-modification")
                if time_mod is not None:
                    extra_time_mod = {_tag(item) for item in time_mod} - {"actual-notes", "normal-notes"}
                    if extra_time_mod:
                        raise UnsupportedMusicXMLFeature(
                            "Unsupported tuplet display metadata: " + ", ".join(sorted(extra_time_mod))
                        )
                tuplet_notations = _child(child, "notations")
                tuplet_marks = [] if tuplet_notations is None else _children(tuplet_notations, "tuplet")
                if len(tuplet_marks) > 1:
                    raise UnsupportedMusicXMLFeature("Nested tuplets on one note are not yet modeled")
                if time_mod is not None:
                    actual = int(_required_text(time_mod, "actual-notes", "time modification"))
                    normal = int(_required_text(time_mod, "normal-notes", "time modification"))
                    if actual < 1 or normal < 1:
                        raise MusicXMLCodecError("Tuplet ratios must be positive")
                    marker = tuplet_marks[0] if tuplet_marks else None
                    group_number = int(marker.get("number", "1")) if marker is not None else 1
                    key = (event.voice, event.staff, group_number)
                    marker_type = None if marker is None else marker.get("type")
                    if marker_type == "start":
                        if key in tuplets_open:
                            raise MusicXMLCodecError("Tuplet start encountered before previous group ended")
                        tuplets_open[key] = {
                            "ids": [], "actual": actual, "normal": normal, "number": group_number,
                            "explicit": True,
                        }
                    elif marker_type not in {None, "stop"}:
                        raise UnsupportedMusicXMLFeature(f"Unsupported tuplet marker: {marker_type}")
                    if key not in tuplets_open:
                        tuplets_open[key] = {
                            "ids": [], "actual": actual, "normal": normal, "number": group_number,
                            "explicit": False,
                        }
                    record = tuplets_open[key]
                    if (record["actual"], record["normal"]) != (actual, normal):
                        raise MusicXMLCodecError("Tuplet ratio changed before group ended")
                    record["ids"].append(event.event_id)
                    if marker_type == "stop":
                        record = tuplets_open.pop(key)
                        if len(record["ids"]) < 2:
                            raise MusicXMLCodecError("A tuplet group must contain at least two notes")
                        tuplet_groups.append(TupletGroup(
                            f"{measure_id}-tuplet{len(tuplet_groups)+1}", tuple(record["ids"]),
                            record["actual"], record["normal"], record["number"]
                        ))
                elif tuplet_marks:
                    raise MusicXMLCodecError("Tuplet notation marker has no time-modification")
                notations = _child(child, "notations")
                if notations is not None:
                    for slur in _children(notations, "slur"):
                        if set(slur.attrib) - {"type", "number"}:
                            raise UnsupportedMusicXMLFeature("Slur placement/shape metadata is not yet modeled")
                        slur_markers.append((event, slur))
                    for tied in _children(notations, "tied"):
                        if set(tied.attrib) - {"type"}:
                            raise UnsupportedMusicXMLFeature("Tie placement metadata is not yet modeled")
                    for tuplet_mark in _children(notations, "tuplet"):
                        if set(tuplet_mark.attrib) - {"type", "number"}:
                            raise UnsupportedMusicXMLFeature("Tuplet bracket/number display metadata is not yet modeled")
                    for group in _children(notations, "articulations"):
                        if any(item.attrib for item in group):
                            raise UnsupportedMusicXMLFeature("Articulation placement metadata is not yet modeled")
                for lyric in _children(child, "lyric"):
                    verse = int(lyric.get("number", "1"))
                    ext = _child(lyric, "extend")
                    ext_type = None if ext is None else ext.get("type")
                    lyric_text = _text(lyric, "text")
                    if ext_type == "start":
                        if verse in lyric_open:
                            raise MusicXMLCodecError(f"Overlapping lyric extender in verse {verse}")
                        if not lyric_text:
                            raise MusicXMLCodecError("A lyric extender start must include its syllable text")
                        lyric_open[verse] = {
                            "text": lyric_text,
                            "syllabic": _text(lyric, "syllabic", "single") or "single",
                            "ids": [event.event_id],
                            "verse_number": verse,
                            "confidence": None,
                        }
                    elif ext_type in {"continue", "stop"}:
                        if verse not in lyric_open:
                            raise MusicXMLCodecError(f"Lyric extender {ext_type} without start in verse {verse}")
                        if lyric_text:
                            raise UnsupportedMusicXMLFeature("Text on a lyric extender continuation is ambiguous")
                        lyric_open[verse]["ids"].append(event.event_id)
                        if ext_type == "stop":
                            item = lyric_open.pop(verse)
                            pending_lyric_spans.append((measure_index, item))
                    elif lyric_text:
                        # Simple lyric text is already represented on the event.
                        pass
                # Harmony symbols are anchored to the next note encountered.
                if pending_chords:
                    for chord_text in pending_chords:
                        chords.append(ChordSymbol(
                            f"{measure_id}-chord{len(chords)+1}", chord_text,
                            event.event_id, len(chords)
                        ))
                    pending_chords.clear()
            elif tag == "harmony":
                if _child(child, "offset") is not None:
                    raise UnsupportedMusicXMLFeature("Offset harmony placement is not yet modeled")
                allowed_harmony_children = {"root", "kind"}
                unsupported_harmony = {_tag(item) for item in child} - allowed_harmony_children
                if unsupported_harmony:
                    raise UnsupportedMusicXMLFeature("Unsupported harmony data: " + ", ".join(sorted(unsupported_harmony)))
                kind = _child(child, "kind")
                chord_text = None if kind is None else kind.get("text")
                if not chord_text:
                    root_node = _child(child, "root")
                    root_step = None if root_node is None else _text(root_node, "root-step")
                    root_alter = 0 if root_node is None else int(_text(root_node, "root-alter", "0") or "0")
                    kind_value = None if kind is None else (kind.text or "").strip()
                    if root_step:
                        suffix = "" if kind_value in {None, "major"} else kind_value
                        chord_text = root_step + ("#" if root_alter > 0 else "b" if root_alter < 0 else "") + suffix
                if not chord_text:
                    raise UnsupportedMusicXMLFeature("Harmony element has no supported textual chord label")
                pending_chords.append(chord_text)
            elif tag == "barline":
                location = child.get("location", "right")
                parsed = _parse_barline(child, location)
                style, forward, backward, times, marks = parsed
                if location == "left":
                    left_style = style
                    repeat_forward = repeat_forward or forward
                else:
                    right_style = style
                    repeat_backward = repeat_backward or backward
                if times is not None:
                    repeat_times = times
                endings.extend(marks)
            elif tag == "print":
                if set(child.attrib) - {"new-system", "new-page"} or len(child):
                    raise UnsupportedMusicXMLFeature(
                        "Only MusicXML print new-system/new-page break attributes are modeled."
                    )
                new_system = child.get("new-system", "no")
                new_page = child.get("new-page", "no")
                if new_system not in {"yes", "no"} or new_page not in {"yes", "no"}:
                    raise MusicXMLCodecError("MusicXML print break attributes must be yes/no.")
                if new_system == "yes" or new_page == "yes":
                    encoded_system_breaks[measure_index] = new_page == "yes"
                    has_encoded_system_layout = True
            elif tag in {"sound", "direction", "figured-bass"}:
                raise UnsupportedMusicXMLFeature(f"<{tag}> semantics are not yet modeled")
            else:
                raise UnsupportedMusicXMLFeature(f"Unsupported measure element: <{tag}>")

        if beams_open:
            raise MusicXMLCodecError(f"{measure_id}: beam group has no end marker")
        if pending_chords:
            raise MusicXMLCodecError(f"{measure_id}: harmony could not be anchored to a following note")
        for event, marker in slur_markers:
            number = int(marker.get("number", "1"))
            key = (number, event.staff, event.voice)
            kind = marker.get("type")
            if kind == "start":
                if key in slur_open:
                    raise MusicXMLCodecError(f"Slur {number} starts twice without stopping")
                slur_open[key] = event.event_id
            elif kind == "stop":
                if key not in slur_open:
                    raise MusicXMLCodecError(f"Slur {number} stop has no start")
                score_slurs.append(Slur(f"slur-{len(score_slurs)+1}", slur_open.pop(key), event.event_id, number))
            elif kind != "continue":
                raise MusicXMLCodecError(f"Invalid slur type: {kind}")

        # Close implicit time-modification runs at the measure boundary. An
        # explicit start without a stop is malformed and must not be guessed.
        for key, record in tuplets_open.items():
            if record["explicit"]:
                raise MusicXMLCodecError(f"{measure_id}: explicit tuplet start has no stop")
            if len(record["ids"]) < 2:
                raise MusicXMLCodecError(f"{measure_id}: isolated time-modification has no tuplet group")
            tuplet_groups.append(TupletGroup(
                f"{measure_id}-tuplet{len(tuplet_groups)+1}", tuple(record["ids"]),
                record["actual"], record["normal"], record["number"]
            ))
        measures.append(Measure(
            measure_id=measure_id, source_number=number, events=tuple(events),
            implicit=implicit, time_signature=time_signature, key_signature=key_signature,
            left_barline=left_style, right_barline=right_style, beams=tuple(beams),
            tuplets=tuple(tuplet_groups), chords=tuple(chords), repeat_forward=repeat_forward,
            repeat_backward=repeat_backward, repeat_times=repeat_times, endings=tuple(endings),
        ))

    if not measures:
        raise MusicXMLCodecError("MusicXML part contains no measures")
    if has_encoded_system_layout:
        starts = [0] + [index for index in sorted(encoded_system_breaks) if index > 0]
        starts = sorted(set(starts))
        current_page = 1
        current_order = 0
        for system_index, start_index in enumerate(starts):
            if system_index > 0 and encoded_system_breaks.get(start_index, False):
                current_page += 1
                current_order = 0
            elif system_index > 0:
                current_order += 1
            end_index = starts[system_index + 1] if system_index + 1 < len(starts) else len(measures)
            measure_ids = tuple(item.measure_id for item in measures[start_index:end_index])
            staff_count = max(
                (event.staff for measure in measures[start_index:end_index] for event in measure.events),
                default=1,
            )
            system_id = f"musicxml-p{current_page}-s{current_order + 1}"
            systems.append(StaffSystem(
                system_id, measure_ids, current_page, current_order, staff_count
            ))
            for measure_index in range(start_index, end_index):
                measures[measure_index] = replace(
                    measures[measure_index], source_system_id=system_id
                )
    if slur_open:
        raise MusicXMLCodecError("MusicXML contains slur starts without matching stops")
    if lyric_open:
        raise MusicXMLCodecError("MusicXML contains lyric extender starts without matching stops")

    lyric_spans = tuple(
        LyricSpan(
            f"lyric-span-{index+1}", item["text"], int(item.get("verse_number", 1)),
            tuple(item["ids"]), item.get("syllabic", "single"), "start", item.get("confidence")
        )
        for index, (_measure_index, item) in enumerate(pending_lyric_spans)
    )
    # MusicXML does not reliably encode rendered system/page grouping. Do not
    # invent visual systems; leave them empty for the layout stage to create.
    return ScoreDocument(
        title=title, composer=composer, part_id=part_id, part_name=part_name,
        source_sha256=source_hash, source_uri=source_uri, metadata=score_metadata,
        measures=tuple(measures), systems=tuple(systems), clefs=global_clefs,
        slurs=tuple(score_slurs), lyric_spans=lyric_spans,
    )


def export_musicxml(score: ScoreDocument, *, pretty: bool = True) -> bytes:
    """Export canonical ScoreDocument as one-part MusicXML 4.0 score-partwise."""
    if not score.measures:
        raise MusicXMLCodecError("Cannot export a score with no measures")
    if score.verse_lines:
        raise UnsupportedMusicXMLFeature("Unanchored layout verse lines must be aligned to notes before MusicXML export")
    if any(lyric.extender is not None for measure in score.measures for event in measure.events for lyric in event.lyrics):
        raise UnsupportedMusicXMLFeature("Use ScoreDocument.lyric_spans for multi-note lyric extenders before MusicXML export")
    events_all = [event for measure in score.measures for event in measure.events]
    if not events_all:
        raise MusicXMLCodecError("Cannot export a score with no note or rest events")
    divisions = 1
    for value in [event.duration.quarter_units for event in events_all] + [event.onset for event in events_all]:
        divisions = lcm(divisions, value.denominator)
    if divisions > 1_000_000:
        raise UnsupportedMusicXMLFeature("Exact MusicXML divisions exceed the safe compatibility limit")
    root = ET.Element("score-partwise", {"version": "4.0"})
    if score.title:
        work = ET.SubElement(root, "work")
        ET.SubElement(work, "work-title").text = score.title
    if score.composer or score.source_sha256 or score.source_uri or score.metadata:
        identification = ET.SubElement(root, "identification")
        if score.composer:
            ET.SubElement(identification, "creator", {"type": "composer"}).text = score.composer
        if score.source_sha256 or score.source_uri or score.metadata:
            misc = ET.SubElement(identification, "miscellaneous")
            if score.source_sha256:
                ET.SubElement(misc, "miscellaneous-field", {"name": "source-sha256"}).text = score.source_sha256
            if score.source_uri:
                ET.SubElement(misc, "miscellaneous-field", {"name": "source-uri"}).text = score.source_uri
            for key, value in sorted(score.metadata.items()):
                ET.SubElement(misc, "miscellaneous-field", {"name": f"metadata:{key}"}).text = value
    part_list = ET.SubElement(root, "part-list")
    score_part = ET.SubElement(part_list, "score-part", {"id": score.part_id or "P1"})
    ET.SubElement(score_part, "part-name").text = score.part_name or score.title or "ScoreFlow Part"
    part = ET.SubElement(root, "part", {"id": score.part_id or "P1"})

    slur_starts = defaultdict(list)
    slur_stops = defaultdict(list)
    all_slurs = list(score.slurs)
    for measure in score.measures:
        all_slurs.extend(measure.slurs)
    for slur in all_slurs:
        slur_starts[slur.start_event_id].append(slur)
        slur_stops[slur.end_event_id].append(slur)
    system_by_measure: dict[str, StaffSystem] = {}
    if score.systems:
        for system in score.systems:
            for measure_id in system.measure_ids:
                if measure_id in system_by_measure:
                    raise MusicXMLCodecError("A measure belongs to more than one source system.")
                system_by_measure[measure_id] = system
        if set(system_by_measure) != {item.measure_id for item in score.measures}:
            raise MusicXMLCodecError("Source system mapping must cover every measure before export.")
    for measure_index, measure in enumerate(score.measures):
        measure_node = ET.SubElement(part, "measure", {
            "number": measure.source_number or str(measure_index + 1),
            **({"implicit": "yes"} if measure.implicit else {}),
        })
        attributes = ET.SubElement(measure_node, "attributes")
        ET.SubElement(attributes, "divisions").text = str(divisions)
        if measure.key_signature is not None:
            key_node = ET.SubElement(attributes, "key")
            ET.SubElement(key_node, "fifths").text = str(measure.key_signature.fifths)
            ET.SubElement(key_node, "mode").text = measure.key_signature.mode
        if measure.time_signature is not None:
            time_attrs = {} if measure.time_signature.symbol is None else {"symbol": str(measure.time_signature.symbol)}
            time_node = ET.SubElement(attributes, "time", time_attrs)
            ET.SubElement(time_node, "beats").text = str(measure.time_signature.numerator)
            ET.SubElement(time_node, "beat-type").text = str(measure.time_signature.denominator)
        if measure_index == 0:
            for staff, clef in sorted(score.clefs.items()):
                clef_node = ET.SubElement(attributes, "clef", {"number": str(staff)})
                ET.SubElement(clef_node, "sign").text = clef.sign.value
                ET.SubElement(clef_node, "line").text = str(clef.line)
                if clef.octave_change:
                    ET.SubElement(clef_node, "clef-octave-change").text = str(clef.octave_change)

        if measure_index > 0 and measure.measure_id in system_by_measure:
            current_system = system_by_measure[measure.measure_id]
            previous_system = system_by_measure[score.measures[measure_index - 1].measure_id]
            if current_system.system_id != previous_system.system_id:
                print_attributes = {"new-system": "yes"}
                if current_system.source_page != previous_system.source_page:
                    print_attributes["new-page"] = "yes"
                ET.SubElement(measure_node, "print", print_attributes)

        # Export each voice/staff lane separately, using backup/forward to keep
        # the event onset timeline exact and independent.
        lanes = defaultdict(list)
        for event in measure.events:
            lanes[(event.staff, event.voice)].append(event)
        current_measure_cursor = Fraction(0)
        chord_lookup = defaultdict(list)
        for chord in measure.chords:
            if chord.anchor_event_id:
                chord_lookup[chord.anchor_event_id].append(chord)
        lyric_spans_by_event = defaultdict(list)
        for span in score.lyric_spans:
            for position, event_id in enumerate(span.event_ids):
                lyric_spans_by_event[event_id].append((span, position))
        tuplet_by_event = defaultdict(list)
        for tuplet in measure.tuplets:
            for event_id in tuplet.event_ids:
                tuplet_by_event[event_id].append(tuplet)
        beam_by_event = defaultdict(list)
        for beam in measure.beams:
            states = beam.states or tuple(
                ["begin"] + ["continue"] * max(0, len(beam.event_ids) - 2) + ["end"]
            )
            for event_id, state in zip(beam.event_ids, states):
                beam_by_event[event_id].append((beam.level, state))

        for lane_index, ((staff, voice), lane_events) in enumerate(sorted(lanes.items())):
            if lane_index:
                back = current_measure_cursor
                if back > 0:
                    backup = ET.SubElement(measure_node, "backup")
                    ET.SubElement(backup, "duration").text = str(back * divisions)
                current_measure_cursor = Fraction(0)
            lane_events = sorted(lane_events, key=lambda item: (item.onset, item.chord_tone, item.event_id))
            lane_cursor = Fraction(0)
            seen_onsets = set()
            for event in lane_events:
                if event.onset < lane_cursor and not event.chord_tone:
                    raise MusicXMLCodecError(
                        f"Events overlap in voice {voice}, staff {staff}; model needs an explicit chord relation"
                    )
                if event.onset > lane_cursor:
                    forward = ET.SubElement(measure_node, "forward")
                    ET.SubElement(forward, "duration").text = str((event.onset - lane_cursor) * divisions)
                    lane_cursor = event.onset
                if event.chord_tone and event.onset not in seen_onsets:
                    raise MusicXMLCodecError("A chord-tone event has no earlier base note at the same onset")
                for chord in chord_lookup[event.event_id]:
                    harmony = ET.SubElement(measure_node, "harmony")
                    kind = ET.SubElement(harmony, "kind", {"text": chord.text})
                    kind.text = "other"
                note = ET.SubElement(measure_node, "note")
                if event.chord_tone:
                    ET.SubElement(note, "chord")
                if event.is_rest:
                    rest_attrs = {"measure": "yes"} if event.measure_rest else {}
                    ET.SubElement(note, "rest", rest_attrs)
                else:
                    pitch = ET.SubElement(note, "pitch")
                    ET.SubElement(pitch, "step").text = event.pitch.step
                    if event.pitch.alter:
                        ET.SubElement(pitch, "alter").text = _fraction_text(event.pitch.alter)
                    ET.SubElement(pitch, "octave").text = str(event.pitch.octave)
                duration = event.duration.quarter_units * divisions
                if duration.denominator != 1:
                    raise MusicXMLCodecError("Internal exact divisions calculation failed")
                ET.SubElement(note, "duration").text = str(duration.numerator)
                if event.tie_stop:
                    ET.SubElement(note, "tie", {"type": "stop"})
                if event.tie_start:
                    ET.SubElement(note, "tie", {"type": "start"})
                ET.SubElement(note, "voice").text = event.voice
                if event.notated_type:
                    ET.SubElement(note, "type").text = event.notated_type
                for _ in range(event.dots):
                    ET.SubElement(note, "dot")
                if event.accidental:
                    ET.SubElement(note, "accidental").text = _ACCIDENTAL_OUT[event.accidental]
                for tuplet in tuplet_by_event[event.event_id]:
                    if _child(note, "time-modification") is None:
                        tm = ET.SubElement(note, "time-modification")
                        ET.SubElement(tm, "actual-notes").text = str(tuplet.actual_notes)
                        ET.SubElement(tm, "normal-notes").text = str(tuplet.normal_notes)
                ET.SubElement(note, "staff").text = str(event.staff)
                for level, state in sorted(beam_by_event[event.event_id]):
                    ET.SubElement(note, "beam", {"number": str(level)}).text = state

                notations = None
                def notation_node():
                    nonlocal notations
                    if notations is None:
                        notations = ET.SubElement(note, "notations")
                    return notations
                if event.tie_stop:
                    ET.SubElement(notation_node(), "tied", {"type": "stop"})
                if event.tie_start:
                    ET.SubElement(notation_node(), "tied", {"type": "start"})
                for slur in slur_stops[event.event_id]:
                    ET.SubElement(notation_node(), "slur", {"type": "stop", "number": str(slur.number)})
                for slur in slur_starts[event.event_id]:
                    ET.SubElement(notation_node(), "slur", {"type": "start", "number": str(slur.number)})
                for tuplet in tuplet_by_event[event.event_id]:
                    if event.event_id == tuplet.event_ids[0]:
                        ET.SubElement(notation_node(), "tuplet", {"type": "start", "number": str(tuplet.number)})
                    if event.event_id == tuplet.event_ids[-1]:
                        ET.SubElement(notation_node(), "tuplet", {"type": "stop", "number": str(tuplet.number)})
                if event.articulations:
                    articulation_parent = ET.SubElement(notation_node(), "articulations")
                    supported = {"accent", "strong-accent", "staccato", "tenuto", "detached-legato",
                                 "staccatissimo", "spiccato", "scoop", "plop", "doit", "falloff",
                                 "breath-mark", "caesura", "stress", "unstress"}
                    for articulation in event.articulations:
                        if articulation not in supported:
                            raise UnsupportedMusicXMLFeature(f"Unsupported articulation: {articulation}")
                        ET.SubElement(articulation_parent, articulation)
                for lyric in event.lyrics:
                    lyric_node = ET.SubElement(note, "lyric", {"number": str(lyric.verse_number)})
                    ET.SubElement(lyric_node, "syllabic").text = lyric.syllabic
                    ET.SubElement(lyric_node, "text").text = lyric.text
                    if lyric.extender:
                        ET.SubElement(lyric_node, "extend", {"type": lyric.extender})
                for span, position in lyric_spans_by_event[event.event_id]:
                    lyric_node = ET.SubElement(note, "lyric", {"number": str(span.verse_number)})
                    if position == 0:
                        ET.SubElement(lyric_node, "syllabic").text = span.syllabic
                        ET.SubElement(lyric_node, "text").text = span.text
                        ET.SubElement(lyric_node, "extend", {"type": "start"})
                    else:
                        ET.SubElement(lyric_node, "extend", {
                            "type": "stop" if position == len(span.event_ids) - 1 else "continue"
                        })
                if not event.chord_tone:
                    lane_cursor = event.onset + event.duration.quarter_units
                seen_onsets.add(event.onset)
            current_measure_cursor = max(current_measure_cursor, lane_cursor)

        # Repeat and ending markers are attached to barline boundaries.
        left_markers = [e for e in measure.endings if e.location == "left"]
        right_markers = [e for e in measure.endings if e.location == "right"]
        if measure.left_barline != BarlineStyle.REGULAR or measure.repeat_forward or left_markers:
            barline = ET.SubElement(measure_node, "barline", {"location": "left"})
            ET.SubElement(barline, "bar-style").text = _BAR_OUT[measure.left_barline]
            for ending in left_markers:
                ET.SubElement(barline, "ending", {"number": ending.number, "type": ending.type.value})
            if measure.repeat_forward:
                forward_attrs = {"direction": "forward"}
                if measure.repeat_times is not None:
                    forward_attrs["times"] = str(measure.repeat_times)
                ET.SubElement(barline, "repeat", forward_attrs)
        if measure.right_barline != BarlineStyle.REGULAR or measure.repeat_backward or right_markers:
            barline = ET.SubElement(measure_node, "barline", {"location": "right"})
            ET.SubElement(barline, "bar-style").text = _BAR_OUT[measure.right_barline]
            for ending in right_markers:
                ET.SubElement(barline, "ending", {"number": ending.number, "type": ending.type.value})
            if measure.repeat_backward:
                attrs = {"direction": "backward"}
                if measure.repeat_times is not None:
                    attrs["times"] = str(measure.repeat_times)
                ET.SubElement(barline, "repeat", attrs)

    # XML attributes are strings by definition. Normalize at the serialization
    # boundary so a typed number supplied by a caller cannot break XML output.
    for element in root.iter():
        element.attrib = {str(key): str(value) for key, value in element.attrib.items()}
    if pretty:
        ET.indent(root, space="  ")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
