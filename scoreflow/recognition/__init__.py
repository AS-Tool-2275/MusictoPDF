"""Independent text and music recognition artifact contracts and adapters."""

from .contracts import (
    MusicMeasureCandidate,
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
from .preview import render_music_overlay, render_text_overlay
from .review import TextReviewDecision, apply_text_reviews
from .music_review import MusicReviewDecision, apply_music_reviews
from .reconciliation import (
    AnchorProposal,
    AnchorProposalArtifact,
    propose_anchor_reconciliation,
)
from .musicxml_bridge import (
    ChordAnchor, LyricAnchor, MusicXMLBridgeError, build_score_from_reviewed_music,
)
from .music_evaluation import MusicRecognitionEvaluation, evaluate_music_recognition
from .json_music_engine import JSONMusicRecognitionEngine, MusicEnginePayloadError
from .homr_engine import HomrConfig, HomrExecutionError, HomrMusicRecognitionEngine
from .music_agent import (
    MusicMeasureObservation,
    MusicPageObservations,
    MusicRecognitionAgent,
    MusicRecognitionAgentConfig,
    MusicRecognitionEngine,
    MusicSymbolObservation,
)

__all__ = [
    "AnchorProposal",
    "AnchorProposalArtifact",
    "propose_anchor_reconciliation",
    "AgentRunResult",
    "AgentStatus",
    "MusicRecognitionArtifact",
    "MusicXMLBridgeError",
    "LyricAnchor",
    "ChordAnchor",
    "build_score_from_reviewed_music",
    "MusicMeasureCandidate",
    "MusicMeasureObservation",
    "MusicPageObservations",
    "MusicRecognitionAgent",
    "MusicReviewDecision",
    "MusicRecognitionEvaluation",
    "JSONMusicRecognitionEngine",
    "HomrConfig",
    "HomrExecutionError",
    "HomrMusicRecognitionEngine",
    "MusicEnginePayloadError",
    "MusicRecognitionAgentConfig",
    "MusicRecognitionEngine",
    "MusicSymbolObservation",
    "NoteCandidate",
    "PaddleTextOCRConfig",
    "PaddleTextRecognitionEngine",
    "PaddleTextRecognitionAgent",
    "TextRecognitionAgentConfig",
    "TextRecognitionEvaluation",
    "TextRecognitionMatch",
    "TextReviewDecision",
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
    "render_music_overlay",
    "apply_text_reviews",
    "apply_music_reviews",
    "evaluate_music_recognition",
    "run_recognition_agents",
]
