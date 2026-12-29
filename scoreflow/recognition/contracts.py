"""Strict, independent output contracts for the text and music recognizers."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import math
import re

from scoreflow.domain.models import Duration, Pitch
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

    def __post_init__(self) -> None:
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
        if self.status is RecognitionStatus.CONFIRMED and self.role is TextRole.UNKNOWN:
            raise ValueError("An UNKNOWN text role cannot be confirmed")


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

    def __post_init__(self) -> None:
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


@dataclass(frozen=True, slots=True)
class MusicRecognitionArtifact:
    source_sha256: str
    producer_id: str
    candidates: tuple[NoteCandidate, ...]

    def __post_init__(self) -> None:
        _validate_source_hash(self.source_sha256)
        if not self.producer_id.strip():
            raise ValueError("producer_id must not be empty")
        identifiers = [candidate.event_id for candidate in self.candidates]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("Music event identifiers must be unique within an artifact")
        if any(candidate.evidence.source_sha256 != self.source_sha256 for candidate in self.candidates):
            raise ValueError("Music evidence must reference the artifact source")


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
