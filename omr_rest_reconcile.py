#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Reconcile OMR boundary rests with detected source rests for explicit partial bars.

Some OMR MusicXML writers convert horizontal whitespace inside the system into
visible rests. On explicitly allowlisted section-boundary measures, this module
removes only leading/trailing visible rests that have no corresponding OMR rest
observation. It never changes note/rest durations, pitches, ties, or event order.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from lxml import etree


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _child(node: etree._Element, name: str) -> etree._Element | None:
    return next((item for item in node if _local(item) == name), None)


def _text(node: etree._Element | None, default: str = "") -> str:
    return (node.text or "").strip() if node is not None else default


def _build_omr_page_index(omr: dict[str, Any]) -> tuple[dict[int, list[dict[str, Any]]], dict[int, list[dict[str, Any]]], int]:
    notes_by_measure: dict[int, list[dict[str, Any]]] = defaultdict(list)
    rests_by_measure: dict[int, list[dict[str, Any]]] = defaultdict(list)
    offset = 0
    for page in omr.get("pages", []):
        score = page.get("score", {})
        regions = score.get("measures", [])
        for note in score.get("notes", []):
            try:
                notes_by_measure[offset + int(note["measureIndex"])].append(note)
            except (KeyError, TypeError, ValueError):
                continue
        for rest in score.get("rests", []):
            try:
                rests_by_measure[offset + int(rest["measureIndex"])].append(rest)
            except (KeyError, TypeError, ValueError):
                continue
        offset += len(regions)
    return notes_by_measure, rests_by_measure, offset



def _pitched_event_signature(measures: list[etree._Element]) -> list[tuple[Any, ...]]:
    """Signature of pitched events only; rest reconciliation may remove padding rests."""
    records: list[tuple[Any, ...]] = []
    for measure in measures:
        for note in (x for x in measure if _local(x) == "note"):
            if _child(note, "pitch") is None and _child(note, "unpitched") is None:
                continue
            pitch = _child(note, "pitch")
            pitch_data = None
            if pitch is not None:
                pitch_data = (
                    _text(_child(pitch, "step")),
                    _text(_child(pitch, "alter"), "0"),
                    _text(_child(pitch, "octave")),
                )
            lyrics = tuple(
                (
                    lyric.get("number", "1"),
                    _text(_child(lyric, "text")),
                    _text(_child(lyric, "syllabic")),
                    tuple(
                        (x.get("type", ""), x.get("number", "1"))
                        for x in lyric if _local(x) == "extend"
                    ),
                )
                for lyric in note if _local(lyric) == "lyric"
            )
            records.append((
                pitch_data,
                _text(_child(note, "duration")),
                _text(_child(note, "voice"), "1"),
                _child(note, "chord") is not None,
                tuple(x.get("type", "") for x in note if _local(x) == "tie"),
                lyrics,
            ))
    return records


