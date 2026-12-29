"""Conservative spatial classification of OCR text candidates.

This is a review-oriented heuristic, not a language model. It never confirms a
semantic role automatically and never modifies recognized text.
"""
from __future__ import annotations

from dataclasses import replace
import re
from typing import Sequence

from scoreflow.recognition.contracts import (
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
)
from scoreflow.source.models import PageAnalysis, StaffGroupCandidate


_CHORD_PATTERN = re.compile(
    r"^[A-G](?:#|b)?(?:maj|min|m|M|dim|aug|sus2|sus4|add\d+)?"
    r"(?:m?\d+)?(?:\([#b]?\d+\))?(?:/[A-G](?:#|b)?)?$"
)


def _horizontal_overlap_ratio(
    left: float, right: float, staff: StaffGroupCandidate
) -> float:
    overlap = max(0.0, min(right, float(staff.x_end)) - max(left, float(staff.x_start)))
    span_width = max(1.0, right - left)
    return overlap / span_width


def _staff_lane_candidates(
    span,
    page: PageAnalysis,
    *,
    lyric_gap_spaces: float,
    chord_gap_spaces: float,
) -> tuple[tuple[str, StaffGroupCandidate, float], ...]:
    box = span.evidence.bbox
    left = box.x * page.pixel_width
    right = (box.x + box.width) * page.pixel_width
    top = box.y * page.pixel_height
    bottom = (box.y + box.height) * page.pixel_height
    matches: list[tuple[str, StaffGroupCandidate, float]] = []

    for staff in page.staff_groups:
        if _horizontal_overlap_ratio(left, right, staff) < 0.35:
            continue
        staff_top = float(min(staff.line_y_positions))
        staff_bottom = float(max(staff.line_y_positions))
        spacing = max(1.0, float(staff.spacing_px))
        if top >= staff_bottom:
            gap = top - staff_bottom
            if gap <= lyric_gap_spaces * spacing:
                matches.append(("LYRIC", staff, gap / spacing))
        if bottom <= staff_top:
            gap = staff_top - bottom
            if gap <= chord_gap_spaces * spacing:
                matches.append(("CHORD_LANE", staff, gap / spacing))
    return tuple(matches)


def classify_text_artifact(
    artifact: TextRecognitionArtifact,
    pages: Sequence[PageAnalysis],
    *,
    minimum_confidence: float = 0.55,
    lyric_gap_spaces: float = 6.0,
    chord_gap_spaces: float = 4.0,
) -> TextRecognitionArtifact:
    """Add conservative lyric/chord role suggestions using staff-relative lanes.

    Every changed candidate remains REVIEW. A candidate with no unambiguous
    staff lane remains UNKNOWN. Title/composer/section labels are deliberately
    not inferred by this first classifier.
    """
    if not 0.0 <= minimum_confidence <= 1.0:
        raise ValueError("minimum_confidence must be between 0 and 1")
    if lyric_gap_spaces <= 0 or chord_gap_spaces <= 0:
        raise ValueError("staff lane distances must be positive")

    page_by_index = {page.page_index: page for page in pages}
    if len(page_by_index) != len(pages):
        raise ValueError("Page indices must be unique")

    classified = []
    for span in artifact.spans:
        if span.role is not TextRole.UNKNOWN:
            classified.append(span)
            continue
        if span.status is RecognitionStatus.REJECTED or span.confidence < minimum_confidence:
            classified.append(span)
            continue
        page = page_by_index.get(span.evidence.page_index)
        if page is None:
            classified.append(span)
            continue
        candidates = _staff_lane_candidates(
            span,
            page,
            lyric_gap_spaces=lyric_gap_spaces,
            chord_gap_spaces=chord_gap_spaces,
        )
        if not candidates:
            classified.append(span)
            continue

        chord_text = bool(_CHORD_PATTERN.fullmatch(span.text.strip()))
        desired_lane = "CHORD_LANE" if chord_text else "LYRIC"
        lane_matches = [item for item in candidates if item[0] == desired_lane]
        if not lane_matches:
            classified.append(span)
            continue
        lane_matches.sort(key=lambda item: item[2])
        if len(lane_matches) > 1 and abs(lane_matches[0][2] - lane_matches[1][2]) < 0.25:
            classified.append(span)
            continue
        lane, staff, _distance = lane_matches[0]
        role = TextRole.CHORD if lane == "CHORD_LANE" else TextRole.LYRIC
        classified.append(
            replace(
                span,
                role=role,
                status=RecognitionStatus.REVIEW,
                staff_index=staff.staff_index,
            )
        )

    return TextRecognitionArtifact(
        source_sha256=artifact.source_sha256,
        producer_id=f"{artifact.producer_id}+staff-lane-classifier",
        spans=tuple(classified),
    )
