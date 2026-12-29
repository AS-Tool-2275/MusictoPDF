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
from .orchestrator import (
    AgentRunResult,
    AgentStatus,
    RecognitionExecutionReport,
    run_recognition_agents,
)
from .paddle_text import PaddleTextOCRConfig, PaddleTextRecognitionEngine
from .text_lanes import classify_text_lanes

__all__ = [
    "AgentRunResult",
    "AgentStatus",
    "MusicRecognitionArtifact",
    "NoteCandidate",
    "PaddleTextOCRConfig",
    "PaddleTextRecognitionEngine",
    "RecognitionBundle",
    "RecognitionExecutionReport",
    "RecognitionStatus",
    "TextRecognitionArtifact",
    "TextRole",
    "TextSpan",
    "classify_text_lanes",
    "run_recognition_agents",
]
