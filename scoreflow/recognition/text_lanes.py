"""Single conservative semantic classifier for OCR spans on music pages."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
import re
import unicodedata
from typing import Sequence

from scoreflow.recognition.contracts import (
    RecognitionStatus, TextRecognitionArtifact, TextRole, TextSpan,
)
from scoreflow.source.models import PageAnalysis, SourceAnalysis, StaffGroupCandidate


_CHORD = re.compile(
    r"^[A-G](?:[#b♯♭])?(?:(?:maj|min|m|M|dim|aug|sus[24]?|add\d+|ø|°))?"
    r"(?:\d{0,2})?(?:[#b♯♭]\d+)?(?:/[A-G](?:[#b♯])?)?$", re.IGNORECASE
)
_VERSE = re.compile(r"^(?:(?P<number>[1-9]\d?)[.)]|D\.?K\.?|ĐK|ĐIỆP\s+KHÚC|CHORUS)$", re.IGNORECASE)
_NUMERIC = re.compile(r"^\d{1,2}[.)]?$")
_COMPOSER_PREFIX = re.compile(r"^(?:nhạc|sáng\s*tác|music\s*by|composer)\s*[:：-]", re.IGNORECASE)
_CREDIT_PREFIX = re.compile(
    r"^(?:lời(?:\s*ca)?|dịch|chuyển\s*ngữ|hòa\s*âm|phối\s*khí|imprimatur|"
    r"bản\s*quyền|copyright|©|trình\s*bày|ca\s*sĩ)\s*[:：-]", re.IGNORECASE
)


def _text(value: str) -> str:
    return unicodedata.normalize("NFC", value).strip()


def _box(span: TextSpan, page: PageAnalysis) -> tuple[float, float, float, float]:
    b = span.evidence.bbox
    return b.x * page.pixel_width, b.y * page.pixel_height, (b.x+b.width)*page.pixel_width, (b.y+b.height)*page.pixel_height


def _overlap(left: float, right: float, staff: StaffGroupCandidate) -> float:
    width = max(1.0, min(right-left, staff.x_end-staff.x_start))
    return max(0.0, min(right, staff.x_end)-max(left, staff.x_start)) / width


def _staff_candidate(span: TextSpan, page: PageAnalysis, staffs: Sequence[StaffGroupCandidate]):
    left, top, right, bottom = _box(span, page)
    value = _text(span.text)
    found = []
    ordered = sorted(staffs, key=lambda s: s.line_y_positions[0])
    # Duplicate/near-duplicate staff detections make the staff assignment
    # ambiguous. Do not silently choose one merely because of tuple order.
    for first_index, first in enumerate(ordered):
        for second in ordered[first_index + 1:]:
            same_vertical_region = (
                abs(first.line_y_positions[0] - second.line_y_positions[0]) <= 2
                and abs(first.line_y_positions[-1] - second.line_y_positions[-1]) <= 2
            )
            shared_text_lane = (
                _overlap(left, right, first) >= .20
                and _overlap(left, right, second) >= .20
            )
            if same_vertical_region and shared_text_lane:
                return None
    for index, staff in enumerate(ordered):
        if staff.confidence < 0.40:
            continue
        space = max(1.0, staff.spacing_px)
        staff_top, staff_bottom = float(staff.line_y_positions[0]), float(staff.line_y_positions[-1])
        next_top = float(ordered[index+1].line_y_positions[0]) if index+1 < len(ordered) else float(page.pixel_height)
        overlap = _overlap(left, right, staff)
        if _CHORD.fullmatch(value):
            gap = staff_top-bottom
            if 0 <= gap <= 4*space and left <= staff.x_end+2*space and right >= staff.x_start-2*space and overlap >= .15:
                found.append((gap/space, TextRole.CHORD, .72, staff.staff_index,
                              "staff-lane-geometry-v1", ("Chord syntax above a detected staff.",), None))
            continue
        gap = top-staff_bottom
        marker, numeric = _VERSE.fullmatch(value), _NUMERIC.fullmatch(value)
        numeric_value = int(value.rstrip(".)")) if numeric else None
        valid_numeric_marker = numeric and numeric_value is not None and numeric_value >= 1
        marker_in_margin = left >= staff.x_start-3*space and right <= staff.x_start+2*space
        in_lyric_band = 0 <= gap <= 6*space and bottom <= next_top
        if (marker or valid_numeric_marker) and in_lyric_band and (overlap >= .20 or marker_in_margin):
            num = marker.group("number") if marker else None
            verse = int(num) if num else numeric_value
            found.append((gap/space, TextRole.VERSE_MARKER, .74, staff.staff_index,
                          "staff-lane-geometry-v1", ("Verse/chorus marker syntax in the lyric lane or left margin.",), verse))
        elif in_lyric_band and overlap >= .20 and not numeric:
            found.append((gap/space, TextRole.LYRIC, .70, staff.staff_index,
                          "staff-lane-geometry-v1", ("Text baseline is below a detected staff in its lyric lane.",), None))
    if not found:
        return None
    found.sort(key=lambda x: (x[0], x[3]))
    if len(found) > 1 and found[1][0]-found[0][0] < .45:
        return None
    return found[0][1:]


def _metadata_candidates(spans: Sequence[TextSpan], page: PageAnalysis, staffs: Sequence[StaffGroupCandidate], *, allow_title: bool):
    result = {}
    unknown = [s for s in spans if s.role is TextRole.UNKNOWN and s.status is not RecognitionStatus.REJECTED]
    for span in unknown:
        value = _text(span.text)
        if _COMPOSER_PREFIX.match(value):
            result[span.span_id] = (TextRole.COMPOSER, .90, "explicit-metadata-prefix-v1",
                                    ("Explicit composer/music-author label detected.",))
        elif _CREDIT_PREFIX.match(value):
            result[span.span_id] = (TextRole.CREDIT, .88, "explicit-metadata-prefix-v1",
                                    ("Explicit lyric/translation/credit label detected.",))
    if not staffs:
        return result
    ordered = sorted(staffs, key=lambda s: s.line_y_positions[0])
    first_top, space = float(ordered[0].line_y_positions[0]), max(1.0, ordered[0].spacing_px)
    eligible = []
    for span in unknown:
        if span.span_id in result or len(_text(span.text)) < 3:
            continue
        left, top, right, bottom = _box(span, page)
        center = (left+right)/2
        if (_CHORD.fullmatch(_text(span.text)) or _VERSE.fullmatch(_text(span.text))
                or _NUMERIC.fullmatch(_text(span.text))):
            continue
        if (0.25*page.pixel_width <= center <= .75*page.pixel_width
                and bottom <= first_top-1.5*space and top <= .22*page.pixel_height):
            eligible.append((span, left, top, right, bottom))
    if allow_title and eligible:
        def score(item):
            span, left, top, right, bottom = item
            return (bottom-top, right-left, -abs((left+right)/2-page.pixel_width/2), -top)
        title_item = max(eligible, key=score)
        title, title_left, title_top, title_right, title_bottom = title_item
        result[title.span_id] = (
            TextRole.TITLE, .64, "first-page-header-layout-v1",
            ("Largest centered text candidate above the first staff on page 1.",),
        )
        title_center = (title_left+title_right)/2
        title_height = title_bottom-title_top
        composer_options = []
        for candidate, left, top, right, bottom in eligible:
            if candidate.span_id == title.span_id:
                continue
            height = bottom-top
            if (top-title_item[4] >= max(2.0, .25*title_height)
                    and top < title_top+.18*page.pixel_height
                    and abs((left+right)/2-title_center) <= .18*page.pixel_width
                    and height <= max(1.0, 1.25*title_height)):
                composer_options.append((candidate, top))
        if composer_options:
            candidate, _ = min(composer_options, key=lambda x: x[1])
            result[candidate.span_id] = (
                TextRole.COMPOSER, .58, "first-page-header-layout-v1",
                ("Centered line below the title candidate and above the first staff; human review required.",),
            )
    for span in unknown:
        if span.span_id in result:
            continue
        if _box(span, page)[3] >= .95*page.pixel_height and len(_text(span.text)) >= 3:
            result[span.span_id] = (
                TextRole.CREDIT, .56, "page-footer-layout-v1",
                ("Text appears in the bottom page margin; human review required.",),
            )
    return result


def _assign_line_indices(spans: list[TextSpan], pages: dict[int, PageAnalysis]) -> list[TextSpan]:
    result = list(spans)
    markers = defaultdict(list)
    for span in result:
        if span.role is TextRole.VERSE_MARKER and span.staff_index is not None and span.verse_number is not None:
            page = pages[span.evidence.page_index]
            top, bottom = _box(span, page)[1], _box(span, page)[3]
            markers[(page.page_index, span.staff_index)].append(((top+bottom)/2, span.verse_number))

    # Attach a numbered marker to lyric spans on the same staff and visual line.
    for index, span in enumerate(result):
        if span.role is not TextRole.LYRIC or span.staff_index is None or span.verse_number is not None:
            continue
        page = pages[span.evidence.page_index]
        top, bottom = _box(span, page)[1], _box(span, page)[3]
        center = (top+bottom)/2
        staff = next((s for s in page.staff_groups if s.staff_index == span.staff_index), None)
        tolerance = max(2.0, (staff.spacing_px if staff else 8.0)*1.5)
        matches = [
            (abs(marker_y-center), number)
            for marker_y, number in markers.get((page.page_index, span.staff_index), [])
            if abs(marker_y-center) <= tolerance
        ]
        if matches:
            matches.sort(key=lambda item: item[0])
            if len(matches) == 1 or matches[1][0]-matches[0][0] > 1.0:
                result[index] = replace(span, verse_number=matches[0][1])

    groups = defaultdict(list)
    for index, span in enumerate(result):
        if span.role is TextRole.LYRIC and span.staff_index is not None:
            page = pages[span.evidence.page_index]
            top, bottom = _box(span, page)[1], _box(span, page)[3]
            staff = next((s for s in page.staff_groups if s.staff_index == span.staff_index), None)
            tolerance = max(2.0, (staff.spacing_px if staff else 8.0)*.45)
            groups[(page.page_index, span.staff_index, span.verse_number)].append((index, (top+bottom)/2, tolerance))
    for items in groups.values():
        items.sort(key=lambda item: item[1])
        line, center = -1, None
        for index, y, tolerance in items:
            if center is None or abs(y-center) > tolerance:
                line += 1
                center = y
            else:
                center = (center+y)/2
            result[index] = replace(result[index], line_index=line)
    return result


def classify_text_spans(artifact: TextRecognitionArtifact, pages: Sequence[PageAnalysis], *,
                         minimum_ocr_confidence: float = .35) -> TextRecognitionArtifact:
    """Classify likely title/composer/credit, lyrics, verse markers and chords.

    Semantic confidence is distinct from OCR text confidence. Every suggestion
    remains REVIEW and ambiguous or low-confidence spans remain UNKNOWN.
    """
    if not 0 <= minimum_ocr_confidence <= 1:
        raise ValueError("minimum_ocr_confidence must be between 0 and 1")
    page_map = {p.page_index: p for p in pages}
    if len(page_map) != len(pages):
        raise ValueError("Page indices must be unique")
    for span in artifact.spans:
        page = page_map.get(span.evidence.page_index)
        if page is None:
            raise ValueError("Text evidence references a page outside the source analysis")
        if span.evidence.page_image_sha256 != page.image_sha256:
            raise ValueError("Text evidence page-image hash does not match the analyzed page")

    output = list(artifact.spans)
    by_page = defaultdict(list)
    for index, span in enumerate(artifact.spans):
        by_page[span.evidence.page_index].append((index, span))
    for page_index, items in by_page.items():
        page = page_map[page_index]
        raw_spans = [s for _, s in items]
        staffs = tuple(page.staff_groups)
        metadata = _metadata_candidates(raw_spans, page, staffs, allow_title=(page_index == min(page_map)))
        for index, span in items:
            if span.role is not TextRole.UNKNOWN or span.status is RecognitionStatus.REJECTED:
                continue
            if span.confidence < minimum_ocr_confidence:
                continue
            candidate = metadata.get(span.span_id)
            if candidate is not None:
                role, role_conf, method, reasons = candidate
                output[index] = replace(
                    span, role=role, status=RecognitionStatus.REVIEW,
                    role_confidence=role_conf, classification_method=method,
                    classification_reasons=reasons,
                )
                continue
            candidate = _staff_candidate(span, page, staffs)
            if candidate is None:
                continue
            role, role_conf, staff_index, method, reasons, verse_number = candidate
            output[index] = replace(
                span, role=role, status=RecognitionStatus.REVIEW,
                evidence=replace(span.evidence, region_label=f"{role.value.lower()}-candidate"),
                staff_index=staff_index,
                verse_number=verse_number if verse_number is not None else span.verse_number,
                role_confidence=role_conf, classification_method=method,
                classification_reasons=reasons,
            )
    output = _assign_line_indices(output, page_map)
    return TextRecognitionArtifact(
        source_sha256=artifact.source_sha256,
        producer_id=f"{artifact.producer_id}+text-semantics-v2",
        spans=tuple(output),
    )


def classify_text_lanes(source: SourceAnalysis, artifact: TextRecognitionArtifact, *,
                         minimum_ocr_confidence: float = .35) -> TextRecognitionArtifact:
    """Source-validated entry point to the canonical semantic classifier."""
    if source.status != "PASS":
        raise ValueError("Text classification requires an accepted SourceAnalysis")
    if source.source_sha256 != artifact.source_sha256:
        raise ValueError("SourceAnalysis and text artifact reference different source files")
    return classify_text_spans(artifact, source.pages, minimum_ocr_confidence=minimum_ocr_confidence)