def reconcile_unbacked_omr_rests(
    input_musicxml: str | Path,
    omr_json_path: str | Path,
    output_musicxml: str | Path,
    *,
    spatial_tolerance: float = 0.035,
) -> dict[str, Any]:
    """Remove only unsupported leading/trailing rest-padding across the whole OMR score.

    This is the default OMR-output cleanup. It is deliberately conservative:
    * OMR and MusicXML measure counts must agree.
    * The OMR pitched-note count must match the MusicXML pitched-note count
      measure by measure.
    * Only leading/trailing rests are eligible; internal rests are never removed.
    * A boundary rest is retained if an OMR rest candidate exists in that zone
      or the first/last OMR note reports non-zero leading/following rest beats.
    * All pitched events, ties, notation, durations and lyrics must remain
      identical. No replacement note/rest is ever inserted.
    """
    source, target = Path(input_musicxml), Path(output_musicxml)
    report: dict[str, Any] = {
        "engine": "ScoreFlow Global OMR Rest Provenance Reconciliation",
        "version": "1.0.0",
        "status": "REVIEW",
        "input_file": source.name,
        "output_file": target.name,
        "policy": (
            "Do not pad incomplete measures with rests. Preserve only rest events "
            "supported by OMR observations. Remove unsupported leading/trailing "
            "padding only after exact per-measure pitched-note count reconciliation. "
            "Never remove internal rests automatically."
        ),
        "measures_checked": [],
        "removed_rests": [],
        "preserved_rests": [],
        "skipped_measures": [],
        "summary": {
            "parts": 0,
            "musicxml_measures": 0,
            "omr_measures": 0,
            "pitched_events_before": 0,
            "pitched_events_after": 0,
            "rest_events_before": 0,
            "rest_events_after": 0,
            "unsupported_boundary_rests_removed": 0,
            "source_backed_boundary_rests_preserved": 0,
            "internal_rests_preserved": 0,
            "unverified_internal_rests": 0,
            "skipped_measures": 0,
        },
    }

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    tree = etree.parse(str(source), parser)
    root = tree.getroot()
    parts = [x for x in root if _local(x) == "part"]
    report["summary"]["parts"] = len(parts)
    if len(parts) != 1:
        report["error"] = "global_rest_reconciliation_requires_single_part"
        report["skipped_measures"].append({"reason": "part_count_not_one"})
        report["summary"]["skipped_measures"] = 1
        target.parent.mkdir(parents=True, exist_ok=True)
        tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
        report["output_file"] = target.name
        return report

    omr = json.loads(Path(omr_json_path).read_text(encoding="utf-8"))
    if not isinstance(omr.get("pages"), list) or not omr.get("pages"):
        report["error"] = "omr_pages_missing_or_empty"
        target.parent.mkdir(parents=True, exist_ok=True)
        tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
        return report

    omr_notes, omr_rests, omr_measure_count = _build_omr_page_index(omr)
    measures = [x for x in parts[0] if _local(x) == "measure"]
    report["summary"]["musicxml_measures"] = len(measures)
    report["summary"]["omr_measures"] = omr_measure_count
    report["summary"]["pitched_events_before"] = sum(
        1 for m in measures for n in m
        if _local(n) == "note" and (
            _child(n, "pitch") is not None or _child(n, "unpitched") is not None
        )
    )
    report["summary"]["rest_events_before"] = sum(
        1 for m in measures for n in m
        if _local(n) == "note" and _child(n, "rest") is not None
    )

    if len(measures) != omr_measure_count:
        report["error"] = "musicxml_omr_measure_count_mismatch"
        report["count_comparison"] = {
            "musicxml": len(measures), "omr": omr_measure_count
        }
        target.parent.mkdir(parents=True, exist_ok=True)
        tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
        return report

    before_signature = _pitched_event_signature(measures)
    total_skipped = 0

    for measure_index, measure in enumerate(measures):
        measure_number = measure.get("number") or str(measure_index + 1)
        notes = [x for x in measure if _local(x) == "note"]
        pitched = [
            x for x in notes
            if _child(x, "pitch") is not None or _child(x, "unpitched") is not None
        ]
        rests = [x for x in notes if _child(x, "rest") is not None]
        if not rests:
            continue

        source_notes = sorted(
            omr_notes.get(measure_index, []),
            key=lambda item: float(item.get("positionInMeasure", 0.0)),
        )
        source_rests = sorted(
            omr_rests.get(measure_index, []),
            key=lambda item: float(item.get("positionInMeasure", 0.0)),
        )
        record = {
            "measure": measure_number,
            "musicxml_pitched_events": len(pitched),
            "omr_pitched_events": len(source_notes),
            "musicxml_rest_events": len(rests),
            "omr_rest_candidates": len(source_rests),
        }

        blocker = None
        if len(source_notes) != len(pitched):
            blocker = "per_measure_pitched_note_count_mismatch"
        elif any(_local(x) in {"backup", "forward"} for x in measure):
            blocker = "backup_or_forward_present"
        elif len({
            _text(_child(x, "voice"), "1") for x in notes
            if _child(x, "grace") is None
        }) > 1:
            blocker = "multiple_voices_present"
        elif any(_child(x, "chord") is not None for x in pitched):
            blocker = "chord_tone_cursor_present"
        elif not pitched or not source_notes:
            blocker = "no_pitched_anchor"

        if blocker:
            report["skipped_measures"].append({**record, "reason": blocker})
            total_skipped += 1
            continue

        first_pitch_i = next(i for i, node in enumerate(notes) if (
            _child(node, "pitch") is not None or _child(node, "unpitched") is not None
        ))
        last_pitch_i = max(i for i, node in enumerate(notes) if (
            _child(node, "pitch") is not None or _child(node, "unpitched") is not None
        ))
        leading = [x for x in notes[:first_pitch_i] if _child(x, "rest") is not None]
        trailing = [x for x in notes[last_pitch_i + 1:] if _child(x, "rest") is not None]
        internal = [
            x for i, x in enumerate(notes)
            if _child(x, "rest") is not None and first_pitch_i < i < last_pitch_i
        ]

        source_positions = [
            float(item.get("positionInMeasure", 0.0)) for item in source_notes
        ]
        first_x, last_x = min(source_positions), max(source_positions)
        first_omr = source_notes[0]
        last_omr = source_notes[-1]
        leading_beats = first_omr.get("leadingRestBeats")
        following_beats = last_omr.get("followingRestBeats")
        leading_beats_zero = leading_beats is not None and abs(float(leading_beats)) <= 1e-9
        following_beats_zero = following_beats is not None and abs(float(following_beats)) <= 1e-9
        leading_rest_observed = any(
            float(item.get("positionInMeasure", 0.0)) < first_x - spatial_tolerance
            for item in source_rests
        )
        trailing_rest_observed = any(
            float(item.get("positionInMeasure", 0.0)) > last_x + spatial_tolerance
            for item in source_rests
        )

        removed_here = []
        for zone, candidates, observed, zero_beat_hint in (
            ("leading", leading, leading_rest_observed, leading_beats_zero),
            ("trailing", trailing, trailing_rest_observed, following_beats_zero),
        ):
            if not candidates:
                continue
            if observed or not zero_beat_hint:
                report["preserved_rests"].append({
                    "measure": measure_number,
                    "zone": zone,
                    "count": len(candidates),
                    "reason": (
                        "omr_rest_candidate_in_boundary_zone"
                        if observed else "omr_note_reports_nonzero_or_unknown_boundary_rest_beats"
                    ),
                })
                report["summary"]["source_backed_boundary_rests_preserved"] += len(candidates)
                continue

            for node in candidates:
                rest_record = {
                    "measure": measure_number,
                    "zone": zone,
                    "duration_divisions": _text(_child(node, "duration")),
                    "reason": "no_omr_rest_candidate_and_boundary_rest_beats_zero",
                }
                measure.remove(node)
                removed_here.append(rest_record)
                report["removed_rests"].append(rest_record)
                report["summary"]["unsupported_boundary_rests_removed"] += 1

        if internal:
            source_internal = sum(
                1 for item in source_rests
                if first_x + spatial_tolerance
                <= float(item.get("positionInMeasure", 0.0))
                <= last_x - spatial_tolerance
            )
            source_backed = source_internal >= len(internal)
            report["preserved_rests"].append({
                "measure": measure_number,
                "zone": "internal",
                "count": len(internal),
                "omr_rest_candidates": source_internal,
                "reason": (
                    "omr_internal_rest_candidates_present"
                    if source_backed else "no_matching_omr_internal_rest_evidence"
                ),
            })
            report["summary"]["internal_rests_preserved"] += len(internal)
            if not source_backed:
                report["summary"]["unverified_internal_rests"] += len(internal) - source_internal

        if removed_here:
            # Explicitly identify a non-full bar instead of inventing silence.
            measure.set("implicit", "yes")
        report["measures_checked"].append({
            **record,
            "first_omr_note_x": round(first_x, 6),
            "last_omr_note_x": round(last_x, 6),
            "omr_leading_rest_beats": leading_beats,
            "omr_following_rest_beats": following_beats,
            "leading_rest_candidates": len(leading),
            "trailing_rest_candidates": len(trailing),
            "removed_count": len(removed_here),
            "internal_rest_count": len(internal),
        })

    after_signature = _pitched_event_signature(measures)
    if before_signature != after_signature:
        raise RuntimeError("Pitched notes, durations, ties or lyrics changed during rest reconciliation.")

    report["summary"]["pitched_events_after"] = len(after_signature)
    report["summary"]["rest_events_after"] = sum(
        1 for m in measures for n in m
        if _local(n) == "note" and _child(n, "rest") is not None
    )
    report["summary"]["skipped_measures"] = total_skipped
    report["pitched_event_signature_preserved"] = True
    report["music_events_added"] = 0
    report["music_events_deleted"] = report["summary"]["unsupported_boundary_rests_removed"]

    if total_skipped or report["summary"]["unverified_internal_rests"]:
        report["status"] = "REVIEW"
    else:
        report["status"] = "PASS"

    target.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    return report


