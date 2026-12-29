"""Independent text and music recognition artifact contracts and adapters."""

from .contracts import (
    MusicRecognitionArtifact,
    NoteCandidate,
    RecognitionBundle,
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
    TextSpan,
)
from .paddle_text import PaddleTextOCRConfig, PaddleTextRecognitionEngine
from .text_semantics import classify_text_artifact

__all__ = [
    "MusicRecognitionArtifact",
    "NoteCandidate",
    "PaddleTextOCRConfig",
    "PaddleTextRecognitionEngine",
    "RecognitionBundle",
    "RecognitionStatus",
    "TextRecognitionArtifact",
    "TextRole",
    "TextSpan",
    "classify_text_artifact",
]
