"""Backward-compatible entry point for the canonical text semantic classifier.

The implementation lives in text_lanes.py so the project has one semantic
classifier rather than two overlapping geometry heuristics.
"""
from __future__ import annotations

from typing import Sequence

from scoreflow.recognition.contracts import TextRecognitionArtifact
from scoreflow.recognition.text_lanes import classify_text_spans
from scoreflow.source.models import PageAnalysis


def classify_text_artifact(
    artifact: TextRecognitionArtifact,
    pages: Sequence[PageAnalysis],
    *,
    minimum_confidence: float = 0.35,
) -> TextRecognitionArtifact:
    """Compatibility wrapper; minimum_confidence is the OCR score floor."""
    return classify_text_spans(
        artifact, pages, minimum_ocr_confidence=minimum_confidence
    )
