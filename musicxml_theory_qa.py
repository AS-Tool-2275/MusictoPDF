#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Music-theory preflight for clef-aware MusicXML staff 1/2 analysis."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from lxml import etree


def _local(node: etree._Element) -> str:
    if isinstance(node.tag, str):
        return etree.QName(node).localname
    if isinstance(node, etree._Comment):
        return "#comment"
    if isinstance(node, etree._ProcessingInstruction):
        return "#processing-instruction"
    return "#non-element"


def _child(node: etree._Element, name: str) -> etree._Element | None:
    return next((item for item in node if _local(item) == name), None)


def _text(node: etree._Element | None, default: str = "") -> str:
    return (node.text or "").strip() if node is not None else default


def _analyze_beaming(root: etree._Element) -> dict[str, Any]:
    """Audit explicit MusicXML beams without guessing missing beam groups.

    Beam level 1 represents eighth-note beams, level 2 sixteenth-note beams,
    level 3 thirty-second-note beams, and so on. An isolated short note may
    legitimately remain flagged, so missing beams are advisory, not errors.
    """
    max_beam_level_by_type = {
        "eighth": 1,
        "16th": 2,
        "32nd": 3,
        "64th": 4,
        "128th": 5,
        "256th": 6,
        "512th": 7,
        "1024th": 8,
    }
    valid_values = {
        "begin", "continue", "end", "forward hook", "backward hook",
    }
    level_groups: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []
    note_type_counts: dict[str, int] = {}
    unbeamed_short_notes: list[dict[str, Any]] = []
    explicit_beamed_note_count = 0

    for part_index, part in enumerate((x for x in root if _local(x) == "part"), 1):
        part_id = part.get("id", str(part_index))
        for measure_index, measure in enumerate((x for x in part if _local(x) == "measure"), 1):
            measure_no = measure.get("number", str(measure_index))
            active: dict[tuple[str, str, int], dict[str, Any]] = {}

            for note_index, note in enumerate((x for x in measure if _local(x) == "note"), 1):
                note_type = _text(_child(note, "type"))
                if note_type:
                    note_type_counts[note_type] = note_type_counts.get(note_type, 0) + 1
                staff = _text(_child(note, "staff"), "1")
                voice = _text(_child(note, "voice"), "1")
                beam_nodes = [x for x in note if _local(x) == "beam"]
                if note_type in max_beam_level_by_type and not beam_nodes:
                    unbeamed_short_notes.append({
                        "part": part_id,
                        "measure": measure_no,
                        "note_index": note_index,
                        "staff": int(staff) if staff.isdigit() else staff,
                        "voice": voice,
                        "type": note_type,
                        "expected_max_beam_level": max_beam_level_by_type[note_type],
                        "note": "An isolated short note may correctly use flags; review only in rhythmic context.",
                    })
                if beam_nodes:
                    explicit_beamed_note_count += 1

                seen_levels: set[int] = set()
                for beam in beam_nodes:
                    raw_level = beam.get("number", "1")
                    raw_value = _text(beam)
                    try:
                        level = int(raw_level)
                    except (TypeError, ValueError):
                        issues.append({
                            "code": "invalid_beam_level",
                            "part": part_id, "measure": measure_no,
                            "note_index": note_index, "number": raw_level,
                        })
                        continue
                    if level < 1 or level > 8:
                        issues.append({
                            "code": "unsupported_beam_level",
                            "part": part_id, "measure": measure_no,
                            "note_index": note_index, "number": level,
                        })
                        continue
                    if level in seen_levels:
                        issues.append({
                            "code": "duplicate_beam_level_on_note",
                            "part": part_id, "measure": measure_no,
                            "note_index": note_index, "number": level,
                        })
                    seen_levels.add(level)
                    if raw_value not in valid_values:
                        issues.append({
                            "code": "invalid_beam_value",
                            "part": part_id, "measure": measure_no,
                            "note_index": note_index, "number": level,
                            "value": raw_value,
                        })
                        continue

                    max_level = max_beam_level_by_type.get(note_type)
                    if max_level is not None and level > max_level:
                        issues.append({
                            "code": "beam_level_exceeds_note_value",
                            "part": part_id, "measure": measure_no,
                            "note_index": note_index, "type": note_type,
                            "beam_level": level, "maximum_for_type": max_level,
                        })

                    key = (staff, voice, level)
                    if raw_value == "begin":
                        if key in active:
                            issues.append({
                                "code": "beam_begin_before_previous_group_ended",
                                "part": part_id, "measure": measure_no,
                                "note_index": note_index, "staff": staff,
                                "voice": voice, "beam_level": level,
                            })
                        active[key] = {
                            "part": part_id, "measure": measure_no,
                            "staff": int(staff) if staff.isdigit() else staff,
                            "voice": voice, "beam_level": level,
                            "start_note_index": note_index,
                            "end_note_index": note_index,
                            "note_count": 1,
                        }
                    elif raw_value == "continue":
                        if key not in active:
                            issues.append({
                                "code": "beam_continue_without_begin",
                                "part": part_id, "measure": measure_no,
                                "note_index": note_index, "staff": staff,
                                "voice": voice, "beam_level": level,
                            })
                        else:
                            active[key]["end_note_index"] = note_index
                            active[key]["note_count"] += 1
                    elif raw_value == "end":
                        if key not in active:
                            issues.append({
                                "code": "beam_end_without_begin",
                                "part": part_id, "measure": measure_no,
                                "note_index": note_index, "staff": staff,
                                "voice": voice, "beam_level": level,
                            })
                        else:
                            group = active.pop(key)
                            group["end_note_index"] = note_index
                            group["note_count"] += 1
                            group["status"] = "complete"
                            level_groups.append(group)
                    else:
                        # Hooks are valid partial secondary beams and do not
                        # open or close a continuous beam group.
                        level_groups.append({
                            "part": part_id, "measure": measure_no,
                            "staff": int(staff) if staff.isdigit() else staff,
                            "voice": voice, "beam_level": level,
                            "start_note_index": note_index,
                            "end_note_index": note_index,
                            "note_count": 1,
                            "status": raw_value,
                        })

            for (_, _, level), group in active.items():
                issues.append({
                    "code": "beam_group_not_closed_in_measure",
                    **group,
                    "beam_level": level,
                })

    # A secondary beam must never appear without its primary beam on the same
    # note. This catches malformed 16th/32nd beam structures without imposing
    # a one-size-fits-all beaming pattern on the music.
    for part_index, part in enumerate((x for x in root if _local(x) == "part"), 1):
        part_id = part.get("id", str(part_index))
        for measure_index, measure in enumerate((x for x in part if _local(x) == "measure"), 1):
            for note_index, note in enumerate((x for x in measure if _local(x) == "note"), 1):
                levels = set()
                for beam in (x for x in note if _local(x) == "beam"):
                    try:
                        levels.add(int(beam.get("number", "1")))
                    except (TypeError, ValueError):
                        continue
                for level in sorted(x for x in levels if x > 1):
                    if any(lower not in levels for lower in range(1, level)):
                        issues.append({
                            "code": "secondary_beam_without_primary_level",
                            "part": part_id,
                            "measure": measure.get("number", str(measure_index + 1)),
                            "note_index": note_index,
                            "beam_level": level,
                            "present_levels": sorted(levels),
                        })

    return {
        "status": "REVIEW" if issues else "PASS",
        "note_type_counts": note_type_counts,
        "explicit_beamed_note_count": explicit_beamed_note_count,
        "beam_level_group_count": len(level_groups),
        "complete_beam_group_count": sum(1 for item in level_groups if item.get("status") == "complete"),
        "beam_groups": level_groups,
        "un_beamed_short_note_count": len(unbeamed_short_notes),
        "un_beamed_short_notes": unbeamed_short_notes[:100],
        "issues": issues,
        "principles": [
            "Beam level 1 is the primary eighth-note beam; level 2 is the sixteenth-note beam; each shorter written value adds one level.",
            "Two sixteenth notes in one rhythmic group normally carry two parallel beam levels between the notes.",
            "Beam grouping follows meter, beat/subdivision, phrase and voice; adjacency alone is not enough to infer a beam.",
            "An isolated eighth/sixteenth note may correctly use a flag and is not automatically an error.",
            "This audit checks explicit beam structure only; it never invents or rewrites beams, stems or note durations.",
        ],
    }


