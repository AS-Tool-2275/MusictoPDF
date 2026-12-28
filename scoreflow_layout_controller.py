#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Single authority for the combined V1/V2 MusicXML layout flow.

V1 contributes phrase-aware, tie-aware measure grouping.
V2 contributes measured lyric/chord/note widths, multi-verse geometry,
per-system vertical placement, adaptive typography and content invariants.

Source system breaks are retained only when OMR maps the full source score
one-to-one to contiguous MusicXML measures. Otherwise the V1/V2 DP chooses
new breaks. In either case the same optimizer writes all layout directives.
"""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from lxml import etree

from omr_layout_preserve import preserve_source_system_layout
from scoreflow_spacing_optimizer import optimize_musicxml_layout


def _source_system_starts(report: dict[str, Any]) -> list[int]:
    plan = report.get("break_plan") or []
    starts = sorted({
        int(item["measure_index"]) + 1
        for item in plan
        if item.get("measure_index") is not None
    })
    if not starts or starts[0] != 1:
        raise ValueError("Source OMR layout does not start at the first MusicXML measure.")
    if len(starts) != int(report.get("source_system_count", len(starts))):
        raise ValueError("Source OMR system map contains duplicate or missing measure starts.")
    return starts


def _source_page_starts(report: dict[str, Any]) -> list[int]:
    """Return validated 1-based measure starts that begin a source page."""
    plan = report.get("break_plan") or []
    starts = sorted({
        int(item["measure_index"]) + 1
        for item in plan
        if item.get("measure_index") is not None and item.get("new_page")
    })
    if any(value <= 1 for value in starts):
        raise ValueError("Source OMR page breaks must begin after measure 1.")
    return starts


def _musicxml_encoded_system_starts(path: str | Path) -> tuple[list[int], list[int]]:
    """Read validated system starts already encoded in an uploaded MusicXML.

    MusicXML-only runs do not have an OMR JSON source map. In that route, the
    explicit <print new-system="yes"> / <print new-page="yes"> directives are
    the only available source-layout evidence. Preserve them rather than
    silently replacing the score's authored system boundaries with DP breaks.
    """
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.parse(str(path), parser).getroot()
    if etree.QName(root).localname != "score-partwise":
        raise ValueError("MusicXML encoded layout requires a score-partwise document.")

    parts = [node for node in root if etree.QName(node).localname == "part"]
    if not parts:
        raise ValueError("MusicXML has no parts from which to read encoded system breaks.")

    starts_by_part: list[list[int]] = []
    page_starts_by_part: list[list[int]] = []
    measure_counts: set[int] = set()
    for part in parts:
        measures = [
            node for node in part
            if etree.QName(node).localname == "measure"
        ]
        measure_counts.add(len(measures))
        if not measures:
            raise ValueError("MusicXML part has no measures.")

        starts = [1]
        page_starts: list[int] = []
        for index, measure in enumerate(measures, 1):
            print_node = next((
                node for node in measure
                if etree.QName(node).localname == "print"
            ), None)
            if print_node is None:
                continue
            if (
                print_node.get("new-system") == "yes"
                or print_node.get("new-page") == "yes"
            ):
                starts.append(index)
            if print_node.get("new-page") == "yes":
                page_starts.append(index)
        starts_by_part.append(sorted(set(starts)))
        page_starts_by_part.append(page_starts)

    if len(measure_counts) != 1:
        raise ValueError("MusicXML parts have different measure counts.")
    if any(starts != starts_by_part[0] for starts in starts_by_part[1:]):
        raise ValueError("MusicXML parts contain inconsistent encoded system breaks.")
    if any(pages != page_starts_by_part[0] for pages in page_starts_by_part[1:]):
        raise ValueError("MusicXML parts contain inconsistent encoded page breaks.")

    starts = starts_by_part[0]
    if len(starts) <= 1:
        return [], []
    return starts, page_starts_by_part[0]


def apply_unified_score_layout(
    input_musicxml: str | Path,
    output_musicxml: str | Path,
    *,
    omr_json_path: str | None = None,
    page_width_mm: float = 406.4,
    page_height_mm: float = 228.6,
    margin_mm: float = 6.35,
    systems_per_page: int = 4,
    target_system_count: int | None = None,
    lyric_font_size_pt: float = 14.0,
    lyric_font_family: str = "Noto Sans Condensed",
    lyric_font_path: str | None = None,
    chord_font_size_pt: float | None = None,
    auto_fit_lyric_size: bool = False,
    minimum_lyric_font_size_pt: float | None = None,
    preserve_source_breaks: bool = True,
    engraving_style: str = "encore_vocal",
    automation_mode: str = "automatic",
) -> dict[str, Any]:
    """Select one break authority, then run one V1/V2 layout optimizer.

    The original MusicXML is always the optimizer input. The source-layout
    helper is used only to obtain a validated list of measure starts; its
    temporary XML is never promoted as a second competing layout artifact.
    """
    source = Path(input_musicxml)
    target = Path(output_musicxml)
    if not source.is_file():
        raise FileNotFoundError(source)
    if systems_per_page < 1:
        raise ValueError("systems_per_page must be at least 1.")
    if engraving_style != "encore_vocal":
        raise ValueError(f"Unsupported engraving style: {engraving_style}")
    if automation_mode not in {"automatic", "assisted", "manual"}:
        raise ValueError(f"Unsupported automation mode: {automation_mode}")

    # Encore Vocal automatic policy: let the existing V2 optimizer choose the
    # largest safe lyric size and fit each system using measured vocal content.
    # Never create a second layout pass or mutate musical events.
    effective_auto_fit = automation_mode == "automatic" or auto_fit_lyric_size
    effective_minimum_font_size = minimum_lyric_font_size_pt
    if effective_auto_fit and effective_minimum_font_size is None:
        effective_minimum_font_size = float(lyric_font_size_pt) * 0.85

    source_report: dict[str, Any] | None = None
    source_starts: list[int] | None = None
    source_page_starts: list[int] = []
    source_fallback_reason: str | None = None

    if preserve_source_breaks and omr_json_path and Path(omr_json_path).is_file():
        with tempfile.TemporaryDirectory(prefix="scoreflow_source_breaks_") as temp_dir:
            candidate_xml = Path(temp_dir) / "source_break_candidate.musicxml"
            try:
                source_report = preserve_source_system_layout(
                    source,
                    omr_json_path,
                    candidate_xml,
                    systems_per_page=systems_per_page,
                )
                if source_report.get("status") == "PASS":
                    source_starts = _source_system_starts(source_report)
                    source_page_starts = _source_page_starts(source_report)
                else:
                    source_fallback_reason = "; ".join(
                        str(item) for item in source_report.get("warnings", [])
                    ) or "source_system_map_not_confident"
            except Exception as exc:
                source_fallback_reason = f"{type(exc).__name__}: {exc}"
                source_report = {
                    "engine": "ScoreFlow Source System Layout Preservation",
                    "status": "REVIEW",
                    "warnings": [source_fallback_reason],
                }

            layout_report = optimize_musicxml_layout(
                source,
                target,
                omr_json_path=omr_json_path,
                fixed_system_starts_1based=source_starts,
                fixed_page_start_measures_1based=source_page_starts,
                page_width_mm=page_width_mm,
                page_height_mm=page_height_mm,
                margin_mm=margin_mm,
                systems_per_page=systems_per_page,
                target_system_count=target_system_count,
                lyric_font_size_pt=lyric_font_size_pt,
                lyric_font_family=lyric_font_family,
                lyric_font_path=lyric_font_path,
                chord_font_size_pt=chord_font_size_pt,
                auto_fit_lyric_size=effective_auto_fit,
                minimum_lyric_font_size_pt=effective_minimum_font_size,
            )

            # Keep source breaks only when they also fit the physical width.
            # If they do not, choose a new phrase-aware plan with the same
            # optimizer; never layer another layout pass on top of them.
            if source_starts is not None and layout_report.get("status") != "PASS":
                source_fallback_reason = (
                    "source_breaks_do_not_fit_v2_measured_width_or_vertical_constraints"
                )
                source_starts = None
                layout_report = optimize_musicxml_layout(
                    source,
                    target,
                    omr_json_path=omr_json_path,
                    fixed_system_starts_1based=None,
                    page_width_mm=page_width_mm,
                    page_height_mm=page_height_mm,
                    margin_mm=margin_mm,
                    systems_per_page=systems_per_page,
                    target_system_count=target_system_count,
                    lyric_font_size_pt=lyric_font_size_pt,
                    lyric_font_family=lyric_font_family,
                    lyric_font_path=lyric_font_path,
                    chord_font_size_pt=chord_font_size_pt,
                    auto_fit_lyric_size=effective_auto_fit,
                    minimum_lyric_font_size_pt=effective_minimum_font_size,
                )
    else:
        if preserve_source_breaks:
            try:
                source_starts, source_page_starts = _musicxml_encoded_system_starts(source)
                if source_starts:
                    source_report = {
                        "engine": "ScoreFlow MusicXML Encoded Layout Preservation",
                        "version": "1.0.0",
                        "status": "PASS",
                        "source_system_count": len(source_starts),
                        "source_system_starts_1based": source_starts,
                        "source_page_break_before_measure_1based": source_page_starts,
                        "break_plan": [
                            {
                                "measure_index": measure_number - 1,
                                "source_page": None,
                                "source_system": system_number,
                                "new_system": system_number > 1,
                                "new_page": measure_number in source_page_starts,
                            }
                            for system_number, measure_number in enumerate(source_starts, 1)
                        ],
                        "principle": (
                            "Uploaded MusicXML system starts are locked; vertical page packing "
                            "may repaginate them for the selected presentation profile."
                        ),
                    }
                else:
                    source_starts = None
                    source_fallback_reason = "musicxml_encoded_system_breaks_unavailable"
            except Exception as exc:
                source_fallback_reason = f"{type(exc).__name__}: {exc}"
                source_report = {
                    "engine": "ScoreFlow MusicXML Encoded Layout Preservation",
                    "version": "1.0.0",
                    "status": "REVIEW",
                    "warnings": [source_fallback_reason],
                }

        layout_report = optimize_musicxml_layout(
            source,
            target,
            omr_json_path=omr_json_path,
            fixed_system_starts_1based=source_starts,
            fixed_page_start_measures_1based=source_page_starts,
            page_width_mm=page_width_mm,
            page_height_mm=page_height_mm,
            margin_mm=margin_mm,
            systems_per_page=systems_per_page,
            target_system_count=target_system_count,
            lyric_font_size_pt=lyric_font_size_pt,
            lyric_font_family=lyric_font_family,
            lyric_font_path=lyric_font_path,
            chord_font_size_pt=chord_font_size_pt,
            auto_fit_lyric_size=effective_auto_fit,
            minimum_lyric_font_size_pt=effective_minimum_font_size,
        )

        if source_starts is not None and layout_report.get("status") != "PASS":
            source_fallback_reason = (
                "encoded_musicxml_breaks_do_not_fit_v2_measured_width_or_vertical_constraints"
            )
            source_starts = None
            layout_report = optimize_musicxml_layout(
                source,
                target,
                omr_json_path=omr_json_path,
                fixed_system_starts_1based=None,
                page_width_mm=page_width_mm,
                page_height_mm=page_height_mm,
                margin_mm=margin_mm,
                systems_per_page=systems_per_page,
                target_system_count=target_system_count,
                lyric_font_size_pt=lyric_font_size_pt,
                lyric_font_family=lyric_font_family,
                lyric_font_path=lyric_font_path,
                chord_font_size_pt=chord_font_size_pt,
                auto_fit_lyric_size=effective_auto_fit,
                minimum_lyric_font_size_pt=effective_minimum_font_size,
            )

    authority = (
        (
            "source_breaks_locked_with_v2_content_geometry"
            if omr_json_path and Path(omr_json_path).is_file()
            else "musicxml_encoded_breaks_locked_with_v2_content_geometry"
        )
        if source_starts is not None and layout_report.get("status") == "PASS"
        else "v1_phrase_aware_dp_with_v2_content_geometry"
    )
    result = dict(layout_report)
    result.update({
        "engine": "ScoreFlow Unified V1/V2 Layout Controller",
        "version": "1.1.0",
        "engraving_profile": engraving_style,
        "automation_mode": automation_mode,
        "automation_policy": {
            "lyrics_aware_spacing": True,
            "measured_chord_lane": True,
            "phrase_aware_system_breaks": True,
            "largest_safe_lyric_size": effective_auto_fit,
            "minimum_lyric_scale": 0.85 if effective_auto_fit else None,
            "bounded_render_correction_loop": False,
            "unsafe_ambiguity_action": "REVIEW",
        },
        "layout_authority": authority,
        "source_layout_status": (source_report or {}).get("status", "NOT_APPLICABLE"),
        "source_system_starts_1based": source_starts,
        "source_page_break_before_measure_1based": source_page_starts,
        "source_layout_fallback_reason": source_fallback_reason,
        "source_layout_report": source_report,
        "layout_contract": {
            "single_layout_authority": True,
            "measure_boundary_only": True,
            "phrase_and_tie_aware": True,
            "phrase_and_tie_policy": "lock validated source phrasing or use V1 tie/phrase-aware DP",
            "font_measured_lyric_widths": True,
            "all_verse_rows_in_width_and_vertical_metrics": True,
            "chord_demand_in_width_and_next_system_clearance": True,
            "music_event_signature_preserved": result.get("music_content_changed") is False,
            "renderer_must_use_encoded_breaks": True,
        },
    })
    return result
