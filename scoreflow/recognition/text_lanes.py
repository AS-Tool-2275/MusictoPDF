"""Conservative geometry-based tagging of OCR text lanes.

This module labels candidates only. It never upgrades OCR text to CONFIRMED and
never changes recognized words or musical semantics.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
import re

from scoreflow.recognition.contracts import (
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
    TextSpan,
)
from scoreflow.source.models import PageAnalysis, SourceAnalysis, StaffGroupCandidate


_CHORD_PATTERN = re.compile(
    r"^[A-G](?:[#b♯♭])?"
    r"(?:(?:maj|min|m|M|dim|aug|sus[24]?|add\d+|ø|°))?"
    r"(?:\d{0,2})?(?:[#b♯♭]\d+)?"
    r"(?:/[A-G](?:[#b♯♭])?)?$",
    re.IGNORECASE,
)
_VERSE_MARKER_PATTERN = re.compile(
    r"^(?:(?P<number>[1-9]\d?)[.)]|D\.?K\.?|ĐK|ĐIỆP\s+KHÚC|CHORUS)$",
    re.IGNORECASE,
)
_NUMERIC_MARKER_PATTERN = re.compile(r"^\d{1,2}[.)]?$")


@dataclass(frozen=True, slots=True)
class _StaffGeometry:
    """Lane geometry adapted from the current five-line staff candidate model."""

    staff_index: int
    top: int
    bottom: int
    x_start: int
    x_end: int
    spacing_px: float
    confidence: float


def _staff_geometries(page: PageAnalysis) -> tuple[_StaffGeometry, ...]:
    return tuple(
        _StaffGeometry(
            staff_index=staff.staff_index,
            top=staff.line_y_positions[0],
            bottom=staff.line_y_positions[-1],
            x_start=staff.x_start,
            x_end=staff.x_end,
            spacing_px=staff.spacing_px,
            confidence=staff.confidence,
        )
        for staff in sorted(page.staff_groups, key=lambda item: item.line_y_positions[0])
    )


def _horizontal_overlap(
    text_left: float,
    text_right: float,
    staff: _StaffGeometry,
) -> float:
    overlap = max(0.0, min(text_right, staff.x_end) - max(text_left, staff.x_start))
    return overlap / max(1.0, min(text_right - text_left, staff.x_end - staff.x_start))


def _candidate_for_staff(
    span: TextSpan,
    page: PageAnalysis,
    staff: _StaffGeometry,
    next_staff_top: int,
) -> tuple[TextRole, str, int, int | None] | None:
    box = span.evidence.bbox
    left = box.x * page.pixel_width
    top = box.y * page.pixel_height
    right = (box.x + box.width) * page.pixel_width
    bottom = (box.y + box.height) * page.pixel_height
    spacing = max(1.0, staff.spacing_px)
    overlap = _horizontal_overlap(left, right, staff)
    text = span.text.strip()

    chord_match = bool(_CHORD_PATTERN.fullmatch(text))
    chord_gap = staff.top - bottom
    expanded_x = left <= staff.x_end + 2 * spacing and right >= staff.x_start - 2 * spacing
    if (
        chord_match
        and 0 <= chord_gap <= 4.0 * spacing
        and expanded_x
        and overlap >= 0.15
    ):
        return (
            TextRole.CHORD,
            "chord-lane-candidate",
            staff.staff_index,
            None,
        )

    lyric_gap = top - staff.bottom
    in_lyric_lane = (
        0 <= lyric_gap <= 6.0 * spacing
        and bottom <= next_staff_top
        and overlap >= 0.20
    )
    marker_match = _VERSE_MARKER_PATTERN.fullmatch(text)
    marker_in_margin = (
        left >= staff.x_start - 3.0 * spacing
        and right <= staff.x_start + 2.0 * spacing
    )
    if marker_match and 0 <= lyric_gap <= 6.0 * spacing and bottom <= next_staff_top:
        if marker_in_margin or overlap >= 0.20:
            number = marker_match.group("number")
            return (
                TextRole.VERSE_MARKER,
                "verse-marker-candidate",
                staff.staff_index,
                int(number) if number else None,
            )

    if in_lyric_lane and not chord_match and not _NUMERIC_MARKER_PATTERN.fullmatch(text):
        return (
            TextRole.LYRIC,
            "lyric-lane-candidate",
            staff.staff_index,
            None,
        )
    return None


def classify_text_lanes(
    source: SourceAnalysis,
    artifact: TextRecognitionArtifact,
) -> TextRecognitionArtifact:
    """Tag raw OCR spans as chord/lyric/verse-lane candidates when geometry fits.

    All newly tagged spans remain REVIEW. Title, composer, credits, and ambiguous
    text remain UNKNOWN until stronger semantic evidence is available.
    """
    if source.source_sha256 != artifact.source_sha256:
        raise ValueError("SourceAnalysis and text artifact reference different source files")

    output: list[TextSpan] = []
    pages_by_index = {page.page_index: page for page in source.pages}
    for span in artifact.spans:
        if span.role is not TextRole.UNKNOWN or span.status is RecognitionStatus.REJECTED:
            output.append(span)
            continue
        page = pages_by_index.get(span.evidence.page_index)
        if page is None:
            raise ValueError("Text evidence references a page outside the source analysis")
        if span.evidence.page_image_sha256 != page.image_sha256:
            raise ValueError("Text evidence page-image hash does not match the analyzed page raster")

        staffs = _staff_geometries(page)
        if not staffs:
            output.append(span)
            continue

        possible: list[tuple[float, TextRole, str, int, int | None]] = []
        box = span.evidence.bbox
        text_top = box.y * page.pixel_height
        text_bottom = (box.y + box.height) * page.pixel_height

        for index, staff in enumerate(staffs):
            if staff.confidence < 0.40:
                continue
            next_staff_top = staffs[index + 1].top if index + 1 < len(staffs) else page.pixel_height
            candidate = _candidate_for_staff(span, page, staff, next_staff_top)
            if candidate is None:
                continue
            role, label, staff_index, verse_number = candidate
            distance = (
                abs(staff.top - text_bottom)
                if role is TextRole.CHORD
                else abs(text_top - staff.bottom)
            )
            possible.append((distance, role, label, staff_index, verse_number))

        if not possible:
            output.append(span)
            continue
        _distance, role, label, staff_index, verse_number = min(
            possible, key=lambda item: item[0]
        )
        updated_evidence = replace(span.evidence, region_label=label)
        output.append(
            replace(
                span,
                role=role,
                evidence=updated_evidence,
                staff_index=staff_index,
                verse_number=verse_number if verse_number is not None else span.verse_number,
                status=RecognitionStatus.REVIEW,
            )
        )

    return TextRecognitionArtifact(
        source_sha256=artifact.source_sha256,
        producer_id=f"{artifact.producer_id}+geometry-lanes-v1",
        spans=tuple(output),
    )