def _analyze_notation_relationships(root: etree._Element) -> dict[str, Any]:
    """Audit tie/slur/tuplet notation without rewriting musical content.

    Cursor positions from note, backup and forward events establish musical
    order. Slur number-level reuse, however, is defined in MusicXML document
    order: a cross-staff stop may appear before its start in the XML, and the
    same number may then be reused for other slurs that overlap in score time.
    """
    allowed_types = {
        "tie": {"start", "stop"},
        "tied": {"start", "stop", "continue", "let-ring"},
        "slur": {"start", "stop", "continue"},
        "tuplet": {"start", "stop"},
    }
    counts = {"tie": 0, "tied": 0, "slur": 0, "tuplet": 0, "time_modification": 0}
    issues: list[dict[str, Any]] = []
    boundary_markers: list[dict[str, Any]] = []
    active: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    score_ordered_markers: list[tuple[tuple[int, int, int, int, int], int, str, etree._Element, tuple[Any, ...], dict[str, Any]]] = []
    slur_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    sequence = 0

    def location_for(part_id: str, measure_no: str, note_index: int,
                     voice: str, staff: str, position: int) -> dict[str, Any]:
        return {
            "part": part_id,
            "measure": measure_no,
            "note_index": note_index,
            "voice": voice,
            "staff": staff,
            "cursor_position": position,
        }

    def consume(kind: str, marker: etree._Element, key: tuple[Any, ...],
                location: dict[str, Any]) -> None:
        mark_type = marker.get("type", "")
        counts[kind] += 1
        if mark_type not in allowed_types[kind]:
            issues.append({
                "code": f"invalid_{kind}_type",
                **location,
                "value": mark_type,
                "number": marker.get("number", "1"),
            })
            return
        if mark_type == "let-ring":
            return
        if mark_type == "start":
            active.setdefault(key, []).append(location)
        elif mark_type == "stop":
            stack = active.get(key)
            if stack:
                stack.pop()
                if not stack:
                    active.pop(key, None)
            else:
                boundary_markers.append({
                    "code": f"{kind}_stop_without_visible_start",
                    **location,
                    "number": key[-2],
                    "advisory": True,
                })
        elif mark_type == "continue" and not active.get(key):
            boundary_markers.append({
                "code": f"{kind}_continue_without_visible_start",
                **location,
                "number": key[-2],
                "advisory": True,
            })

    for part_index, part in enumerate(
        (node for node in root if _local(node) == "part"), 1
    ):
        part_id = part.get("id", str(part_index))
        for measure_index, measure in enumerate(
            (node for node in part if _local(node) == "measure"), 1
        ):
            measure_no = measure.get("number", str(measure_index))
            cursor = 0
            note_index = 0
            for event_index, event in enumerate(measure, 1):
                event_kind = _local(event)
                if event_kind == "backup":
                    duration_text = _text(_child(event, "duration"))
                    if duration_text.isdigit():
                        cursor -= int(duration_text)
                    continue
                if event_kind == "forward":
                    duration_text = _text(_child(event, "duration"))
                    if duration_text.isdigit():
                        cursor += int(duration_text)
                    continue
                if event_kind != "note":
                    continue

                note_index += 1
                voice = _text(_child(event, "voice"), "1")
                staff = _text(_child(event, "staff"), "1")
                duration_text = _text(_child(event, "duration"))
                duration = int(duration_text) if duration_text.isdigit() else 0
                is_chord_member = _child(event, "chord") is not None
                is_grace = _child(event, "grace") is not None
                onset = cursor - duration if is_chord_member else cursor
                if not is_chord_member and not is_grace:
                    cursor += duration

                pitch = _child(event, "pitch")
                pitch_key = (
                    _text(_child(pitch, "step")),
                    _text(_child(pitch, "alter"), "0"),
                    _text(_child(pitch, "octave")),
                ) if pitch is not None else None
                location = location_for(part_id, measure_no, note_index, voice, staff, onset)
                score_order = (part_index, measure_index, onset, event_index, sequence)
                document_order = (part_index, measure_index, event_index, sequence)

                modification = _child(event, "time-modification")
                if modification is not None:
                    counts["time_modification"] += 1
                    actual_text = _text(_child(modification, "actual-notes"))
                    normal_text = _text(_child(modification, "normal-notes"))
                    valid = (
                        actual_text.isdigit()
                        and normal_text.isdigit()
                        and int(actual_text) > 0
                        and int(normal_text) > 0
                    )
                    if not valid:
                        issues.append({
                            "code": "invalid_time_modification_ratio",
                            **location,
                            "actual_notes": actual_text or None,
                            "normal_notes": normal_text or None,
                        })

                for marker in (child for child in event if _local(child) == "tie"):
                    key = (
                        "tie", part_id, voice, pitch_key, "1",
                        marker.get("time-only", ""),
                    )
                    score_ordered_markers.append(
                        (score_order, sequence, "tie", marker, key, location)
                    )
                    sequence += 1

                for notation_group in (child for child in event if _local(child) == "notations"):
                    for marker in notation_group:
                        kind = _local(marker)
                        if kind not in {"tied", "slur", "tuplet"}:
                            continue
                        number = marker.get("number", "1")
                        time_only = marker.get("time-only", "")
                        if kind == "slur":
                            slur_groups.setdefault((part_id, number), []).append({
                                "marker": marker,
                                "type": marker.get("type", ""),
                                "location": location,
                                "score_order": score_order,
                                "document_order": document_order,
                                "sequence": sequence,
                            })
                        elif kind == "tied":
                            key = (
                                "tied", part_id, voice, pitch_key, number, time_only
                            )
                            score_ordered_markers.append(
                                (score_order, sequence, kind, marker, key, location)
                            )
                        else:
                            key = ("tuplet", part_id, voice, number, time_only)
                            score_ordered_markers.append(
                                (score_order, sequence, kind, marker, key, location)
                            )
                        sequence += 1

    # Playback ties, tied marks and tuplets are checked in score order.
    for _, _, kind, marker, key, location in sorted(
        score_ordered_markers, key=lambda item: (item[0], item[1])
    ):
        consume(kind, marker, key, location)

    # MusicXML number-levels distinguish simultaneous objects in document order,
    # not score order. Pair adjacent opposite endpoints in document order first,
    # then verify that their musical start/stop positions are correctly ordered.
    slur_pairings: list[dict[str, Any]] = []
    for (part_id, number), records in slur_groups.items():
        records.sort(key=lambda item: (item["document_order"], item["sequence"]))
        endpoints = []
        continues = []
        for record in records:
            mark_type = record["type"]
            counts["slur"] += 1
            if mark_type not in allowed_types["slur"]:
                issues.append({
                    "code": "invalid_slur_type",
                    **record["location"],
                    "value": mark_type,
                    "number": number,
                })
            elif mark_type == "continue":
                continues.append(record)
            else:
                endpoints.append(record)

        pending = None
        pairs_for_group: list[dict[str, Any]] = []
        for endpoint in endpoints:
            if pending is None:
                pending = endpoint
                continue
            if endpoint["type"] == pending["type"]:
                issues.append({
                    "code": "overlapping_slur_number_in_document_order",
                    "part": part_id,
                    "number": number,
                    "first_marker": pending["type"],
                    "second_marker": endpoint["type"],
                    "first": pending["location"],
                    "second": endpoint["location"],
                })
                boundary_markers.append({
                    "code": "slur_number_reused_before_endpoint_pair_completed",
                    **pending["location"],
                    "number": number,
                    "advisory": True,
                })
                pending = endpoint
                continue

            start_record = pending if pending["type"] == "start" else endpoint
            stop_record = pending if pending["type"] == "stop" else endpoint
            pair = {
                "kind": "slur",
                "part": part_id,
                "number": number,
                "start": start_record["location"],
                "stop": stop_record["location"],
                "xml_order_reversed": (
                    start_record["document_order"] > stop_record["document_order"]
                ),
                "continues": [],
                "_start_score_order": start_record["score_order"],
                "_stop_score_order": stop_record["score_order"],
            }
            if start_record["score_order"] > stop_record["score_order"]:
                issues.append({
                    "code": "slur_start_after_stop_in_musical_order",
                    "part": part_id,
                    "number": number,
                    "start": start_record["location"],
                    "stop": stop_record["location"],
                })
            pairs_for_group.append(pair)
            slur_pairings.append(pair)
            pending = None

        if pending is not None:
            boundary_markers.append({
                "code": (
                    "slur_start_without_visible_stop"
                    if pending["type"] == "start"
                    else "slur_stop_without_visible_start"
                ),
                **pending["location"],
                "number": number,
                "advisory": True,
            })

        for continuation in continues:
            matching_pairs = [
                pair for pair in pairs_for_group
                if pair["_start_score_order"] <= continuation["score_order"]
                <= pair["_stop_score_order"]
            ]
            if len(matching_pairs) == 1:
                matching_pairs[0]["continues"].append(continuation["location"])
            elif not matching_pairs:
                boundary_markers.append({
                    "code": "slur_continue_without_visible_pair",
                    **continuation["location"],
                    "number": number,
                    "advisory": True,
                })
            else:
                issues.append({
                    "code": "slur_continue_ambiguous_number_reuse",
                    **continuation["location"],
                    "number": number,
                    "candidate_pair_count": len(matching_pairs),
                })

    for pair in slur_pairings:
        pair.pop("_start_score_order", None)
        pair.pop("_stop_score_order", None)

    for key, locations in active.items():
        kind = key[0]
        for location in locations:
            boundary_markers.append({
                "code": f"{kind}_start_without_visible_stop",
                **location,
                "number": key[-2],
                "advisory": True,
            })

    return {
        "counts": counts,
        "boundary_markers": boundary_markers,
        "issues": issues,
        "slur_pairings": slur_pairings,
        "principles": [
            "Playback tie and engraved tied/slur/tuplet notation are analyzed separately.",
            "Playback ties and tied/tuplet marks are tracked by part, voice, pitch where relevant, number, and repeat applicability; staff changes do not break a cross-staff relationship.",
            "Slur number-level reuse is resolved in XML document order, as required by MusicXML, then start/stop correctness is checked in musical cursor order.",
            "Slur endpoints may be serialized in reverse XML order and the same number may be reused for different slurs when they do not overlap in XML document order.",
            "Unmatched boundary markers are advisory because source excerpts may omit surrounding measures.",
            "Invalid marker types, overlapping reuse of a number before its endpoint pair is complete, and start-after-stop musical order are REVIEW issues.",
            "This audit is read-only and never adds, removes, pairs, or changes musical notation.",
        ],
        "music_content_modified": False,
    }


