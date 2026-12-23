#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Preserve source OMR system and page boundaries in MusicXML engraving.

The OMR geometry is the source of truth for where each staff system starts.
This module writes MusicXML <print new-system="yes"> and <print new-page="yes">
breaks without changing any note, rest, duration, pitch, lyric, or measure order.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from lxml import etree


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _system_groups(regions: list[dict[str, Any]], tolerance: float = 0.012) -> list[list[int]]:
    indexed = sorted(
        enumerate(regions),
        key=lambda pair: (
            float(pair[1].get("top", 0.0)),
            float(pair[1].get("left", 0.0)),
        ),
    )
    groups: list[list[tuple[int, dict[str, Any]]]] = []
    for item in indexed:
        top = float(item[1].get("top", 0.0))
        average = (
            sum(float(region.get("top", 0.0)) for _, region in groups[-1]) / len(groups[-1])
            if groups else 0.0
        )
        if not groups or abs(top - average) > tolerance:
            groups.append([item])
        else:
            groups[-1].append(item)

    output: list[list[int]] = []
    for group in groups:
        ordered = [index for index, _ in sorted(
            group,
            key=lambda pair: float(pair[1].get("left", 0.0)),
        )]
        output.append(ordered)
    return output


def _make_break_plan(
    omr: dict[str, Any],
    *,
    systems_per_page: int,
    tolerance: float,
) -> tuple[list[dict[str, Any]], int, list[str]]:
    if systems_per_page < 1:
        raise ValueError("systems_per_page must be at least 1.")

    plan: list[dict[str, Any]] = []
    offset = 0
    total_regions = 0
    errors: list[str] = []
    system_ordinal = 0
    last_source_page: int | None = None

    for page_index, page in enumerate(omr.get("pages", [])):
        regions = page.get("score", {}).get("measures", [])
        if not regions:
            continue
        groups = _system_groups(regions, tolerance=tolerance)
        flattened = [index for group in groups for index in group]
        if sorted(flattened) != list(range(len(regions))):
            errors.append(f"Page {page_index + 1}: OMR measures could not be partitioned into systems.")
            offset += len(regions)
            total_regions += len(regions)
            continue

        # The writer's measure sequence must follow reading order: each system
        # contains consecutive measure indices, and systems are consecutive.
        previous_end = -1
        for system_index, group in enumerate(groups):
            if not group:
                continue
            start = min(group)
            end = max(group)
            if group != list(range(start, end + 1)) or start != previous_end + 1:
                errors.append(
                    f"Page {page_index + 1}, system {system_index + 1}: "
                    "measure regions are not contiguous in source-reading order."
                )
                continue
            global_start = offset + start
            source_page_changed = last_source_page is not None and page_index != last_source_page
            page_limit_reached = system_ordinal > 0 and system_ordinal % systems_per_page == 0
            new_system = global_start > 0
            new_page = global_start > 0 and (source_page_changed or page_limit_reached)
            plan.append({
                "measure_index": global_start,
                "source_page": page_index + 1,
                "source_system": system_index + 1,
                "source_measure_indices": [offset + index for index in group],
                "new_system": new_system,
                "new_page": new_page,
            })
            system_ordinal += 1
            last_source_page = page_index
            previous_end = end

        offset += len(regions)
        total_regions += len(regions)

    return plan, total_regions, errors


def preserve_source_system_layout(
    input_musicxml: str | Path,
    omr_json_path: str | Path,
    output_musicxml: str | Path,
    *,
    systems_per_page: int = 4,
    system_top_tolerance: float = 0.012,
) -> dict[str, Any]:
    """Insert source system/page breaks when OMR geometry maps 1:1 to measures."""
    source = Path(input_musicxml)
    target = Path(output_musicxml)
    tree = etree.parse(
        str(source),
        etree.XMLParser(resolve_entities=False, no_network=True),
    )
    root = tree.getroot()
    parts = [node for node in root if _local(node) == "part"]
    omr = json.loads(Path(omr_json_path).read_text(encoding="utf-8"))
    plan, region_count, plan_errors = _make_break_plan(
        omr,
        systems_per_page=systems_per_page,
        tolerance=system_top_tolerance,
    )
    measure_lists = [
        [node for node in part if _local(node) == "measure"]
        for part in parts
    ]
    report: dict[str, Any] = {
        "engine": "ScoreFlow Source System Layout Preservation",
        "version": "1.0.0",
        "status": "PASS",
        "source_system_count": len(plan),
        "source_measure_regions": region_count,
        "musicxml_parts": len(parts),
        "musicxml_measure_counts": [len(items) for items in measure_lists],
        "systems_per_page_target": systems_per_page,
        "system_break_measures": [],
        "page_break_measures": [],
        "break_plan": plan,
        "warnings": list(plan_errors),
        "principle": (
            "Source OMR system starts are encoded as MusicXML system breaks; "
            "page breaks follow the source page or the configured systems-per-page limit. "
            "Musical events and durations are not changed."
        ),
    }

    if not parts:
        report["status"] = "REVIEW"
        report["warnings"].append("MusicXML contains no parts.")
    elif len(measure_lists[0]) != region_count:
        report["status"] = "REVIEW"
        report["warnings"].append(
            f"OMR measure regions ({region_count}) do not match MusicXML measures ({len(measure_lists[0])})."
        )
    elif any(len(items) != len(measure_lists[0]) for items in measure_lists):
        report["status"] = "REVIEW"
        report["warnings"].append("MusicXML parts have different measure counts.")
    elif plan_errors:
        report["status"] = "REVIEW"
    else:
        for entry in plan:
            index = int(entry["measure_index"])
            if index >= len(measure_lists[0]):
                report["status"] = "REVIEW"
                report["warnings"].append(f"Break measure index {index} is outside the MusicXML score.")
                continue
            for measures in measure_lists:
                measure = measures[index]
                print_node = next(
                    (child for child in measure if _local(child) == "print"),
                    None,
                )
                if print_node is None:
                    namespace = etree.QName(measure).namespace
                    tag = f"{{{namespace}}}print" if namespace else "print"
                    print_node = etree.Element(tag)
                    # MusicXML measure order places <print> before attributes
                    # and the note event stream.
                    measure.insert(0, print_node)
                if entry["new_system"]:
                    print_node.set("new-system", "yes")
                if entry["new_page"]:
                    print_node.set("new-page", "yes")

            measure_number = measure_lists[0][index].get("number") or str(index + 1)
            if entry["new_system"]:
                report["system_break_measures"].append(measure_number)
            if entry["new_page"]:
                report["page_break_measures"].append(measure_number)

    target.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    report["breaks_inserted"] = {
        "new_system": len(report["system_break_measures"]),
        "new_page": len(report["page_break_measures"]),
    }
    report["output"] = target.name
    return report
