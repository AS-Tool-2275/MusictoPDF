#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Music-theory preflight for clef-aware MusicXML staff 1/2 analysis."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from lxml import etree


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _child(node: etree._Element, name: str) -> etree._Element | None:
    return next((item for item in node if _local(item) == name), None)


def _text(node: etree._Element | None, default: str = "") -> str:
    return (node.text or "").strip() if node is not None else default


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
                (part_id, note.get("staff", "1"))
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

    status = "REVIEW" if issues else "PASS"
    return {
        "engine": "ScoreFlow Music Theory Staff Preflight",
        "version": "1.0.0",
        "status": status,
        "staff_count": len(reports),
        "staffs": reports,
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
            "Repeat barlines, alternate endings and measure-repeat signs are inventoried for OMR QA.",
            "This is a diagnostic layer and never auto-corrects source pitches or invents repeat signs.",
        ],
        "music_content_modified": False,
    }
