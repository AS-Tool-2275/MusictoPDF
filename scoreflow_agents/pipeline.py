"""Declared ScoreFlow task graph matching the current single-writer flow.

Only source metadata OCR and source preprocessing start independently. All
MusicXML-producing stages remain ordered because they currently write
successive canonical MusicXML artifacts. Read-only MusicXML theory analysis
runs alongside semantic QA after layout; the renderer waits for both gates.
"""
from __future__ import annotations
from typing import Any, Callable, Mapping
from .contracts import AgentContext, TaskSpec
from .orchestrator import AgentOrchestrator

TASK_DEPENDENCIES = (
    ("source_metadata", ()),
    ("source_preprocess", ()),
    ("omr", ("source_preprocess",)),
    ("lyrics_ocr", ("omr", "source_preprocess")),
    ("omr_rest_reconciliation", ("lyrics_ocr", "omr")),
    ("section_lyric_normalization", ("omr_rest_reconciliation", "lyrics_ocr")),
    ("source_metadata_apply", ("section_lyric_normalization", "source_metadata")),
    ("chord_ocr", ("source_metadata_apply", "omr")),
    ("typography_resolution", ("chord_ocr",)),
    ("layout", ("typography_resolution",)),
    ("musicxml_qa", ("layout",)),
    ("musicxml_theory_qa", ("layout",)),
    ("render_pdf", ("musicxml_qa", "musicxml_theory_qa")),
    ("pdf_visual_qa", ("render_pdf",)),
    ("independent_validator", ("musicxml_qa", "musicxml_theory_qa", "pdf_visual_qa")),
)
SCORE_FLOW_TASKS = tuple(name for name, _ in TASK_DEPENDENCIES)

def build_scoreflow_orchestrator(
    handlers: Mapping[str, Callable[[AgentContext], Any]], *, max_workers: int = 4
) -> AgentOrchestrator:
    """Build the DAG from verified handlers; missing stages fail fast."""
    missing = set(SCORE_FLOW_TASKS) - set(handlers)
    extra = set(handlers) - set(SCORE_FLOW_TASKS)
    if missing or extra:
        raise ValueError(
            f"Handler mismatch; missing={sorted(missing)}, extra={sorted(extra)}"
        )
    tasks = [
        TaskSpec(name=name, handler=handlers[name], depends_on=dependencies,
                 description=f"ScoreFlow stage: {name}")
        for name, dependencies in TASK_DEPENDENCIES
    ]
    return AgentOrchestrator(tasks, max_workers=max_workers)
