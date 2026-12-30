"""Dependency-checked 19-stage ScoreFlow orchestration framework.

Text/lyric, chord, metadata and music recognition are independent source-derived
streams. They meet only at reconciliation. A missing worker is never silently
treated as PASS; REVIEW may flow to preview stages but cannot become PASS.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from enum import Enum
import time
from typing import Any, Callable, Mapping


class StageStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PASS = "PASS"
    REVIEW = "REVIEW"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"
    SKIPPED = "SKIPPED"


@dataclass(frozen=True, slots=True)
class StageSpec:
    name: str
    dependencies: tuple[str, ...]
    description: str


@dataclass(frozen=True, slots=True)
class StageContext:
    run_id: str
    stage_name: str
    inputs: Mapping[str, Any]
    dependencies: Mapping[str, Any]


@dataclass(slots=True)
class StageResult:
    stage_name: str
    status: StageStatus
    output: Any = None
    error: str | None = None
    duration_ms: float = 0.0


@dataclass(frozen=True, slots=True)
class PipelineResult:
    run_id: str
    status: str
    stages: tuple[StageResult, ...]
    outputs: Mapping[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status,
            "stages": [
                {
                    "stage_name": item.stage_name,
                    "status": item.status.value,
                    "error": item.error,
                    "duration_ms": round(item.duration_ms, 2),
                }
                for item in self.stages
            ],
        }


# Source-derived evidence remains separate until reconciliation. In particular,
# lyrics_ocr and chord_ocr do not depend on OMR and must still run when OMR fails.
TASKS = (
    StageSpec("source_metadata", (), "Extract title/composer candidates with source provenance."),
    StageSpec("source_preprocess", (), "Rasterize immutable source pages and detect staff geometry."),
    StageSpec("knowledge_research", (), "Retrieve relevant notation and renderer references."),
    StageSpec("omr", ("source_preprocess",), "Recognize note/rest candidates; retain REVIEW until checked."),
    StageSpec("lyrics_ocr", ("source_preprocess",), "Recognize lyric candidates independently from note recognition."),
    StageSpec("chord_ocr", ("source_preprocess",), "Recognize chord candidates independently from note recognition."),
    StageSpec("omr_rest_reconciliation", ("omr", "source_preprocess"), "Diagnose rest candidates with source evidence; never mutate events automatically."),
    StageSpec("section_lyric_normalization", ("lyrics_ocr",), "Normalize lyric rows/sections without changing recognized text."),
    StageSpec("source_metadata_apply", ("source_metadata",), "Apply only source metadata explicitly confirmed by review."),
    StageSpec("typography_resolution", ("chord_ocr",), "Resolve chord display forms without changing chord identity."),
    StageSpec(
        "reconciliation",
        ("omr_rest_reconciliation", "section_lyric_normalization", "source_metadata_apply", "typography_resolution"),
        "Join independent evidence and create explicit lyric/chord-to-event proposals; unresolved mappings remain REVIEW.",
    ),
    StageSpec("musicxml_qa", ("reconciliation",), "Validate the reconciled canonical MusicXML semantics."),
    StageSpec("musicxml_theory_qa", ("musicxml_qa",), "Run read-only notation/theory checks."),
    StageSpec("layout", ("musicxml_qa", "musicxml_theory_qa"), "Build one authoritative 16:9 layout without changing musical events."),
    StageSpec("musicxml_integrity_qa", ("reconciliation", "layout"), "Compare canonical semantics before and after layout."),
    StageSpec("render_pdf", ("layout", "musicxml_qa", "musicxml_theory_qa", "musicxml_integrity_qa"), "Render the exact QA-approved canonical score."),
    StageSpec("pdf_visual_qa", ("render_pdf", "musicxml_qa", "layout", "source_preprocess"), "Inspect actual PDF geometry, text and notation clearance."),
    StageSpec(
        "independent_validator",
        ("omr", "reconciliation", "musicxml_qa", "musicxml_theory_qa", "musicxml_integrity_qa", "render_pdf", "pdf_visual_qa"),
        "Reconcile independent evidence and assign the final release state.",
    ),
    StageSpec("knowledge_curator", ("knowledge_research", "independent_validator", "musicxml_integrity_qa"), "Retain only validated knowledge and run evidence."),
)


def validate_dag(tasks: tuple[StageSpec, ...] = TASKS) -> tuple[tuple[str, ...], ...]:
    names = [item.name for item in tasks]
    if len(names) != len(set(names)):
        raise ValueError("DAG stage names must be unique.")
    known = set(names)
    for task in tasks:
        if len(task.dependencies) != len(set(task.dependencies)):
            raise ValueError(f"Duplicate dependencies in stage {task.name}.")
        missing = set(task.dependencies) - known
        if missing:
            raise ValueError(f"Unknown dependencies for {task.name}: {sorted(missing)}")
    remaining = {item.name: set(item.dependencies) for item in tasks}
    levels: list[tuple[str, ...]] = []
    completed: set[str] = set()
    while remaining:
        ready = tuple(item.name for item in tasks if item.name in remaining and remaining[item.name] <= completed)
        if not ready:
            raise ValueError("DAG contains a cycle.")
        levels.append(ready)
        completed.update(ready)
        for name in ready:
            remaining.pop(name)
    return tuple(levels)


def session_process_log(statuses: Mapping[str, str] | None = None) -> tuple[dict[str, str], ...]:
    """Return the 19-stage process log using only caller-supplied observed states."""
    observed = dict(statuses or {})
    allowed = {item.value for item in StageStatus} | {"PENDING", "NOT_CONNECTED"}
    rows = []
    for task in TASKS:
        status = str(observed.get(task.name, "NOT_CONNECTED")).upper()
        if status not in allowed:
            raise ValueError(f"Unknown process-log status {status!r} for {task.name}.")
        rows.append({
            "stage": task.name,
            "status": status,
            "depends_on": ", ".join(task.dependencies) or "—",
            "description": task.description,
        })
    return tuple(rows)


def run_pipeline(
    handlers: Mapping[str, Callable[[StageContext], Any]],
    *,
    inputs: Mapping[str, Any] | None = None,
    tasks: tuple[StageSpec, ...] = TASKS,
    max_workers: int = 4,
    run_id: str = "scoreflow-run",
) -> PipelineResult:
    if max_workers < 1:
        raise ValueError("max_workers must be positive.")
    levels = validate_dag(tasks)
    specs = {item.name: item for item in tasks}
    results: dict[str, StageResult] = {}
    outputs: dict[str, Any] = {}
    initial = dict(inputs or {})

    for level in levels:
        runnable: list[str] = []
        for name in level:
            dependencies = specs[name].dependencies
            failed = [dep for dep in dependencies if results[dep].status in {StageStatus.FAIL, StageStatus.BLOCKED}]
            missing_outputs = [dep for dep in dependencies if results[dep].status is StageStatus.SKIPPED]
            if failed or missing_outputs:
                results[name] = StageResult(
                    name, StageStatus.BLOCKED,
                    error=f"Blocked by dependencies: {failed + missing_outputs}",
                )
            elif name not in handlers:
                results[name] = StageResult(name, StageStatus.SKIPPED, error="No worker is registered for this stage.")
            else:
                runnable.append(name)

        def execute(name: str) -> StageResult:
            start = time.perf_counter()
            context = StageContext(
                run_id=run_id,
                stage_name=name,
                inputs=initial,
                dependencies={dep: outputs.get(dep) for dep in specs[name].dependencies},
            )
            try:
                value = handlers[name](context)
                raw_status = value.get("status", "REVIEW") if isinstance(value, Mapping) else "REVIEW"
                status = StageStatus(str(raw_status).upper())
                if status in {StageStatus.PENDING, StageStatus.RUNNING, StageStatus.BLOCKED, StageStatus.SKIPPED}:
                    raise ValueError(f"Handler returned invalid terminal status {status.value}.")
                return StageResult(name, status, output=value, duration_ms=(time.perf_counter() - start) * 1000)
            except Exception as exc:
                return StageResult(
                    name, StageStatus.FAIL,
                    error=f"{type(exc).__name__}: {exc}",
                    duration_ms=(time.perf_counter() - start) * 1000,
                )

        if runnable:
            with ThreadPoolExecutor(max_workers=min(max_workers, len(runnable))) as pool:
                futures = {pool.submit(execute, name): name for name in runnable}
                for future in as_completed(futures):
                    result = future.result()
                    results[result.stage_name] = result
                    if result.status in {StageStatus.PASS, StageStatus.REVIEW}:
                        outputs[result.stage_name] = result.output

    ordered = tuple(results[item.name] for item in tasks)
    if any(item.status is StageStatus.FAIL for item in ordered):
        status = "FAIL"
    elif any(item.status in {StageStatus.REVIEW, StageStatus.BLOCKED, StageStatus.SKIPPED} for item in ordered):
        status = "REVIEW"
    else:
        status = "PASS"
    return PipelineResult(run_id, status, ordered, outputs)
