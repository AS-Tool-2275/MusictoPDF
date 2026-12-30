"""Strict, independent output contracts for the text and music recognizers."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
import re

from fractions import Fraction

from scoreflow.domain.models import Accidental, Duration, Pitch, TimeSignature, KeySignature, Clef
from scoreflow.evidence import SourceEvidence


_SHA256 = re.compile(r"^[0-9a-f]{64}$")


class RecognitionStatus(str, Enum):
    CONFIRMED = "CONFIRMED"
    REVIEW = "REVIEW"
    REJECTED = "REJECTED"


class TextRole(str, Enum):
    TITLE = "TITLE"
    COMPOSER = "COMPOSER"
    LYRIC = "LYRIC"
    VERSE_MARKER = "VERSE_MARKER"
    CHORD = "CHORD"
    CREDIT = "CREDIT"
    UNKNOWN = "UNKNOWN"


def _validate_confidence(value: float) -> None:
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError("confidence must be finite and between 0 and 1")


def _validate_source_hash(value: str) -> None:
    if not _SHA256.fullmatch(value):
        raise ValueError("source_sha256 must be a lowercase SHA-256 hex digest")


@dataclass(frozen=True, slots=True)
class TextSpan:
    span_id: str
    text: str
    role: TextRole
    confidence: float
    status: RecognitionStatus
    evidence: SourceEvidence
    source_order: int
    verse_number: int | None = None
    staff_index: int | None = None
    line_index: int | None = None
    syllabic: str | None = None
    extender: str | None = None
    role_confidence: float | None = None
    classification_method: str | None = None
    classification_reasons: tuple[str, ...] = ()
    reviewed_by: str | None = None
    review_note: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "role", TextRole(self.role))
        object.__setattr__(self, "status", RecognitionStatus(self.status))
        if not self.span_id.strip():
            raise ValueError("span_id must not be empty")
        if not self.text.strip():
            raise ValueError("recognized text must not be empty")
        _validate_confidence(self.confidence)
        if self.source_order < 0:
            raise ValueError("source_order must be non-negative")
        if self.verse_number is not None and self.verse_number < 1:
            raise ValueError("verse_number must be at least 1")
        if self.staff_index is not None and self.staff_index < 1:
            raise ValueError("staff_index must be at least 1")
        if self.line_index is not None and self.line_index < 0:
            raise ValueError("line_index must be non-negative")
        if self.syllabic is not None and self.syllabic not in {"single", "begin", "middle", "end"}:
            raise ValueError("Unsupported syllabic value")
        if self.extender is not None and self.extender not in {"start", "continue", "stop"}:
            raise ValueError("Unsupported lyric extender")
        if self.role_confidence is not None:
            _validate_confidence(self.role_confidence)
        if self.classification_method is not None and not self.classification_method.strip():
            raise ValueError("classification_method must not be empty")
        if any(not reason.strip() for reason in self.classification_reasons):
            raise ValueError("classification reasons must not be empty")
        if self.reviewed_by is not None and not self.reviewed_by.strip():
            raise ValueError("reviewed_by must not be empty when provided")
        if self.review_note is not None and not self.review_note.strip():
            raise ValueError("review_note must not be empty when provided")
        if self.status is RecognitionStatus.CONFIRMED and self.role is TextRole.UNKNOWN:
            raise ValueError("An UNKNOWN text role cannot be confirmed")

    def to_dict(self) -> dict[str, object]:
        box = self.evidence.bbox
        return {
            "span_id": self.span_id,
            "text": self.text,
            "role": self.role.value,
            "ocr_confidence": self.confidence,
            "role_confidence": self.role_confidence,
            "status": self.status.value,
            "source_order": self.source_order,
            "source_sha256": self.evidence.source_sha256,
            "page_image_sha256": self.evidence.page_image_sha256,
            "page_index": self.evidence.page_index,
            "bbox": {"x": box.x, "y": box.y, "width": box.width, "height": box.height},
            "polygon": [list(point) for point in self.evidence.polygon],
            "region_label": self.evidence.region_label,
            "staff_index": self.staff_index,
            "line_index": self.line_index,
            "verse_number": self.verse_number,
            "syllabic": self.syllabic,
            "extender": self.extender,
            "classification_method": self.classification_method,
            "classification_reasons": list(self.classification_reasons),
            "reviewed_by": self.reviewed_by,
            "review_note": self.review_note,
        }


@dataclass(frozen=True, slots=True)
class NoteCandidate:
    event_id: str
    pitch: Pitch | None
    duration: Duration | None
    is_rest: bool
    staff_index: int
    voice: str
    source_order: int
    confidence: float
    status: RecognitionStatus
    evidence: SourceEvidence
    onset: Fraction = Fraction(0)
    accidental: Accidental | None = None
    notated_type: str | None = None
    dots: int = 0
    tie_start: bool = False
    tie_stop: bool = False
    beam_group_id: str | None = None
    beams: tuple[tuple[str, int, str], ...] = ()
    chord_tone: bool = False
    measure_number: str | None = None
    reviewed_by: str | None = None
    review_note: str | None = None
    engine_pitch: Pitch | None = None
    engine_duration: Duration | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", RecognitionStatus(self.status))
        if self.accidental is not None:
            object.__setattr__(self, "accidental", Accidental(self.accidental))
        object.__setattr__(self, "onset", Fraction(self.onset))
        if self.onset < 0:
            raise ValueError("candidate onset must be non-negative")
        if self.notated_type is not None and self.notated_type not in {
            "maxima", "long", "breve", "whole", "half", "quarter", "eighth",
            "16th", "32nd", "64th", "128th", "256th", "512th", "1024th",
        }:
            raise ValueError("Unsupported notated note type")
        if self.dots < 0 or self.dots > 4:
            raise ValueError("dots must be between 0 and 4")
        if self.is_rest and (self.accidental is not None or self.tie_start or self.tie_stop or self.chord_tone or self.beams):
            raise ValueError("A rest cannot carry accidental, tie, chord-tone or beam data")
        for beam in self.beams:
            if len(beam) != 3 or not beam[0] or beam[1] < 1 or beam[2] not in {"begin", "continue", "end", "forward hook", "backward hook"}:
                raise ValueError("Invalid beam observation")
        if self.reviewed_by is not None and not self.reviewed_by.strip():
            raise ValueError("reviewed_by must not be empty")
        if self.review_note is not None and not self.review_note.strip():
            raise ValueError("review_note must not be empty")
        if not self.event_id.strip():
            raise ValueError("event_id must not be empty")
        if self.staff_index < 1:
            raise ValueError("staff_index must be at least 1")
        if not self.voice.strip():
            raise ValueError("voice must not be empty")
        if self.source_order < 0:
            raise ValueError("source_order must be non-negative")
        _validate_confidence(self.confidence)
        if self.is_rest and self.pitch is not None:
            raise ValueError("A rest candidate cannot carry a pitch")
        if self.status is RecognitionStatus.CONFIRMED and self.duration is None:
            raise ValueError("A confirmed music event requires an exact duration")
        if self.status is RecognitionStatus.CONFIRMED and not self.is_rest and self.pitch is None:
            raise ValueError("A confirmed pitched event requires a pitch")


@dataclass(frozen=True, slots=True)
class TextRecognitionArtifact:
    source_sha256: str
    producer_id: str
    spans: tuple[TextSpan, ...]

    def __post_init__(self) -> None:
        _validate_source_hash(self.source_sha256)
        if not self.producer_id.strip():
            raise ValueError("producer_id must not be empty")
        identifiers = [span.span_id for span in self.spans]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Text span identifiers must be unique within an artifact")
        if any(span.evidence.source_sha256 != self.source_sha256 for span in self.spans):
            raise ValueError("Text evidence must reference the artifact source")

    def to_dict(self) -> dict[str, object]:
        role_counts = {role.value: 0 for role in TextRole}
        status_counts = {status.value: 0 for status in RecognitionStatus}
        for span in self.spans:
            role_counts[span.role.value] += 1
            status_counts[span.status.value] += 1
        return {
            "source_sha256": self.source_sha256,
            "producer_id": self.producer_id,
            "span_count": len(self.spans),
            "role_counts": role_counts,
            "status_counts": status_counts,
            "spans": [span.to_dict() for span in self.spans],
        }


@dataclass(frozen=True, slots=True)
class MusicRecognitionArtifact:
    source_sha256: str
    producer_id: str
    candidates: tuple[NoteCandidate, ...]
    measure_candidates: tuple["MusicMeasureCandidate", ...] = ()
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _validate_source_hash(self.source_sha256)
        if not self.producer_id.strip():
            raise ValueError("producer_id must not be empty")
        identifiers = [candidate.event_id for candidate in self.candidates]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Music event identifiers must be unique within an artifact")
        if any(candidate.evidence.source_sha256 != self.source_sha256 for candidate in self.candidates):
            raise ValueError("Music evidence must reference the artifact source")
        if any(item.evidence.source_sha256 != self.source_sha256 for item in self.measure_candidates):
            raise ValueError("Measure evidence must reference the artifact source")
        measure_ids = [item.measure_id for item in self.measure_candidates]
        if len(measure_ids) != len(set(measure_ids)):
            raise ValueError("Music measure candidate identifiers must be unique")

    def to_dict(self) -> dict[str, object]:
        return {
            "source_sha256": self.source_sha256,
            "producer_id": self.producer_id,
            "candidate_count": len(self.candidates),
            "measure_candidate_count": len(self.measure_candidates),
            "warnings": list(self.warnings),
            "candidates": [
                {
                    "event_id": item.event_id,
                    "pitch": None if item.pitch is None else item.pitch.to_dict(),
                    "duration_quarter_units": (
                        None if item.duration is None else {
                            "numerator": item.duration.quarter_units.numerator,
                            "denominator": item.duration.quarter_units.denominator,
                        }
                    ),
                    "is_rest": item.is_rest,
                    "staff_index": item.staff_index,
                    "voice": item.voice,
                    "source_order": item.source_order,
                    "confidence": item.confidence,
                    "status": item.status.value,
                    "page_index": item.evidence.page_index,
                    "page_image_sha256": item.evidence.page_image_sha256,
                    "bbox": {
                        "x": item.evidence.bbox.x, "y": item.evidence.bbox.y,
                        "width": item.evidence.bbox.width, "height": item.evidence.bbox.height,
                    },
                    "polygon": [list(point) for point in item.evidence.polygon],
                    "onset": {"numerator": item.onset.numerator, "denominator": item.onset.denominator},
                    "accidental": None if item.accidental is None else item.accidental.value,
                    "notated_type": item.notated_type,
                    "dots": item.dots,
                    "tie_start": item.tie_start,
                    "tie_stop": item.tie_stop,
                    "beam_group_id": item.beam_group_id,
                    "beams": [{"group_id": group_id, "level": level, "state": state} for group_id, level, state in item.beams],
                    "chord_tone": item.chord_tone,
                    "measure_number": item.measure_number,
                    "reviewed_by": item.reviewed_by,
                    "review_note": item.review_note,
                    "engine_pitch": None if item.engine_pitch is None else item.engine_pitch.to_dict(),
                    "engine_duration_quarter_units": (
                        None if item.engine_duration is None else {
                            "numerator": item.engine_duration.quarter_units.numerator,
                            "denominator": item.engine_duration.quarter_units.denominator,
                        }
                    ),
                }
                for item in self.candidates
            ],
            "measure_candidates": [
                {
                    "measure_id": item.measure_id,
                    "measure_number": item.measure_number,
                    "staff_index": item.staff_index,
                    "source_order": item.source_order,
                    "confidence": item.confidence,
                    "status": item.status.value,
                    "page_index": item.evidence.page_index,
                    "page_image_sha256": item.evidence.page_image_sha256,
                    "bbox": {
                        "x": item.evidence.bbox.x, "y": item.evidence.bbox.y,
                        "width": item.evidence.bbox.width, "height": item.evidence.bbox.height,
                    },
                    "time_signature": (
                        None if item.time_signature is None else {
                            "numerator": item.time_signature.numerator,
                            "denominator": item.time_signature.denominator,
                            "symbol": item.time_signature.symbol,
                        }
                    ),
                    "key_signature": (
                        None if item.key_signature is None else {
                            "fifths": item.key_signature.fifths,
                            "mode": item.key_signature.mode,
                        }
                    ),
                    "clef": (
                        None if item.clef is None else {
                            "sign": item.clef.sign.value,
                            "line": item.clef.line,
                            "octave_change": item.clef.octave_change,
                        }
                    ),
                }
                for item in self.measure_candidates
            ],
        }


@dataclass(frozen=True, slots=True)
class MusicMeasureCandidate:
    measure_id: str
    measure_number: str
    staff_index: int
    source_order: int
    confidence: float
    status: RecognitionStatus
    evidence: SourceEvidence
    time_signature: TimeSignature | None = None
    key_signature: KeySignature | None = None
    clef: Clef | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", RecognitionStatus(self.status))
        if not self.measure_id.strip() or not self.measure_number.strip():
            raise ValueError("measure identifiers must not be empty")
        if self.staff_index < 1 or self.source_order < 0:
            raise ValueError("invalid measure staff or source order")
        _validate_confidence(self.confidence)


@dataclass(frozen=True, slots=True)
class RecognitionBundle:
    """A read-only pair of independent outputs tied to the same source."""

    source_sha256: str
    text: TextRecognitionArtifact
    music: MusicRecognitionArtifact

    def __post_init__(self) -> None:
        _validate_source_hash(self.source_sha256)
        if self.text.source_sha256 != self.source_sha256:
            raise ValueError("Text artifact source hash does not match the bundle")
        if self.music.source_sha256 != self.source_sha256:
            raise ValueError("Music artifact source hash does not match the bundle")
