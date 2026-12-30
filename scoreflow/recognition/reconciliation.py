"""Conservative source-evidence reconciliation proposals for lyrics and chords.

This module proposes anchors only. It never confirms OCR/OMR, rewrites note data,
infers melismas, or creates MusicXML. Every matched proposal remains REVIEW.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import exp
from typing import Iterable

from scoreflow.recognition.contracts import (
    MusicRecognitionArtifact,
    NoteCandidate,
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
)


@dataclass(frozen=True, slots=True)
class AnchorProposal:
    proposal_id: str
    span_id: str
    role: TextRole
    text: str
    page_index: int
    staff_index: int | None
    line_index: int | None
    verse_number: int | None
    event_ids: tuple[str, ...]
    confidence: float
    status: RecognitionStatus
    reason: str
    horizontal_distance: float | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "role", TextRole(self.role))
        object.__setattr__(self, "status", RecognitionStatus(self.status))
        if not self.proposal_id.strip() or not self.span_id.strip():
            raise ValueError("Proposal and span IDs must not be empty.")
        if not self.text.strip():
            raise ValueError("Proposal text must not be empty.")
        if self.page_index < 0:
            raise ValueError("page_index must be non-negative.")
        if self.staff_index is not None and self.staff_index < 1:
            raise ValueError("staff_index must be positive.")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("proposal confidence must be between 0 and 1.")
        if self.status is not RecognitionStatus.REVIEW:
            raise ValueError("Anchor proposals must remain REVIEW until human confirmation.")
        if self.horizontal_distance is not None and self.horizontal_distance < 0:
            raise ValueError("horizontal_distance must be non-negative.")

    @property
    def proposed_event_id(self) -> str | None:
        return self.event_ids[0] if len(self.event_ids) == 1 else None

    def to_dict(self) -> dict[str, object]:
        return {
            "proposal_id": self.proposal_id,
            "span_id": self.span_id,
            "role": self.role.value,
            "text": self.text,
            "page_index": self.page_index,
            "staff_index": self.staff_index,
            "line_index": self.line_index,
            "verse_number": self.verse_number,
            "event_ids": list(self.event_ids),
            "confidence": self.confidence,
            "status": self.status.value,
            "reason": self.reason,
            "horizontal_distance": self.horizontal_distance,
        }


@dataclass(frozen=True, slots=True)
class AnchorProposalArtifact:
    source_sha256: str
    text_producer_id: str
    music_producer_id: str
    proposals: tuple[AnchorProposal, ...]
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if len(self.source_sha256) != 64 or any(
            char not in "0123456789abcdef" for char in self.source_sha256
        ):
            raise ValueError("source_sha256 must be a lowercase SHA-256 digest.")
        if not self.text_producer_id.strip() or not self.music_producer_id.strip():
            raise ValueError("Recognition producer IDs must not be empty.")
        ids = [item.proposal_id for item in self.proposals]
        if len(ids) != len(set(ids)):
            raise ValueError("Proposal IDs must be unique.")

    def to_dict(self) -> dict[str, object]:
        return {
            "source_sha256": self.source_sha256,
            "text_producer_id": self.text_producer_id,
            "music_producer_id": self.music_producer_id,
            "proposal_count": len(self.proposals),
            "matched_count": sum(bool(item.event_ids) for item in self.proposals),
            "review_count": len(self.proposals),
            "warnings": list(self.warnings),
            "proposals": [item.to_dict() for item in self.proposals],
        }


@dataclass(frozen=True, slots=True)
class _EventGroup:
    page_index: int
    staff_index: int
    center_x: float
    width: float
    candidates: tuple[NoteCandidate, ...]
    primary: NoteCandidate | None
    ambiguity: str | None

    @property
    def event_id(self) -> str | None:
        return self.primary.event_id if self.primary is not None else None


def _center_x(candidate: NoteCandidate) -> float:
    box = candidate.evidence.bbox
    return box.x + box.width / 2.0


def _span_center_x(span) -> float:
    box = span.evidence.bbox
    return box.x + box.width / 2.0


def _cluster_note_events(candidates: Iterable[NoteCandidate]) -> tuple[_EventGroup, ...]:
    ordered = sorted(
        (
            item for item in candidates
            if not item.is_rest and item.status is not RecognitionStatus.REJECTED
        ),
        key=lambda item: (
            item.evidence.page_index,
            item.staff_index,
            _center_x(item),
            item.source_order,
        ),
    )
    raw_groups: list[list[NoteCandidate]] = []
    for candidate in ordered:
        center = _center_x(candidate)
        box = candidate.evidence.bbox
        threshold = max(0.003, box.width * 0.45)
        if raw_groups:
            last_group = raw_groups[-1]
            representative = last_group[0]
            same_lane = (
                candidate.evidence.page_index == representative.evidence.page_index
                and candidate.staff_index == representative.staff_index
                and candidate.measure_number == representative.measure_number
                and candidate.onset == representative.onset
            )
            previous_center = sum(_center_x(item) for item in last_group) / len(last_group)
            if same_lane and abs(center - previous_center) <= max(
                threshold,
                max(item.evidence.bbox.width for item in last_group) * 0.45,
            ):
                last_group.append(candidate)
                continue
        raw_groups.append([candidate])

    groups: list[_EventGroup] = []
    for members in raw_groups:
        primary_candidates = [item for item in members if not item.chord_tone]
        primary = None
        ambiguity = None
        if len(primary_candidates) == 1:
            primary = primary_candidates[0]
        elif len(members) == 1:
            primary = members[0]
        elif len(primary_candidates) > 1:
            ambiguity = "Several independent note events occupy the same horizontal onset."
        else:
            ambiguity = "The onset contains chord-tone candidates but no unique primary event."
        boxes = [item.evidence.bbox for item in members]
        left = min(item.x for item in boxes)
        right = max(item.x + item.width for item in boxes)
        groups.append(_EventGroup(
            page_index=members[0].evidence.page_index,
            staff_index=members[0].staff_index,
            center_x=sum(_center_x(item) for item in members) / len(members),
            width=right - left,
            candidates=tuple(members),
            primary=primary,
            ambiguity=ambiguity,
        ))
    return tuple(groups)


def _proposal(
    span,
    *,
    event_ids: tuple[str, ...] = (),
    confidence: float = 0.0,
    reason: str,
    distance: float | None = None,
) -> AnchorProposal:
    return AnchorProposal(
        proposal_id=f"anchor-proposal:{span.span_id}",
        span_id=span.span_id,
        role=span.role,
        text=span.text,
        page_index=span.evidence.page_index,
        staff_index=span.staff_index,
        line_index=span.line_index,
        verse_number=span.verse_number,
        event_ids=event_ids,
        confidence=max(0.0, min(1.0, confidence)),
        status=RecognitionStatus.REVIEW,
        reason=reason,
        horizontal_distance=distance,
    )


def _match_quality(span, group: _EventGroup) -> tuple[float, float]:
    box = span.evidence.bbox
    tolerance = max(0.012, (box.width + group.width) / 2.0 + 0.006)
    distance = abs(_span_center_x(span) - group.center_x)
    return distance / tolerance, distance


def _align_lyric_line(spans, groups: tuple[_EventGroup, ...]) -> dict[str, tuple[_EventGroup | None, float, float]]:
    """Monotonic one-to-one alignment. Extra notes may be skipped; text is never reordered."""
    tokens = sorted(spans, key=lambda item: (_span_center_x(item), item.source_order))
    n, m = len(tokens), len(groups)
    skip_token_cost = 2.2
    skip_note_cost = 0.18
    costs = [[0.0] * (m + 1) for _ in range(n + 1)]
    choices: list[list[str]] = [[""] * (m + 1) for _ in range(n + 1)]

    for i in range(n - 1, -1, -1):
        costs[i][m] = skip_token_cost + costs[i + 1][m]
        choices[i][m] = "skip-token"
    for j in range(m - 1, -1, -1):
        costs[n][j] = skip_note_cost + costs[n][j + 1]
        choices[n][j] = "skip-note"

    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            distance_ratio, _ = _match_quality(tokens[i], groups[j])
            match_cost = (
                distance_ratio + (0.75 if groups[j].ambiguity else 0.0)
                if distance_ratio <= 1.0 else skip_token_cost + skip_note_cost + 1.0
            ) + costs[i + 1][j + 1]
            skip_token = skip_token_cost + costs[i + 1][j]
            skip_note = skip_note_cost + costs[i][j + 1]
            best = min(
                (match_cost, "match"),
                (skip_token, "skip-token"),
                (skip_note, "skip-note"),
                key=lambda item: item[0],
            )
            costs[i][j], choices[i][j] = best

    result: dict[str, tuple[_EventGroup | None, float, float]] = {}
    i = j = 0
    while i < n and j < m:
        choice = choices[i][j]
        if choice == "match":
            ratio, distance = _match_quality(tokens[i], groups[j])
            if ratio <= 1.0 and groups[j].primary is not None:
                recognition_confidence = min(
                    tokens[i].confidence,
                    groups[j].primary.confidence,
                    tokens[i].role_confidence if tokens[i].role_confidence is not None else 1.0,
                )
                quality = exp(-ratio) * recognition_confidence
                result[tokens[i].span_id] = (groups[j], quality, distance)
            else:
                result[tokens[i].span_id] = (None, 0.0, distance)
            i += 1
            j += 1
        elif choice == "skip-token":
            result[tokens[i].span_id] = (None, 0.0, None)
            i += 1
        else:
            j += 1
    for token in tokens[i:]:
        result[token.span_id] = (None, 0.0, None)
    return result


def propose_anchor_reconciliation(
    text_artifact: TextRecognitionArtifact,
    music_artifact: MusicRecognitionArtifact,
) -> AnchorProposalArtifact:
    """Propose conservative lyric/chord anchors from source-linked page geometry.

    A proposal is always REVIEW. A match never confirms a text span, a note
    candidate, syllabic semantics, melisma, or an anchor in canonical MusicXML.
    """
    if text_artifact.source_sha256 != music_artifact.source_sha256:
        raise ValueError("Text and music artifacts refer to different source documents.")

    text_page_hashes: dict[int, set[str]] = {}
    music_page_hashes: dict[int, set[str]] = {}
    for span in text_artifact.spans:
        text_page_hashes.setdefault(span.evidence.page_index, set()).add(
            span.evidence.page_image_sha256
        )
    for candidate in music_artifact.candidates:
        music_page_hashes.setdefault(candidate.evidence.page_index, set()).add(
            candidate.evidence.page_image_sha256
        )

    mismatched_pages = {
        page_index
        for page_index in set(text_page_hashes) & set(music_page_hashes)
        if text_page_hashes[page_index] != music_page_hashes[page_index]
    }
    warnings = tuple(
        f"Page {page_index + 1}: text/music page-image hashes differ; no anchors proposed."
        for page_index in sorted(mismatched_pages)
    )

    groups_by_lane: dict[tuple[int, int], tuple[_EventGroup, ...]] = {}
    candidates_by_lane: dict[tuple[int, int], list[NoteCandidate]] = {}
    for candidate in music_artifact.candidates:
        lane = (candidate.evidence.page_index, candidate.staff_index)
        candidates_by_lane.setdefault(lane, []).append(candidate)
    for lane, candidates in candidates_by_lane.items():
        groups_by_lane[lane] = _cluster_note_events(candidates)

    lyric_lines: dict[tuple[int, int, int, int], list] = {}
    chord_spans = []
    pending: list = []

    for span in text_artifact.spans:
        if span.status is RecognitionStatus.REJECTED:
            continue
        if span.role not in {TextRole.LYRIC, TextRole.CHORD}:
            continue
        if span.evidence.page_index in mismatched_pages:
            pending.append(_proposal(
                span, reason="Source page image hash mismatch; page evidence is not comparable."
            ))
            continue
        if span.staff_index is None:
            pending.append(_proposal(
                span, reason="No unique source staff assignment is available for this text span."
            ))
            continue
        if span.role is TextRole.LYRIC:
            if span.line_index is None:
                pending.append(_proposal(
                    span, reason="Lyric line identity is unresolved; no note anchor proposed."
                ))
                continue
            if len(span.text.split()) != 1:
                pending.append(_proposal(
                    span, reason="OCR span contains multiple syllables; split into source-linked word boxes before anchoring."
                ))
                continue
            lyric_lines.setdefault(
                (span.evidence.page_index, span.staff_index, span.verse_number, span.line_index),
                [],
            ).append(span)
        else:
            chord_spans.append(span)

    for (page_index, staff_index, verse_number, line_index), spans in sorted(lyric_lines.items()):
        groups = groups_by_lane.get((page_index, staff_index), ())
        matches = _align_lyric_line(spans, groups)
        for span in spans:
            group, confidence, distance = matches.get(span.span_id, (None, 0.0, None))
            if group is None:
                reason = "No unique monotonic note anchor lies within the source-geometry tolerance."
                if groups and any(item.ambiguity for item in groups):
                    reason += " Coincident chord/voice noteheads remain ambiguous."
                pending.append(_proposal(span, reason=reason, distance=distance))
            else:
                pending.append(_proposal(
                    span,
                    event_ids=(group.event_id,),
                    confidence=confidence,
                    reason=(
                        "Monotonic geometric match on the same page/staff/source line; "
                        + ("verse number is unconfirmed and remains blank. " if span.verse_number is None else "")
                        + "Human confirmation required."
                    ),
                    distance=distance,
                ))

    for span in chord_spans:
        groups = groups_by_lane.get((span.evidence.page_index, span.staff_index), ())
        scored = sorted(
            ((_match_quality(span, group), group) for group in groups),
            key=lambda item: item[0][0],
        )
        if not scored:
            pending.append(_proposal(span, reason="No note candidates exist on the same source page and staff."))
            continue
        (ratio, distance), group = scored[0]
        tied = (
            len(scored) > 1
            and abs(scored[1][0][0] - ratio) <= 0.03
        )
        if ratio > 1.0:
            pending.append(_proposal(
                span, reason="No note anchor lies within the chord-label geometry tolerance.",
                distance=distance,
            ))
        elif tied or group.primary is None:
            pending.append(_proposal(
                span, reason="Nearest chord-to-note anchor is ambiguous; manual review is required.",
                distance=distance,
            ))
        else:
            recognition_confidence = min(
                span.confidence,
                group.primary.confidence,
                span.role_confidence if span.role_confidence is not None else 1.0,
            )
            pending.append(_proposal(
                span,
                event_ids=(group.primary.event_id,),
                confidence=exp(-ratio) * recognition_confidence,
                reason="Nearest same-page/same-staff chord anchor proposal; human confirmation required.",
                distance=distance,
            ))

    pending.sort(key=lambda item: (item.page_index, item.staff_index or 0, item.role.value, item.span_id))
    return AnchorProposalArtifact(
        source_sha256=text_artifact.source_sha256,
        text_producer_id=text_artifact.producer_id,
        music_producer_id=music_artifact.producer_id,
        proposals=tuple(pending),
        warnings=warnings,
    )
