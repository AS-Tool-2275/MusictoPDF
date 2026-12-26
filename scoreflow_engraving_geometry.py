#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Content-aware measure-width directives for Encore Vocal MusicXML scores.

The layout optimizer is the sole authority for system breaks. This module
translates its measured per-measure content demand into the MusicXML
measure/@width attribute (tenths). It never changes musical events.
"""
from __future__ import annotations

import math
from typing import Any


def apply_measure_content_spacing(
    measures_by_part: list[list[Any]],
    measure_records: list[dict[str, Any]],
    *,
    millimeters: float,
    tenths: float,
    system_starts_0based: list[int] | None = None,
) -> dict[str, Any]:
    """Apply explicit measure widths from measured lyric/chord/rhythm demand.

    MusicXML measure/@width covers the full measure from barline (or system
    start) to barline (or system end). measure-layout/measure-distance is not
    a measure-width control; it is reserved for exceptional whitespace
    between measures (for example, a mid-system Coda gap), so this function
    deliberately leaves existing measure-distance directives untouched.

    Every synchronized part receives the same width for a given measure.
    Note/rest/lyric/harmony/voice/timing nodes are never edited.
    """
    if not measures_by_part or not measure_records:
        return {
            "engine": "ScoreFlow Content-Aware Measure Width",
            "version": "1.1.0",
            "status": "SKIPPED",
            "measures_updated": 0,
            "measure_widths_updated": 0,
            "reason": "no_measure_geometry",
            "music_content_changed": False,
        }
    if not math.isfinite(float(millimeters)) or not math.isfinite(float(tenths)):
        raise ValueError("MusicXML scaling must be finite.")
    if millimeters <= 0 or tenths <= 0:
        raise ValueError("MusicXML scaling must be positive.")

    counts = {len(part) for part in measures_by_part}
    if len(counts) != 1 or next(iter(counts)) != len(measure_records):
        raise ValueError("Measure geometry must align across all synchronized parts.")

    tenths_per_mm = float(tenths) / float(millimeters)
    system_starts = sorted(set(system_starts_0based or [0]))
    if any(index < 0 or index >= len(measure_records) for index in system_starts):
        raise ValueError("System start indices must reference an existing measure.")
    updated: list[dict[str, Any]] = []

    for index, record in enumerate(measure_records):
        try:
            width_mm = float(record["width_mm"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Measure {index + 1} has no valid width_mm.") from exc
        if not math.isfinite(width_mm) or width_mm <= 0:
            raise ValueError(f"Measure {index + 1} width_mm must be finite and positive.")

        width_tenths = width_mm * tenths_per_mm
        for part_measures in measures_by_part:
            # The MusicXML measure width includes the entire measure and is
            # applied equally to all staves/parts sharing this barline.
            part_measures[index].set("width", f"{width_tenths:.3f}")

        updated.append({
            "measure_index_1based": index + 1,
            "is_system_start": index in set(system_starts),
            "target_width_mm": round(width_mm, 3),
            "measure_width_tenths": round(width_tenths, 3),
        })

    return {
        "engine": "ScoreFlow Content-Aware Measure Width",
        "version": "1.1.0",
        "status": "PASS",
        "measures_updated": len(updated),
        "measure_widths_updated": len(updated),
        "measure_widths": updated,
        "system_starts_1based": [index + 1 for index in system_starts],
        "music_content_changed": False,
        "policy": "explicit_measure_width_from_measured_content_demand",
        "measure_distance_preserved": True,
    }
