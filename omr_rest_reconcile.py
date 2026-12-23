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
