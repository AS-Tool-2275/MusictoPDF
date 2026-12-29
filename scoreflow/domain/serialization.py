"""Deterministic JSON-compatible serialization for canonical score data."""
from __future__ import annotations

from fractions import Fraction
from typing import Any, Mapping

from .models import (
    Accidental, BarlineStyle, BeamGroup, ChordSymbol, Clef, ClefSign, EndingMark, EndingType,
    Duration, KeySignature, LyricSpan, LyricSyllable, Measure, NoteEvent,
    Pitch, ScoreDocument, Slur, StaffSystem, TimeSignature, TupletGroup,
    VerseTextLine,
)


def _fraction(data: Mapping[str, Any]) -> Fraction:
    return Fraction(int(data["numerator"]), int(data["denominator"]))


def score_from_dict(data: Mapping[str, Any]) -> ScoreDocument:
    """Rebuild a canonical score from ScoreDocument.to_dict() output.

    The function rejects missing or malformed required fields via constructors
    and does not infer missing notation semantics.
    """
    clefs = {
        int(staff): Clef(ClefSign(value["sign"]), int(value["line"]), int(value.get("octave_change", 0)))
        for staff, value in data.get("clefs", {}).items()
    }
    measures = []
    for raw_measure in data.get("measures", []):
        events = []
        for raw_event in raw_measure.get("events", []):
            raw_pitch = raw_event.get("pitch")
            pitch = None if raw_pitch is None else Pitch(
                raw_pitch["step"], int(raw_pitch["octave"]), _fraction(raw_pitch["alter"])
            )
            raw_duration = raw_event["duration"]["quarter_units"]
            lyrics = tuple(LyricSyllable(
                text=item["text"], verse_number=int(item["verse_number"]),
                syllabic=item.get("syllabic", "single"), extender=item.get("extender"),
                source_confidence=item.get("source_confidence"),
            ) for item in raw_event.get("lyrics", []))
            events.append(NoteEvent(
                event_id=raw_event["event_id"],
                duration=Duration(_fraction(raw_duration)),
                pitch=pitch,
                is_rest=bool(raw_event.get("is_rest", False)),
                voice=raw_event.get("voice", "1"),
                staff=int(raw_event.get("staff", 1)),
                tie_start=bool(raw_event.get("tie_start", False)),
                tie_stop=bool(raw_event.get("tie_stop", False)),
                articulations=tuple(raw_event.get("articulations", [])),
                lyrics=lyrics,
                accidental=None if raw_event.get("accidental") is None else Accidental(raw_event["accidental"]),
                onset=Fraction(0) if raw_event.get("onset") is None else _fraction(raw_event["onset"]),
                notated_type=raw_event.get("notated_type"),
                dots=int(raw_event.get("dots", 0)),
                chord_tone=bool(raw_event.get("chord_tone", False)),
                measure_rest=bool(raw_event.get("measure_rest", False)),
            ))
        raw_time = raw_measure.get("time_signature")
        time_signature = None if raw_time is None else TimeSignature(
            int(raw_time["numerator"]), int(raw_time["denominator"]), raw_time.get("symbol")
        )
        raw_key = raw_measure.get("key_signature")
        key_signature = None if raw_key is None else KeySignature(
            int(raw_key["fifths"]), raw_key.get("mode", "major")
        )
        measures.append(Measure(
            measure_id=raw_measure["measure_id"],
            source_number=raw_measure.get("source_number", ""),
            events=tuple(events),
            implicit=bool(raw_measure.get("implicit", False)),
            source_system_id=raw_measure.get("source_system_id"),
            time_signature=time_signature,
            key_signature=key_signature,
            left_barline=BarlineStyle(raw_measure.get("left_barline", "regular")),
            right_barline=BarlineStyle(raw_measure.get("right_barline", "regular")),
            beams=tuple(BeamGroup(item["group_id"], tuple(item["event_ids"]), int(item.get("level", 1)), tuple(item.get("states", [])))
                        for item in raw_measure.get("beams", [])),
            tuplets=tuple(TupletGroup(item["group_id"], tuple(item["event_ids"]),
                                      int(item["actual_notes"]), int(item["normal_notes"]), int(item.get("number", 1)))
                          for item in raw_measure.get("tuplets", [])),
            slurs=tuple(Slur(item["slur_id"], item["start_event_id"], item["end_event_id"],
                             int(item.get("number", 1))) for item in raw_measure.get("slurs", [])),
            chords=tuple(ChordSymbol(item["symbol_id"], item["text"], item.get("anchor_event_id"),
                                     int(item.get("source_order", 0)))
                         for item in raw_measure.get("chords", [])),
            repeat_forward=bool(raw_measure.get("repeat_forward", False)),
            repeat_backward=bool(raw_measure.get("repeat_backward", False)),
            repeat_times=raw_measure.get("repeat_times"),
            endings=tuple(EndingMark(item["number"], EndingType(item["type"]), item.get("location", "right"))
                          for item in raw_measure.get("endings", [])),
        ))
    systems = tuple(StaffSystem(
        item["system_id"], tuple(item.get("measure_ids", [])),
        int(item["source_page"]), int(item["source_order"]), int(item.get("staff_count", 1))
    ) for item in data.get("systems", []))
    verse_lines = tuple(VerseTextLine(
        int(item["verse_number"]), item["system_id"], item["text"], int(item["source_order"])
    ) for item in data.get("verse_lines", []))
    lyric_spans = tuple(LyricSpan(
        item["span_id"], item["text"], int(item["verse_number"]), tuple(item["event_ids"]),
        item.get("syllabic", "single"), item.get("extender"), item.get("source_confidence")
    ) for item in data.get("lyric_spans", []))
    score_slurs = tuple(Slur(
        item["slur_id"], item["start_event_id"], item["end_event_id"], int(item.get("number", 1))
    ) for item in data.get("score_slurs", []))
    return ScoreDocument(
        title=data.get("title", ""),
        measures=tuple(measures),
        systems=systems,
        verse_lines=verse_lines,
        source_uri=data.get("source_uri"),
        metadata=data.get("metadata", {}),
        composer=data.get("composer"),
        part_id=data.get("part_id"),
        part_name=data.get("part_name"),
        source_sha256=data.get("source_sha256"),
        clefs=clefs,
        lyric_spans=lyric_spans,
        slurs=score_slurs,
    )
