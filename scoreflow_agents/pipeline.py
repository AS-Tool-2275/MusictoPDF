"""Declared ScoreFlow task graph; no production pipeline replacement."""
from __future__ import annotations
from typing import Any, Callable, Mapping
from .contracts import AgentContext, TaskSpec
from .orchestrator import AgentOrchestrator

TASK_DEPENDENCIES = (
    ("source_preprocess", ()),
    ("omr", ("source_preprocess",)),
    ("lyrics_ocr", ("source_preprocess", "omr")),
    ("chord_ocr", ("source_preprocess", "omr")),
    ("musicxml_qa", ("omr", "lyrics_ocr", "chord_ocr")),
    ("layout", ("musicxml_qa",)),
    ("render_pdf", ("layout",)),
    ("pdf_visual_qa", ("render_pdf", "layout")),
    ("independent_validator", ("musicxml_qa", "pdf_visual_qa")),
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