def analyze_musicxml_theory(musicxml_path: str | Path) -> dict[str, Any]:
    """Summarize clef, key, meter, staff assignment and accidental theory without editing notes.

    Staff 1 and staff 2 are analyzed independently. Key signatures are converted
    to the conventional circle-of-fifths alteration map; explicit accidentals
    are tracked within each measure. The report is diagnostic only: it never
    rewrites a pitch, duration, rest, tie, or key signature.
    """
    path = Path(musicxml_path)
    root = etree.parse(
        str(path),
        etree.XMLParser(resolve_entities=False, no_network=True, recover=False),
    ).getroot()
    if _local(root) != "score-partwise":
        raise ValueError("MusicXML theory preflight requires score-partwise input.")

    sharp_order = ["F", "C", "G", "D", "A", "E", "B"]
    flat_order = ["B", "E", "A", "D", "G", "C", "F"]
    staff_data: dict[tuple[str, str], dict[str, Any]] = {}
    issues: list[dict[str, Any]] = []

    for part_index, part in enumerate((x for x in root if _local(x) == "part"), 1):
        part_id = part.get("id", str(part_index))
        measures = [x for x in part if _local(x) == "measure"]
        for measure_index, measure in enumerate(measures):
            attributes = _child(measure, "attributes")
            declared_staffs = {
                _text(_child(note, "staff"), "1")
                for note in measure if _local(note) == "note"
            }
            if attributes is not None:
                declared_staffs.update(
                    node.get("number", "1")
                    for node in attributes
                    if _local(node) in {"clef", "key", "time"}
                )
            for staff_no in declared_staffs:
                staff_data.setdefault((part_id, staff_no), {
                    "part": part_id, "staff": int(staff_no), "clef": None,
                    "key_fifths": None, "key_mode": None, "meter": None,
                    "note_count": 0, "pitched_note_count": 0,
                    "explicit_accidental_count": 0, "measure_count": len(measures),
                })
            if attributes is not None:
                for clef in (x for x in attributes if _local(x) == "clef"):
                    staff_no = clef.get("number", "1")
                    item = staff_data.setdefault((part_id, staff_no), {
                        "part": part_id, "staff": int(staff_no), "clef": None,
                        "key_fifths": None, "key_mode": None, "meter": None,
                        "note_count": 0, "pitched_note_count": 0,
                        "explicit_accidental_count": 0, "measure_count": len(measures),
                    })
                    sign = _text(_child(clef, "sign"))
                    line = _text(_child(clef, "line"))
                    octave_change = _text(_child(clef, "clef-octave-change"), "0")
                    item["clef"] = {"sign": sign, "line": int(line) if line.isdigit() else None,
                                    "octave_change": int(octave_change) if octave_change.lstrip("-").isdigit() else 0}
                for key in (x for x in attributes if _local(x) == "key"):
                    fifths_text = _text(_child(key, "fifths"))
                    mode = _text(_child(key, "mode"), "major")
                    key_staff = key.get("number")
                    targets = [
                        item for (pid, staff_no), item in staff_data.items()
                        if pid == part_id and (not key_staff or staff_no == key_staff)
                    ]
                    for item in targets:
                        item["key_fifths"] = int(fifths_text) if fifths_text.lstrip("-").isdigit() else None
                        item["key_mode"] = mode
                for time in (x for x in attributes if _local(x) == "time"):
                    beats = _text(_child(time, "beats"))
                    beat_type = _text(_child(time, "beat-type"))
                    time_staff = time.get("number")
                    meter = (
                        f"{beats}/{beat_type}" if beats and beat_type
                        else (_text(_child(time, "senza-misura")) or time.get("symbol") or None)
                    )
                    if meter:
                        targets = [
                            item for (pid, staff_no), item in staff_data.items()
                            if pid == part_id and (not time_staff or staff_no == time_staff)
                        ]
                        for item in targets:
                            item["meter"] = meter

            active_staffs = {
                (part_id, _text(_child(note, "staff"), "1"))
                for note in measure if _local(note) == "note"
            }
            for key in active_staffs:
                staff_data.setdefault(key, {
                    "part": part_id, "staff": int(key[1]), "clef": None,
                    "key_fifths": None, "key_mode": None, "meter": None,
                    "note_count": 0, "pitched_note_count": 0,
                    "explicit_accidental_count": 0, "measure_count": len(measures),
                })

            accidental_state: dict[tuple[str, int, str], int] = {}
            for note in (x for x in measure if _local(x) == "note"):
                staff_no = _text(_child(note, "staff"), "1")
                item = staff_data[(part_id, staff_no)]
                item["note_count"] += 1
                pitch = _child(note, "pitch")
                if pitch is None:
                    continue
                step = _text(_child(pitch, "step"))
                octave_text = _text(_child(pitch, "octave"))
                alter_text = _text(_child(pitch, "alter"), "0")
                if step not in "ABCDEFG" or not octave_text.isdigit():
                    issues.append({"code": "invalid_pitch_spelling", "part": part_id,
                                   "staff": int(staff_no), "measure": measure.get("number", str(measure_index + 1))})
                    continue
                try:
                    alter = int(float(alter_text))
                except ValueError:
                    alter = 0
                item["pitched_note_count"] += 1
                if _child(note, "accidental") is not None:
                    item["explicit_accidental_count"] += 1
                    accidental_state[(step, int(octave_text), staff_no)] = alter

    beaming_report = _analyze_beaming(root)
    notation_relationships = _analyze_notation_relationships(root)
    issues.extend(notation_relationships["issues"])

    repeat_markings = []
    ending_markings = []
    measure_repeat_markings = []
    for part_index, part in enumerate((x for x in root if _local(x) == "part"), 1):
        part_id = part.get("id", str(part_index))
        for measure_index, measure in enumerate((x for x in part if _local(x) == "measure"), 1):
            for barline in (x for x in measure if _local(x) == "barline"):
                repeat = _child(barline, "repeat")
                if repeat is not None:
                    repeat_markings.append({
                        "part": part_id, "measure": measure.get("number", str(measure_index)),
                        "location": barline.get("location", "right"),
                        "direction": repeat.get("direction"), "times": repeat.get("times"),
                    })
                for ending in (x for x in barline if _local(x) == "ending"):
                    ending_markings.append({
                        "part": part_id, "measure": measure.get("number", str(measure_index)),
                        "number": ending.get("number"), "type": ending.get("type"),
                    })
            for style in (x for x in measure if _local(x) == "measure-style"):
                for repeat in (x for x in style if _local(x) == "measure-repeat"):
                    measure_repeat_markings.append({
                        "part": part_id, "measure": measure.get("number", str(measure_index)),
                        "type": repeat.get("type"), "slashes": repeat.get("slashes"),
                    })

    reports = []
    for key, item in sorted(staff_data.items(), key=lambda pair: (pair[0][0], int(pair[0][1]))):
        fifths = item["key_fifths"]
        key_map: dict[str, int] = {}
        if fifths is not None:
            if fifths > 0:
                key_map.update({step: 1 for step in sharp_order[:min(7, fifths)]})
            elif fifths < 0:
                key_map.update({step: -1 for step in flat_order[:min(7, abs(fifths))]})
        clef = item["clef"]
        if item["pitched_note_count"] and not clef:
            issues.append({"code": "missing_staff_clef", "part": item["part"], "staff": item["staff"]})
        elif item["pitched_note_count"] and not (clef and clef.get("sign") in {"G", "F", "C"} and clef.get("line")):
            issues.append({"code": "unsupported_staff_clef", "part": item["part"], "staff": item["staff"],
                           "clef": clef})
        reports.append({
            **item,
            "key_signature_alterations": key_map,
            "clef_aware": bool(clef and clef.get("sign") in {"G", "F", "C"} and clef.get("line")),
        })

    if beaming_report["issues"]:
        issues.extend(
            {**item, "code": "beaming_" + item["code"]}
            for item in beaming_report["issues"]
        )
    status = "REVIEW" if issues else "PASS"
    return {
        "engine": "ScoreFlow Music Theory Staff Preflight",
        "version": "1.2.0",
        "status": status,
        "staff_count": len(reports),
        "staffs": reports,
        "beaming": beaming_report,
        "notation_relationships": notation_relationships,
        "repeat_notation": {
            "barline_repeat_count": len(repeat_markings), "barline_repeats": repeat_markings,
            "ending_count": len(ending_markings), "endings": ending_markings,
            "measure_repeat_count": len(measure_repeat_markings), "measure_repeats": measure_repeat_markings,
        },
        "issues": issues,
        "principles": [
            "Staff 1 and staff 2 are analyzed independently.",
            "Clef, key signature, meter, note spelling and explicit accidentals are checked.",
            "Key signatures use the circle-of-fifths order; explicit accidentals are counted per measure.",
            "Beam level and begin/continue/end/hook structures are audited without guessing missing groups.",
            "Repeat barlines, alternate endings and measure-repeat signs are inventoried for OMR QA.",
            "This is a diagnostic layer and never auto-corrects source pitches, duration, stems, beams or repeat signs.",
        ],
        "music_content_modified": False,
    }
