"""Typed contracts shared by ScoreFlow worker agents."""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from time import time
from typing import Any, Callable, Mapping

class AgentStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    PASS = "PASS"
    REVIEW = "REVIEW"
    FAIL = "FAIL"
    BLOCKED = "BLOCKED"

@dataclass(frozen=True)
class TaskSpec:
    """A named task in a directed acyclic workflow."""
    name: str
    handler: Callable[["AgentContext"], Any]
    depends_on: tuple[str, ...] = ()
    description: str = ""

    def __post_init__(self) -> None:
        if not self.name or self.name.strip() != self.name:
            raise ValueError("Task names must be non-empty and trimmed.")
        if self.name in self.depends_on:
            raise ValueError(f"Task {self.name!r} cannot depend on itself.")
        if len(set(self.depends_on)) != len(self.depends_on):
            raise ValueError(f"Task {self.name!r} has duplicate dependencies.")

@dataclass(frozen=True)
class AgentContext:
    """Isolated inputs and completed dependency outputs for one worker."""
    run_id: str
    task_name: str
    inputs: Mapping[str, Any]
    dependencies: Mapping[str, Any]

@dataclass
class AgentResult:
    task_name: str
    status: AgentStatus
    output: Any = None
    error: str | None = None
    started_at: float = field(default_factory=time)
    finished_at: float | None = None
    duration_ms: float | None = None

    def finish(self, status: AgentStatus, *, output: Any = None,
               error: str | None = None, duration_ms: float | None = None) -> None:
        self.status = status
        self.output = output
        self.error = error
        self.finished_at = time()
        self.duration_ms = duration_ms
