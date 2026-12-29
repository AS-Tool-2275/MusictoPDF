"""Architecture boundaries and project invariants for ScoreFlow."""

PROJECT_NAME = "ScoreFlow"
ARCHITECTURE = "python-native"
FORBIDDEN_ENGRAVING_BACKENDS = frozenset({"verovio"})

PIPELINE_STAGES = (
    "source_analysis",
    "text_recognition",
    "music_recognition",
    "parallel_recognition_orchestration",
    "text_lane_classification",
    "semantic_validation",
    "text_first_layout",
    "note_placement",
    "verse_composition",
    "vector_rendering",
    "output_validation",
)

RECOGNITION_EXECUTION_POLICY = {
    "parallel_by_default": True,
    "failure_isolation": True,
    "bundle_requires_both_agents": True,
    "bundle_requires_identical_source_sha256": True,
    "retry_policy": "explicit-at-orchestrator-boundary",
}

INVARIANTS = (
    "Recognition must not silently invent source content.",
    "Layout must not change pitch, duration, rests, ties, or lyric text.",
    "Uncertain recognition results must remain reviewable.",
    "Rendering must consume validated domain data.",
    "Source files must remain immutable.",
    "A failed recognition agent must not discard its successful peer's artifact.",
)
