#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Consolidated OMR boundary-rest reconciliation with conservative evidence rules.

Some OMR MusicXML writers convert horizontal whitespace inside a system into
visible boundary rests. Global cleanup requires explicit zero-beat evidence;
user-allowlisted partial bars may remove unsupported boundary padding when the
beat hint is absent. Source-observed and internal rests are always preserved.
Musical event signatures are checked before and after any removal.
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



def _pitched_event_signature(measures: list[etree._Element]) -> list[bytes]:
    """Byte-exact signature of every pitched MusicXML note, including notation and lyric XML."""
    records: list[bytes] = []
    for measure in measures:
        for note in (x for x in measure if _local(x) == "note"):
            if _child(note, "pitch") is None and _child(note, "unpitched") is None:
                continue
            records.append(etree.tostring(note, encoding="utf-8", with_tail=False))
    return records


def reconcile_unbacked_omr_rests(
    input_musicxml: str | Path,
    omr_json_path: str | Path,
    output_musicxml: str | Path,
    *,
    spatial_tolerance: float = 0.035,
    partial_measures: Iterable[str | int] = (),
    global_cleanup: bool = True,
) -> dict[str, Any]:
    """Reconcile boundary rests in one pass using source evidence and explicit opt-ins.

    Global cleanup removes a visible leading/trailing rest only when the OMR
    reports zero boundary-rest beats and no rest candidate exists in that zone.
    A user-allowlisted partial measure may remove the same unsupported boundary
    rest when the beat hint is absent, but never when an OMR rest is observed.

    Set global_cleanup=False only for the backwards-compatible partial-only
    wrapper. Hidden/internal rests are never removed. The pitched-event
    signature (pitch, duration, ties and lyrics) is checked before and after.
    """
    source, target = Path(input_musicxml), Path(output_musicxml)
    allowed = {str(value).strip() for value in partial_measures if str(value).strip()}
    report: dict[str, Any] = {
        "engine": "ScoreFlow Global OMR Rest Provenance Reconciliation",
        "version": "1.0.0",
        "status": "REVIEW",
        "input_file": source.name,
        "output_file": target.name,
        "partial_measures_requested": sorted(
            allowed,
            key=lambda value: (not value.isdigit(), int(value) if value.isdigit() else value),
        ),
        "global_cleanup": bool(global_cleanup),
        "policy": (
            "Do not pad incomplete measures with rests. Remove visible boundary "
            "rests only after exact per-measure pitched-note reconciliation. "
            "Non-allowlisted bars also require an explicit zero-beat OMR hint; "
            "allowlisted partial bars may proceed without that hint when no OMR "
            "rest candidate exists. Never remove hidden or internal rests."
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
            "explicit_partial_boundary_rests_removed": 0,
            "source_backed_boundary_rests_preserved": 0,
            "unverified_boundary_rests_preserved": 0,
            "internal_rests_preserved": 0,
            "unverified_internal_rests": 0,
            "hidden_rest_events_preserved": 0,
            "skipped_measures": 0,
        },
    }

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    tree = etree.parse(str(source), parser)
    root = tree.getroot()
    parts = [x for x in root if _local(x) == "part"]
    report["summary"]["parts"] = len(parts)
    if not global_cleanup and not allowed:
        report["status"] = "SKIPPED"
        target.parent.mkdir(parents=True, exist_ok=True)
        tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
        return report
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
        is_allowlisted_partial = (
            measure_number in allowed or str(measure_index + 1) in allowed
        )
        if not global_cleanup and not is_allowlisted_partial:
            continue
        notes = [x for x in measure if _local(x) == "note"]
        pitched = [
            x for x in notes
            if _child(x, "pitch") is not None or _child(x, "unpitched") is not None
        ]
        hidden_rests = [x for x in notes if _child(x, "rest") is not None and x.get("print-object") == "no"]
        rests = [x for x in notes if _child(x, "rest") is not None and x.get("print-object") != "no"]
        report["summary"]["hidden_rest_events_preserved"] += len(hidden_rests)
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
        for zone, candidates, observed, beat_hint in (
            ("leading", leading, leading_rest_observed, leading_beats),
            ("trailing", trailing, trailing_rest_observed, following_beats),
        ):
            if not candidates:
                continue
            if observed:
                report["preserved_rests"].append({
                    "measure": measure_number,
                    "zone": zone,
                    "count": len(candidates),
                    "reason": "omr_rest_candidate_in_boundary_zone",
                })
                report["summary"]["source_backed_boundary_rests_preserved"] += len(candidates)
                continue

            beat_hint_known = beat_hint is not None
            beat_hint_zero = beat_hint_known and abs(float(beat_hint)) <= 1e-9
            if beat_hint_known and not beat_hint_zero:
                report["preserved_rests"].append({
                    "measure": measure_number,
                    "zone": zone,
                    "count": len(candidates),
                    "reason": "omr_note_reports_nonzero_boundary_rest_beats",
                })
                report["summary"]["source_backed_boundary_rests_preserved"] += len(candidates)
                continue

            if not beat_hint_known and not is_allowlisted_partial:
                report["preserved_rests"].append({
                    "measure": measure_number,
                    "zone": zone,
                    "count": len(candidates),
                    "reason": "omr_boundary_rest_beats_unknown",
                })
                report["summary"]["unverified_boundary_rests_preserved"] += len(candidates)
                continue

            removal_reason = (
                "user_allowlisted_partial_measure_without_omr_rest_candidate"
                if is_allowlisted_partial and not beat_hint_known
                else "no_omr_rest_candidate_and_boundary_rest_beats_zero"
            )
            for node in candidates:
                rest_record = {
                    "measure": measure_number,
                    "zone": zone,
                    "duration_divisions": _text(_child(node, "duration")),
                    "reason": removal_reason,
                }
                measure.remove(node)
                removed_here.append(rest_record)
                report["removed_rests"].append(rest_record)
                report["summary"]["unsupported_boundary_rests_removed"] += 1
                if is_allowlisted_partial:
                    report["summary"]["explicit_partial_boundary_rests_removed"] += 1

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

    if (
        total_skipped
        or report["summary"]["unverified_internal_rests"]
        or report["summary"]["unverified_boundary_rests_preserved"]
    ):
        report["status"] = "REVIEW"
    elif not global_cleanup and not report["measures_checked"]:
        report["status"] = "REVIEW"
        report["error"] = "no_allowlisted_boundary_measure_was_processed"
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
    """Backward-compatible partial-only wrapper around the shared reconciler."""
    report = reconcile_unbacked_omr_rests(
        input_musicxml,
        omr_json_path,
        output_musicxml,
        spatial_tolerance=spatial_tolerance,
        partial_measures=partial_measures,
        global_cleanup=False,
    )
    report["engine"] = "ScoreFlow OMR Boundary Rest Reconciliation"
    summary = report["summary"]
    summary.update({
        "measures_processed": len(report.get("measures_checked", [])),
        "boundary_rests_removed": summary.get("unsupported_boundary_rests_removed", 0),
        "boundary_rests_preserved": summary.get("source_backed_boundary_rests_preserved", 0),
        "hidden_rests_preserved": summary.get("hidden_rest_events_preserved", 0),
        "skipped": summary.get("skipped_measures", 0),
    })
    report["output"] = report.get("output_file")
    return report
