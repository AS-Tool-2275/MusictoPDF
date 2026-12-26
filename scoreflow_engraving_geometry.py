#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Content-aware horizontal spacing directives for Encore Vocal scores.

The layout optimizer remains the sole authority for system breaks. This module
translates its measured per-measure content demand into MusicXML measure-layout
spacing hints; it never changes notes, durations, lyrics, harmonies or order.
"""
from __future__ import annotations

from typing import Any
from lxml import etree


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _child(node: etree._Element, name: str) -> etree._Element | None:
    return next((item for item in node if _local(item) == name), None)


def apply_measure_content_spacing(
    measures_by_part: list[list[etree._Element]],
    measure_records: list[dict[str, Any]],
    *,
    millimeters: float,
    tenths: float,
    system_starts_0based: list[int] | None = None,
    minimum_extra_mm: float = 0.25,
    maximum_extra_mm: float = 45.0,
) -> dict[str, Any]:
    """Write per-measure spacing hints from measured lyric/chord/rhythm demand.

    MusicXML measure-distance is expressed in tenths. The optimizer's width
    estimate includes a baseline rhythmic demand; only the additional content
    demand is emitted here, avoiding a second full-width allocation. The same
    hint is written to synchronized parts so all staves remain vertically and
    horizontally aligned.
    """
    if not measures_by_part or not measure_records:
        return {
            "status": "SKIPPED",
            "measures_updated": 0,
            "reason": "no_measure_geometry",
            "music_content_changed": False,
        }
    if millimeters <= 0 or tenths <= 0:
        raise ValueError("MusicXML scaling must be positive.")
    counts = {len(part) for part in measures_by_part}
    if len(counts) != 1 or next(iter(counts)) != len(measure_records):
        raise ValueError("Measure geometry must align across all synchronized parts.")

    points_per_mm_tenths = tenths / millimeters
    system_starts = set(system_starts_0based or [0])
    updated: list[dict[str, Any]] = []
    for index, record in enumerate(measure_records):
        # A system's first measure has no preceding measure on the same line;
        # a measure-distance there can create an unintended leading indent.
        if index in system_starts:
            continue
        target_width = max(0.0, float(record.get("width_mm", 0.0)))
        rhythmic = max(0.0, float(record.get("rhythmic_demand_mm", 0.0)))
        extra_mm = max(0.0, target_width - rhythmic)
        # Do not emit tiny floating-point nudges; cap a single measure's
        # expansion so one OCR outlier cannot push all following measures off-page.
        extra_mm = min(maximum_extra_mm, extra_mm)
        if extra_mm < minimum_extra_mm:
            continue
        distance_tenths = extra_mm * points_per_mm_tenths
        for part_measures in measures_by_part:
            measure = part_measures[index]
            print_node = _child(measure, "print")
            if print_node is None:
                namespace = etree.QName(measure).namespace
                print_node = etree.Element(f"{{{namespace}}}print" if namespace else "print")
                measure.insert(0, print_node)
            layout = _child(print_node, "measure-layout")
            if layout is None:
                namespace = etree.QName(print_node).namespace
                layout = etree.SubElement(
                    print_node,
                    f"{{{namespace}}}measure-layout" if namespace else "measure-layout",
                )
            distance = _child(layout, "measure-distance")
            if distance is None:
                namespace = etree.QName(layout).namespace
                distance = etree.SubElement(
                    layout,
                    f"{{{namespace}}}measure-distance" if namespace else "measure-distance",
                )
            distance.text = f"{distance_tenths:.3f}"
        updated.append({
            "measure_index_1based": index + 1,
            "target_width_mm": round(target_width, 2),
            "rhythmic_demand_mm": round(rhythmic, 2),
            "extra_spacing_mm": round(extra_mm, 2),
            "measure_distance_tenths": round(distance_tenths, 3),
        })

    return {
        "engine": "ScoreFlow Content-Aware Measure Spacing",
        "version": "1.0.0",
        "status": "PASS",
        "measures_updated": len(updated),
        "measure_spacing": updated,
        "minimum_extra_mm": minimum_extra_mm,
        "maximum_extra_mm": maximum_extra_mm,
        "music_content_changed": False,
        "policy": "additive_measure_layout_hint_from_measured_content_demand",
    }
