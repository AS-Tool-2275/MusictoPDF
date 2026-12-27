"""Concurrent DAG scheduler with isolated payloads and atomic checkpoints."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor, as_completed
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import tempfile
from time import perf_counter
from types import MappingProxyType
from typing import Any, Mapping
import uuid
from .contracts import AgentContext, AgentResult, AgentStatus, TaskSpec

@dataclass
class PipelineResult:
    run_id: str
    status: AgentStatus
    results: dict[str, AgentResult]
    started_at: str
    finished_at: str

    @property
    def passed(self) -> bool:
        return self.status == AgentStatus.PASS

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id, "status": self.status.value,
            "started_at": self.started_at, "finished_at": self.finished_at,
            "tasks": {
                name: {
                    "status": result.status.value, "output": result.output,
                    "error": result.error, "started_at": result.started_at,
                    "finished_at": result.finished_at, "duration_ms": result.duration_ms,
                } for name, result in self.results.items()
            },
        }

class AgentOrchestrator:
    """Run independent tasks concurrently and gate dependants on success."""
    def __init__(self, tasks: list[TaskSpec] | tuple[TaskSpec, ...],
                 *, max_workers: int = 4) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be at least 1.")
        self.tasks = {task.name: task for task in tasks}
        if not self.tasks:
            raise ValueError("At least one task is required.")
        if len(self.tasks) != len(tasks):
            raise ValueError("Task names must be unique.")
        self.max_workers = max_workers
        self._validate_graph()

    def _validate_graph(self) -> None:
        for task in self.tasks.values():
            missing = set(task.depends_on) - self.tasks.keys()
            if missing:
                raise ValueError(f"Task {task.name!r} depends on unknown tasks: {sorted(missing)}")
        visiting: set[str] = set()
        visited: set[str] = set()
        def visit(name: str) -> None:
            if name in visiting:
                raise ValueError(f"Dependency cycle detected at task {name!r}.")
            if name in visited:
                return
            visiting.add(name)
            for dependency in self.tasks[name].depends_on:
                visit(dependency)
            visiting.remove(name)
            visited.add(name)
        for name in self.tasks:
            visit(name)

    @staticmethod
    def _run_one(task: TaskSpec, context: AgentContext) -> AgentResult:
        started = perf_counter()
        result = AgentResult(task_name=task.name, status=AgentStatus.RUNNING)
        try:
            output = task.handler(context)
            raw_status = str(output.get("status", "")).upper() if isinstance(output, Mapping) else ""
            if raw_status in {AgentStatus.FAIL.value, AgentStatus.BLOCKED.value}:
                status = AgentStatus.FAIL
            elif raw_status == AgentStatus.REVIEW.value:
                status = AgentStatus.REVIEW
            else:
                status = AgentStatus.PASS
            result.finish(status, output=output,
                          duration_ms=round((perf_counter() - started) * 1000, 3))
        except Exception as exc:
            result.finish(AgentStatus.FAIL, error=f"{type(exc).__name__}: {exc}",
                          duration_ms=round((perf_counter() - started) * 1000, 3))
        return result

    def run(self, inputs: Mapping[str, Any] | None = None, *,
            checkpoint_path: str | Path | None = None,
            run_id: str | None = None) -> PipelineResult:
        run_id = run_id or uuid.uuid4().hex
        started_at = datetime.now(timezone.utc).isoformat()
        base_inputs = deepcopy(dict(inputs or {}))
        # Persist a complete task roster from the start for the monitoring dashboard.
        results: dict[str, AgentResult] = {
            name: AgentResult(task_name=name, status=AgentStatus.PENDING)
            for name in self.tasks
        }
        pending = set(self.tasks)

        def persist() -> None:
            if checkpoint_path is None:
                return
            target = Path(checkpoint_path)
            target.parent.mkdir(parents=True, exist_ok=True)
            statuses_now = {item.status for item in results.values()}
            run_status = (
                AgentStatus.FAIL if AgentStatus.FAIL in statuses_now or AgentStatus.BLOCKED in statuses_now
                else AgentStatus.REVIEW if AgentStatus.REVIEW in statuses_now
                else AgentStatus.RUNNING if AgentStatus.RUNNING in statuses_now or AgentStatus.PENDING in statuses_now
                else AgentStatus.PASS
            )
            payload = {
                "run_id": run_id, "status": run_status.value,
                "started_at": started_at,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "tasks": {
                    name: {
                        "status": item.status.value, "output": item.output,
                        "error": item.error, "started_at": item.started_at,
                        "finished_at": item.finished_at, "duration_ms": item.duration_ms,
                    } for name, item in results.items()
                },
            }
            fd, temporary = tempfile.mkstemp(
                prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    json.dump(payload, stream, ensure_ascii=False, indent=2, default=str)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, target)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)

        # Initial checkpoint records every task as PENDING.
        persist()
        with ThreadPoolExecutor(max_workers=self.max_workers,
                                thread_name_prefix="scoreflow-agent") as pool:
            while pending:
                blocked = [
                    name for name in pending
                    if any(results.get(dep) and results[dep].status in
                           {AgentStatus.FAIL, AgentStatus.BLOCKED}
                           for dep in self.tasks[name].depends_on)
                ]
                for name in blocked:
                    item = AgentResult(task_name=name, status=AgentStatus.BLOCKED)
                    item.finish(AgentStatus.BLOCKED, error="A prerequisite task failed.")
                    results[name] = item
                    pending.remove(name)
                if blocked:
                    persist()
                ready = [
                    name for name in pending
                    if all(dep in results and results[dep].status in
                           {AgentStatus.PASS, AgentStatus.REVIEW}
                           for dep in self.tasks[name].depends_on)
                ]
                if not ready:
                    if pending:
                        for name in sorted(pending):
                            item = AgentResult(task_name=name, status=AgentStatus.BLOCKED)
                            item.finish(AgentStatus.BLOCKED, error="Task could not be scheduled.")
                            results[name] = item
                        pending.clear()
                        persist()
                    break
                futures = {}
                for name in sorted(ready):
                    task = self.tasks[name]
                    dependency_outputs = {dep: deepcopy(results[dep].output) for dep in task.depends_on}
                    context = AgentContext(
                        run_id=run_id, task_name=name,
                        inputs=MappingProxyType(deepcopy(base_inputs)),
                        dependencies=MappingProxyType(dependency_outputs),
                    )
                    results[name] = AgentResult(task_name=name, status=AgentStatus.RUNNING)
                    persist()
                    futures[pool.submit(self._run_one, task, context)] = name
                    pending.remove(name)
                for future in as_completed(futures):
                    name = futures[future]
                    results[name] = future.result()
                    persist()

        statuses = {item.status for item in results.values()}
        overall = (
            AgentStatus.FAIL if AgentStatus.FAIL in statuses or AgentStatus.BLOCKED in statuses
            else AgentStatus.REVIEW if AgentStatus.REVIEW in statuses
            else AgentStatus.PASS
        )
        persist()
        return PipelineResult(
            run_id=run_id, status=overall, results=results,
            started_at=started_at, finished_at=datetime.now(timezone.utc).isoformat(),
        )
