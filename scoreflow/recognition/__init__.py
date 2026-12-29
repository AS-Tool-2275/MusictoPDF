"""Independent text and music recognition artifact contracts."""

from .contracts import (
    MusicRecognitionArtifact,
    NoteCandidate,
    RecognitionBundle,
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
    TextSpan,
)

__all__ = [
    "MusicRecognitionArtifact",
    "NoteCandidate",
    "RecognitionBundle",
    "RecognitionStatus",
    "TextRecognitionArtifact",
    "TextRole",
    "TextSpan",
]
