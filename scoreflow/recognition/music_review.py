"""Immutable human review and correction for OMR candidates."""
from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Iterable

from scoreflow.domain.models import Accidental, Duration, Pitch
from scoreflow.recognition.contracts import (
    MusicRecognitionArtifact,
    NoteCandidate,
    RecognitionStatus,
)


@dataclass(frozen=True, slots=True)
class MusicReviewDecision:
    event_id: str
    status: RecognitionStatus
    reviewer_id: str
    note: str | None = None
    pitch: Pitch | None = None
    duration: Duration | None = None
    is_rest: bool | None = None
    measure_number: str | None = None
    chord_tone: bool | None = None
    accidental: Accidental | None = None
    clear_accidental: bool = False
    notated_type: str | None = None
    dots: int | None = None
    tie_start: bool | None = None
    tie_stop: bool | None = None
    onset: Fraction | None = None
    staff_index: int | None = None
    voice: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", RecognitionStatus(self.status))
        if self.onset is not None:
            object.__setattr__(self, "onset", Fraction(self.onset))
            if self.onset < 0:
                raise ValueError("onset must be non-negative")
        if self.staff_index is not None and self.staff_index < 1:
            raise ValueError("staff_index must be at least 1")
        if self.voice is not None and not self.voice.strip():
            raise ValueError("voice must not be empty when provided")
        if self.accidental is not None:
            object.__setattr__(self, "accidental", Accidental(self.accidental))
        if self.dots is not None and not 0 <= self.dots <= 4:
            raise ValueError("dots must be between 0 and 4")
        if self.notated_type is not None and self.notated_type.strip() and self.notated_type not in {
            "maxima", "long", "breve", "whole", "half", "quarter", "eighth",
            "16th", "32nd", "64th", "128th", "256th", "512th", "1024th",
        }:
            raise ValueError("Unsupported notated note type")
        if not self.event_id.strip():
            raise ValueError("event_id must not be empty")
        if not self.reviewer_id.strip():
            raise ValueError("reviewer_id is required")
        if self.note is not None and not self.note.strip():
            raise ValueError("review note must not be empty when provided")
        if self.status is RecognitionStatus.CONFIRMED:
            rest = bool(self.is_rest)
            if self.duration is None:
                raise ValueError("a confirmed event requires an exact duration")
            if not rest and self.pitch is None:
                raise ValueError("a confirmed pitched event requires a pitch")
            if rest and self.pitch is not None:
                raise ValueError("a confirmed rest cannot carry a pitch")


def apply_music_reviews(
    artifact: MusicRecognitionArtifact,
    decisions: Iterable[MusicReviewDecision],
) -> MusicRecognitionArtifact:
    """Return a reviewed artifact; retain the original engine hypotheses."""
    decision_list = tuple(decisions)
    identifiers = [item.event_id for item in decision_list]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("an event may receive only one review decision per submission")
    known = {item.event_id for item in artifact.candidates}
    unknown = set(identifiers) - known
    if unknown:
        raise ValueError(f"review references unknown events: {', '.join(sorted(unknown))}")
    by_id = {item.event_id: item for item in decision_list}
    reviewed: list[NoteCandidate] = []
    for candidate in artifact.candidates:
        decision = by_id.get(candidate.event_id)
        if decision is None:
            reviewed.append(candidate)
            continue
        is_rest = candidate.is_rest if decision.is_rest is None else decision.is_rest
        pitch = None if is_rest else (
            candidate.pitch
            if decision.pitch is None and decision.status is not RecognitionStatus.CONFIRMED
            else decision.pitch
        )
        duration = (
            candidate.duration
            if decision.duration is None and decision.status is not RecognitionStatus.CONFIRMED
            else decision.duration
        )
        if is_rest and pitch is not None:
            raise ValueError("a reviewed rest cannot carry a pitch")
        chord_tone = candidate.chord_tone if decision.chord_tone is None else decision.chord_tone
        accidental = (
            None if decision.clear_accidental
            else candidate.accidental if decision.accidental is None
            else decision.accidental
        )
        notated_type = (
            candidate.notated_type if decision.notated_type is None
            else (decision.notated_type.strip() or None)
        )
        dots = candidate.dots if decision.dots is None else decision.dots
        tie_start = candidate.tie_start if decision.tie_start is None else decision.tie_start
        tie_stop = candidate.tie_stop if decision.tie_stop is None else decision.tie_stop
        onset = candidate.onset if decision.onset is None else decision.onset
        staff_index = candidate.staff_index if decision.staff_index is None else decision.staff_index
        voice = candidate.voice if decision.voice is None else decision.voice.strip()
        if is_rest and chord_tone:
            raise ValueError("a reviewed rest cannot be a chord tone")
        if is_rest and (accidental is not None or tie_start or tie_stop):
            raise ValueError("clear accidental and tie markers before converting an event to a rest")
        reviewed.append(replace(
            candidate,
            pitch=pitch,
            duration=duration,
            is_rest=is_rest,
            status=decision.status,
            reviewed_by=decision.reviewer_id.strip(),
            review_note=decision.note,
            measure_number=(candidate.measure_number if decision.measure_number is None else (decision.measure_number.strip() or None)),
            chord_tone=chord_tone,
            accidental=accidental,
            notated_type=notated_type,
            dots=dots,
            tie_start=tie_start,
            tie_stop=tie_stop,
            onset=onset,
            staff_index=staff_index,
            voice=voice,
            engine_pitch=candidate.engine_pitch or candidate.pitch,
            engine_duration=candidate.engine_duration or candidate.duration,
        ))
    return MusicRecognitionArtifact(
        source_sha256=artifact.source_sha256,
        producer_id=f"{artifact.producer_id}+human-review-v1",
        candidates=tuple(reviewed),
        measure_candidates=artifact.measure_candidates,
        warnings=artifact.warnings,
    )
