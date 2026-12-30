"""Single layout authority for source-mapped and fallback ScoreFlow engraving."""
from __future__ import annotations

from dataclasses import dataclass

from scoreflow.domain.models import ScoreDocument
from scoreflow.layout.score_layout import ScoreLayoutConfig, ScoreLayoutPlan, layout_score
from scoreflow.source_layout_map import SourceLayoutMap, attach_source_layout


@dataclass(frozen=True, slots=True)
class LayoutControlResult:
    score: ScoreDocument
    plan: ScoreLayoutPlan
    status: str
    authority: str
    warnings: tuple[str, ...]


def build_layout_plan(
    score: ScoreDocument,
    *,
    config: ScoreLayoutConfig | None = None,
    source_mapping: SourceLayoutMap | None = None,
) -> LayoutControlResult:
    """Use validated source breaks when possible; otherwise expose fallback as REVIEW."""
    selected = score
    warnings: list[str] = []
    if source_mapping is not None:
        if source_mapping.status == "PASS":
            selected = attach_source_layout(score, source_mapping)
            authority = "validated_source_system_map"
            status = "PASS"
        else:
            warnings.extend(source_mapping.blockers)
            warnings.append("Source layout map is REVIEW; fallback grouping is for preview only.")
            authority = "python_native_fallback_grouping"
            status = "REVIEW"
    elif score.systems:
        authority = "canonical_score_systems"
        status = "PASS"
    else:
        authority = "python_native_fallback_grouping"
        status = "REVIEW"
        warnings.append("No source-system mapping is attached to this score.")
    plan = layout_score(selected, config=config)
    if warnings:
        plan = ScoreLayoutPlan(
            page_width_px=plan.page_width_px,
            page_height_px=plan.page_height_px,
            page_count=plan.page_count,
            systems=plan.systems,
            measures=plan.measures,
            events=plan.events,
            chords=plan.chords,
            lyrics=plan.lyrics,
            lyric_layouts=plan.lyric_layouts,
            text_first_layouts=plan.text_first_layouts,
            verse_separators=plan.verse_separators,
            lyric_extenders=plan.lyric_extenders,
            source_event_ids=plan.source_event_ids,
            warnings=tuple((*plan.warnings, *warnings)),
        )
    return LayoutControlResult(
        score=selected,
        plan=plan,
        status=status,
        authority=authority,
        warnings=tuple(warnings),
    )
