"""Complete review-first Text Recognition Agent pipeline."""
from __future__ import annotations

from dataclasses import dataclass

from scoreflow.recognition.contracts import TextRecognitionArtifact
from scoreflow.recognition.paddle_text import (
    PaddleTextOCRConfig,
    PaddleTextRecognitionEngine,
)
from scoreflow.recognition.text_lanes import classify_text_lanes
from scoreflow.source.models import SourceAnalysis


@dataclass(frozen=True, slots=True)
class TextRecognitionAgentConfig:
    ocr: PaddleTextOCRConfig = PaddleTextOCRConfig()
    minimum_ocr_confidence: float = 0.35

    def __post_init__(self) -> None:
        if not 0.0 <= self.minimum_ocr_confidence <= 1.0:
            raise ValueError("minimum_ocr_confidence must be between 0 and 1")


class PaddleTextRecognitionAgent:
    """Run Vietnamese OCR, preserve source evidence and suggest text semantics.

    The agent is a producer only. It does not mutate SourceAnalysis, music
    candidates or the canonical score. Every semantic suggestion is REVIEW.
    """

    agent_name = "text-recognition-paddle-v1"

    def __init__(
        self,
        engine: PaddleTextRecognitionEngine | None = None,
        *,
        config: TextRecognitionAgentConfig | None = None,
    ) -> None:
        self.config = config or TextRecognitionAgentConfig()
        self.engine = engine or PaddleTextRecognitionEngine(config=self.config.ocr)

    def recognize(self, source: SourceAnalysis) -> TextRecognitionArtifact:
        raw = self.engine.recognize(source)
        return classify_text_lanes(
            source,
            raw,
            minimum_ocr_confidence=self.config.minimum_ocr_confidence,
        )
