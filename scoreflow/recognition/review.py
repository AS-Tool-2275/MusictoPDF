"""Explicit human decisions for OCR text spans.

Reviewing a span creates a new immutable artifact; the raw OCR artifact and
source evidence are never mutated.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterable

from scoreflow.recognition.contracts import (
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
)


@dataclass(frozen=True, slots=True)
class TextReviewDecision:
    span_id: str
    role: TextRole
    status: RecognitionStatus
    note: str | None = None

    def __post_init__(self) -> None:
        if not self.span_id.strip():
            raise ValueError("span_id must not be empty")
        object.__setattr__(self, "role", TextRole(self.role))
        object.__setattr__(self, "status", RecognitionStatus(self.status))
        if self.status not in {RecognitionStatus.CONFIRMED, RecognitionStatus.REJECTED}:
            raise ValueError("A human review decision must CONFIRM or REJECT a span")
        if self.status is RecognitionStatus.CONFIRMED and self.role is TextRole.UNKNOWN:
            raise ValueError("A confirmed span must have a known semantic role")
        if self.note is not None and not self.note.strip():
            raise ValueError("Review note must not be empty when provided")


def apply_text_reviews(
    artifact: TextRecognitionArtifact,
    decisions: Iterable[TextReviewDecision],
    *,
    reviewer_id: str,
) -> TextRecognitionArtifact:
    """Return a new artifact with auditable user-confirmed/rejected decisions."""
    if not reviewer_id.strip():
        raise ValueError("reviewer_id is required to apply human decisions")
    decision_list = tuple(decisions)
    decision_ids = [decision.span_id for decision in decision_list]
    if len(decision_ids) != len(set(decision_ids)):
        raise ValueError("A span may receive only one review decision per submission")
    known_ids = {span.span_id for span in artifact.spans}
    unknown = set(decision_ids) - known_ids
    if unknown:
        raise ValueError(f"Review decisions reference unknown spans: {', '.join(sorted(unknown))}")

    by_id = {decision.span_id: decision for decision in decision_list}
    reviewed = tuple(
        replace(
            span,
            role=by_id[span.span_id].role,
            status=by_id[span.span_id].status,
            reviewed_by=reviewer_id.strip(),
            review_note=by_id[span.span_id].note,
            classification_method="human-review-v1",
            classification_reasons=(
                "Human reviewer explicitly confirmed this semantic role."
                if by_id[span.span_id].status is RecognitionStatus.CONFIRMED
                else "Human reviewer explicitly rejected this OCR text span.",
            ),
        ) if span.span_id in by_id else span
        for span in artifact.spans
    )
    return TextRecognitionArtifact(
        source_sha256=artifact.source_sha256,
        producer_id=f"{artifact.producer_id}+human-review-v1",
        spans=reviewed,
    )
