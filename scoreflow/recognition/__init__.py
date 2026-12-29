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
from .text_agent import PaddleTextRecognitionAgent, TextRecognitionAgentConfig
from .text_lanes import classify_text_lanes, classify_text_spans
from .evaluation import (
    TextRecognitionEvaluation,
    TextRecognitionMatch,
    evaluate_text_recognition,
)
from .preview import render_text_overlay

__all__ = [
    "AgentRunResult",
    "AgentStatus",
    "MusicRecognitionArtifact",
    "NoteCandidate",
    "PaddleTextOCRConfig",
    "PaddleTextRecognitionEngine",
    "PaddleTextRecognitionAgent",
    "TextRecognitionAgentConfig",
    "TextRecognitionEvaluation",
    "TextRecognitionMatch",
    "RecognitionBundle",
    "RecognitionExecutionReport",
    "RecognitionStatus",
    "TextRecognitionArtifact",
    "TextRole",
    "TextSpan",
    "classify_text_lanes",
    "classify_text_spans",
    "evaluate_text_recognition",
    "render_text_overlay",
    "run_recognition_agents",
]