def reconcile_partial_boundary_rests(
    input_musicxml: str | Path,
    omr_json_path: str | Path,
    output_musicxml: str | Path,
    *,
    partial_measures: Iterable[str | int],
    spatial_tolerance: float = 0.035,
) -> dict[str, Any]:
    """Remove only unsupported visible boundary rests in manually allowed bars.

    A measure is eligible only when the OMR pitch-note count equals the
    MusicXML pitched-note count and the bar is single-voice with no backup,
    forward, or chord-tone cursor complications. Hidden rests and internal
    rests are always preserved. If an OMR rest exists in a boundary zone, the
    corresponding MusicXML rest is preserved as source-backed evidence.
    """
    source = Path(input_musicxml)
    target = Path(output_musicxml)
    allowed = {str(value).strip() for value in partial_measures if str(value).strip()}
    report: dict[str, Any] = {
        "engine": "ScoreFlow OMR Boundary Rest Reconciliation",
        "version": "1.0.0",
        "status": "SKIPPED" if not allowed else "PASS",
        "partial_measures_requested": sorted(allowed, key=lambda value: (not value.isdigit(), int(value) if value.isdigit() else value)),
        "measures_checked": [],
        "removed_rests": [],
        "preserved_rests": [],
        "skipped_measures": [],
        "summary": {
            "measures_processed": 0,
            "boundary_rests_removed": 0,
            "boundary_rests_preserved": 0,
            "internal_rests_preserved": 0,
            "hidden_rests_preserved": 0,
            "skipped": 0,
        },
        "principle": (
            "Only explicitly allowlisted partial measures are inspected. "
            "A visible leading/trailing MusicXML rest is removed only when no OMR rest "
            "was detected in the matching horizontal boundary zone. Hidden and internal rests are untouched."
        ),
    }
    tree = etree.parse(
        str(source),
        etree.XMLParser(resolve_entities=False, no_network=True),
    )
    parts = [node for node in tree.getroot() if _local(node) == "part"]
    if not allowed:
        target.parent.mkdir(parents=True, exist_ok=True)
        tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
        report["output"] = target.name
        return report
    if len(parts) != 1:
        report["status"] = "REVIEW"
        report["error"] = "multi_part_rest_reconciliation_requires_review"
        report["skipped_measures"].append({"reason": "part_count_not_one", "parts": len(parts)})
        report["summary"]["skipped"] = 1
        target.parent.mkdir(parents=True, exist_ok=True)
        tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
        report["output"] = target.name
        return report

    omr = json.loads(Path(omr_json_path).read_text(encoding="utf-8"))
    omr_notes, omr_rests, omr_measure_count = _build_omr_page_index(omr)
    measures = [node for node in parts[0] if _local(node) == "measure"]

    for measure_index, measure in enumerate(measures):
        measure_number = measure.get("number") or str(measure_index + 1)
        if measure_number not in allowed and str(measure_index + 1) not in allowed:
            continue

        all_notes = [node for node in measure if _local(node) == "note"]
        pitched = [node for node in all_notes if _child(node, "pitch") is not None]
        visible_rests = [
            node for node in all_notes
            if _child(node, "rest") is not None and node.get("print-object") != "no"
        ]
        hidden_rests = [
            node for node in all_notes
            if _child(node, "rest") is not None and node.get("print-object") == "no"
        ]
        voices = {
            _text(_child(node, "voice"), "1")
            for node in all_notes
            if _child(node, "grace") is None
        }
        blocker = None
        if any(_local(node) in {"backup", "forward"} for node in measure):
            blocker = "backup_or_forward_present"
        elif len(voices) > 1:
            blocker = "multiple_voices_present"
        elif any(_child(node, "chord") is not None for node in pitched):
            blocker = "chord_tones_present"
        elif measure_index >= omr_measure_count:
            blocker = "omr_measure_mapping_missing"

        source_notes = sorted(
            omr_notes.get(measure_index, []),
            key=lambda item: float(item.get("positionInMeasure", 0.0)),
        )
        source_rests = sorted(
            omr_rests.get(measure_index, []),
            key=lambda item: float(item.get("positionInMeasure", 0.0)),
        )
        if blocker is None and len(source_notes) != len(pitched):
            blocker = "omr_musicxml_pitch_count_mismatch"

        record = {
            "measure": measure_number,
            "xml_pitched_notes": len(pitched),
            "omr_pitched_notes": len(source_notes),
            "omr_rest_candidates": len(source_rests),
            "visible_rests": len(visible_rests),
            "hidden_rests": len(hidden_rests),
        }
        if blocker:
            report["skipped_measures"].append({**record, "reason": blocker})
            report["summary"]["skipped"] += 1
            continue

        report["summary"]["measures_processed"] += 1
        report["summary"]["hidden_rests_preserved"] += len(hidden_rests)
        if not pitched:
            report["skipped_measures"].append({**record, "reason": "no_pitched_notes_to_anchor_boundary"})
            report["summary"]["skipped"] += 1
            report["summary"]["measures_processed"] -= 1
            continue

        note_positions = [
            float(item.get("positionInMeasure", 0.0))
            for item in source_notes
        ]
        first_x, last_x = min(note_positions), max(note_positions)
        leading_omr_rest = any(
            float(item.get("positionInMeasure", 0.0)) < first_x - spatial_tolerance
            for item in source_rests
        )
        trailing_omr_rest = any(
            float(item.get("positionInMeasure", 0.0)) > last_x + spatial_tolerance
            for item in source_rests
        )

        first_pitch_position = next(i for i, node in enumerate(all_notes) if _child(node, "pitch") is not None)
        last_pitch_position = max(i for i, node in enumerate(all_notes) if _child(node, "pitch") is not None)
        leading_nodes = [
            node for node in all_notes[:first_pitch_position]
            if _child(node, "rest") is not None and node.get("print-object") != "no"
        ]
        trailing_nodes = [
            node for node in all_notes[last_pitch_position + 1:]
            if _child(node, "rest") is not None and node.get("print-object") != "no"
        ]

        for region, candidates, observed in (
            ("leading", leading_nodes, leading_omr_rest),
            ("trailing", trailing_nodes, trailing_omr_rest),
        ):
            if not candidates:
                continue
            if observed:
                report["summary"]["boundary_rests_preserved"] += len(candidates)
                for _ in candidates:
                    report["preserved_rests"].append({
                        "measure": measure_number,
                        "region": region,
                        "reason": "matching_omr_rest_observation",
                    })
                continue
            for node in candidates:
                duration = _text(_child(node, "duration"))
                measure.remove(node)
                report["removed_rests"].append({
                    "measure": measure_number,
                    "region": region,
                    "duration_divisions": duration,
                    "reason": "no_omr_rest_in_boundary_zone",
                })
                report["summary"]["boundary_rests_removed"] += 1

        # Visible rests between pitched note events may be genuine musical
        # rests; they are not treated as automatic pickup/end padding.
        for index, node in enumerate(all_notes):
            if _child(node, "rest") is None or node.get("print-object") == "no":
                continue
            if first_pitch_position < index < last_pitch_position:
                report["summary"]["internal_rests_preserved"] += 1

        report["measures_checked"].append({
            **record,
            "first_omr_note_x": round(first_x, 5),
            "last_omr_note_x": round(last_x, 5),
            "leading_omr_rest_observed": leading_omr_rest,
            "trailing_omr_rest_observed": trailing_omr_rest,
            "leading_xml_rests_removed": len(leading_nodes) if not leading_omr_rest else 0,
            "trailing_xml_rests_removed": len(trailing_nodes) if not trailing_omr_rest else 0,
        })

    if report["summary"]["skipped"]:
        report["status"] = "REVIEW"
    elif report["summary"]["boundary_rests_removed"] == 0:
        report["status"] = "PASS" if report["summary"]["measures_processed"] else "REVIEW"

    target.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    report["output"] = target.name
    return report
