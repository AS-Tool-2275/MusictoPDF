"""Architecture boundaries and project invariants for ScoreFlow."""

PROJECT_NAME = "ScoreFlow"
ARCHITECTURE = "python-native"
FORBIDDEN_ENGRAVING_BACKENDS = frozenset({"verovio"})

PIPELINE_STAGES = (
    "source_analysis",
    "text_recognition",
    "music_recognition",
    "semantic_validation",
    "text_first_layout",
    "note_placement",
    "verse_composition",
    "vector_rendering",
    "output_validation",
)

INVARIANTS = (
    "Recognition must not silently invent source content.",
    "Layout must not change pitch, duration, rests, ties, or lyric text.",
    "Uncertain recognition results must remain reviewable.",
    "Rendering must consume validated domain data.",
    "Source files must remain immutable.",
)
