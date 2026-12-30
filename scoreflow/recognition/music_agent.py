"""Review-first music recognition agent contracts and engine adapter.

The agent owns orchestration and provenance in Python. Concrete OMR engines
implement MusicRecognitionEngine and return page-relative observations. Engine
outputs are never auto-confirmed, even when confidence is high.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Protocol, Sequence

from scoreflow.domain.models import Accidental, Clef, Duration, KeySignature, Pitch, TimeSignature
from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence
from scoreflow.recognition.contracts import (
    MusicMeasureCandidate,
    MusicRecognitionArtifact,
    NoteCandidate,
    RecognitionStatus,
)
from scoreflow.source.models import PageAnalysis, SourceAnalysis


@dataclass(frozen=True, slots=True)
class MusicSymbolObservation:
    """One OMR symbol with coordinates relative to its source page."""

    page_index: int
    bbox: NormalizedBoundingBox
    confidence: float
    staff_index: int
    source_order: int
    pitch: Pitch | None = None
    duration: Duration | None = None
    is_rest: bool = False
    voice: str = "1"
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
    polygon: tuple[tuple[float, float], ...] = ()

    def __post_init__(self) -> None:
        if self.page_index < 0 or self.staff_index < 1 or self.source_order < 0:
            raise ValueError("invalid page, staff or source order")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        if not self.voice.strip():
            raise ValueError("voice must not be empty")
        object.__setattr__(self, "onset", Fraction(self.onset))
        if self.onset < 0:
            raise ValueError("onset must be non-negative")
        if self.is_rest and self.pitch is not None:
            raise ValueError("a rest observation cannot carry a pitch")
        if self.is_rest and (self.chord_tone or self.beams):
            raise ValueError("a rest observation cannot carry chord or beam data")
        for beam in self.beams:
            if len(beam) != 3 or not beam[0] or beam[1] < 1 or beam[2] not in {"begin", "continue", "end", "forward hook", "backward hook"}:
                raise ValueError("invalid beam observation")
        if self.is_rest and self.duration is None:
            raise ValueError("a rest observation requires a duration candidate")
        if not self.is_rest and self.pitch is None and self.duration is None:
            raise ValueError("an observation must contain at least one musical hypothesis")
        if self.polygon and len(self.polygon) < 3:
            raise ValueError("a symbol polygon needs at least three points")


@dataclass(frozen=True, slots=True)
class MusicMeasureObservation:
    page_index: int
    measure_number: str
    staff_index: int
    source_order: int
    bbox: NormalizedBoundingBox
    confidence: float
    time_signature: TimeSignature | None = None
    key_signature: KeySignature | None = None
    clef: Clef | None = None
    polygon: tuple[tuple[float, float], ...] = ()

    def __post_init__(self) -> None:
        if self.page_index < 0 or self.staff_index < 1 or self.source_order < 0:
            raise ValueError("invalid measure page, staff or source order")
        if not self.measure_number.strip():
            raise ValueError("measure_number must not be empty")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("confidence must be between 0 and 1")
        if self.polygon and len(self.polygon) < 3:
            raise ValueError("measure polygon needs at least three points")


@dataclass(frozen=True, slots=True)
class MusicPageObservations:
    page_index: int
    page_image_sha256: str
    symbols: tuple[MusicSymbolObservation, ...] = ()
    measures: tuple[MusicMeasureObservation, ...] = ()
    warnings: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.page_index < 0:
            raise ValueError("page_index must be non-negative")
        for item in (*self.symbols, *self.measures):
            if item.page_index != self.page_index:
                raise ValueError("engine output mixes observations from different pages")


class MusicRecognitionEngine(Protocol):
    """A pluggable OMR backend. Must return coordinates on the input raster."""

    engine_id: str

    def recognize_page(self, page: PageAnalysis) -> MusicPageObservations:
        ...


@dataclass(frozen=True, slots=True)
class MusicRecognitionAgentConfig:
    producer_id: str = "music-recognition-agent-v1"
    minimum_confidence: float = 0.0

    def __post_init__(self) -> None:
        if not self.producer_id.strip():
            raise ValueError("producer_id must not be empty")
        if not 0.0 <= self.minimum_confidence <= 1.0:
            raise ValueError("minimum_confidence must be between 0 and 1")


class MusicRecognitionAgent:
    """Turn engine observations into immutable, source-bound REVIEW candidates."""

    def __init__(
        self,
        engine: MusicRecognitionEngine,
        config: MusicRecognitionAgentConfig | None = None,
    ) -> None:
        self.engine = engine
        self.config = config or MusicRecognitionAgentConfig()

    @staticmethod
    def _evidence(source: SourceAnalysis, page: PageAnalysis, bbox, polygon, label: str):
        return SourceEvidence(
            source_sha256=source.source_sha256,
            page_image_sha256=page.image_sha256,
            page_index=page.page_index,
            bbox=bbox,
            region_label=label,
            polygon=polygon,
        )

    def recognize(self, source: SourceAnalysis) -> MusicRecognitionArtifact:
        candidates: list[NoteCandidate] = []
        measure_candidates: list[MusicMeasureCandidate] = []
        warnings: list[str] = []
        seen_orders: set[tuple[int, int]] = set()
        seen_measure_orders: set[tuple[int, int]] = set()

        for page in source.pages:
            result = self.engine.recognize_page(page)
            if not isinstance(result, MusicPageObservations):
                raise TypeError("music engine must return MusicPageObservations")
            if result.page_index != page.page_index:
                raise ValueError("music engine returned observations for a different page")
            if result.page_image_sha256 != page.image_sha256:
                raise ValueError("music engine output is bound to a different page raster")
            warnings.extend(result.warnings)

            for observation in sorted(result.symbols, key=lambda item: item.source_order):
                order_key = (page.page_index, observation.source_order)
                if order_key in seen_orders:
                    raise ValueError("duplicate music source_order on one page")
                seen_orders.add(order_key)
                status = RecognitionStatus.REVIEW
                if observation.confidence < self.config.minimum_confidence:
                    warnings.append(
                        f"Low-confidence symbol retained for review: page={page.page_index + 1}, "
                        f"order={observation.source_order}."
                    )
                evidence = self._evidence(
                    source, page, observation.bbox, observation.polygon, "music-symbol"
                )
                candidates.append(NoteCandidate(
                    event_id=f"p{page.page_index + 1}-event-{observation.source_order + 1}",
                    pitch=observation.pitch,
                    duration=observation.duration,
                    is_rest=observation.is_rest,
                    staff_index=observation.staff_index,
                    voice=observation.voice,
                    source_order=observation.source_order,
                    confidence=observation.confidence,
                    status=status,
                    evidence=evidence,
                    onset=observation.onset,
                    accidental=observation.accidental,
                    notated_type=observation.notated_type,
                    dots=observation.dots,
                    tie_start=observation.tie_start,
                    tie_stop=observation.tie_stop,
                    beam_group_id=observation.beam_group_id,
                    beams=observation.beams,
                    chord_tone=observation.chord_tone,
                    measure_number=observation.measure_number,
                ))

            for observation in sorted(result.measures, key=lambda item: item.source_order):
                measure_order_key = (page.page_index, observation.source_order)
                if measure_order_key in seen_measure_orders:
                    raise ValueError("duplicate measure source_order on one page")
                seen_measure_orders.add(measure_order_key)
                evidence = self._evidence(
                    source, page, observation.bbox, observation.polygon, "music-measure"
                )
                measure_candidates.append(MusicMeasureCandidate(
                    measure_id=f"p{page.page_index + 1}-measure-{observation.source_order + 1}",
                    measure_number=observation.measure_number,
                    staff_index=observation.staff_index,
                    source_order=observation.source_order,
                    confidence=observation.confidence,
                    status=RecognitionStatus.REVIEW,
                    evidence=evidence,
                    time_signature=observation.time_signature,
                    key_signature=observation.key_signature,
                    clef=observation.clef,
                ))

        return MusicRecognitionArtifact(
            source_sha256=source.source_sha256,
            producer_id=f"{self.config.producer_id}:{self.engine.engine_id}",
            candidates=tuple(candidates),
            measure_candidates=tuple(measure_candidates),
            warnings=tuple(warnings),
        )
