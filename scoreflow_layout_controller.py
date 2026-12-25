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

    source_report: dict[str, Any] | None = None
    source_starts: list[int] | None = None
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
                page_width_mm=page_width_mm,
                page_height_mm=page_height_mm,
                margin_mm=margin_mm,
                systems_per_page=systems_per_page,
                target_system_count=target_system_count,
                lyric_font_size_pt=lyric_font_size_pt,
                lyric_font_family=lyric_font_family,
                lyric_font_path=lyric_font_path,
                chord_font_size_pt=chord_font_size_pt,
                auto_fit_lyric_size=auto_fit_lyric_size,
                minimum_lyric_font_size_pt=minimum_lyric_font_size_pt,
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
                    auto_fit_lyric_size=auto_fit_lyric_size,
                    minimum_lyric_font_size_pt=minimum_lyric_font_size_pt,
                )
    else:
        if preserve_source_breaks:
            source_fallback_reason = "source_omr_system_map_unavailable"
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
            auto_fit_lyric_size=auto_fit_lyric_size,
            minimum_lyric_font_size_pt=minimum_lyric_font_size_pt,
        )

    authority = (
        "source_breaks_locked_with_v2_content_geometry"
        if source_starts is not None and layout_report.get("status") == "PASS"
        else "v1_phrase_aware_dp_with_v2_content_geometry"
    )
    result = dict(layout_report)
    result.update({
        "engine": "ScoreFlow Unified V1/V2 Layout Controller",
        "version": "1.0.0",
        "layout_authority": authority,
        "source_layout_status": (source_report or {}).get("status", "NOT_APPLICABLE"),
        "source_system_starts_1based": source_starts,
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
