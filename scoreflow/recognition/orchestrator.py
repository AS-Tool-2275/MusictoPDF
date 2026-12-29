"""Parallel, failure-isolated orchestration of independent recognition agents."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from enum import Enum
from typing import Generic, Protocol, TypeVar

from scoreflow.recognition.contracts import (
    MusicRecognitionArtifact,
    RecognitionBundle,
    TextRecognitionArtifact,
)
from scoreflow.source.models import SourceAnalysis


class AgentStatus(str, Enum):
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"


TArtifact = TypeVar("TArtifact")


@dataclass(frozen=True, slots=True)
class AgentRunResult(Generic[TArtifact]):
    agent_name: str
    status: AgentStatus
    artifact: TArtifact | None = None
    error: str | None = None

    def __post_init__(self) -> None:
        if not self.agent_name.strip():
            raise ValueError("agent_name must not be empty")
        if self.status is AgentStatus.COMPLETE:
            if self.artifact is None or self.error is not None:
                raise ValueError("A completed agent result needs an artifact and no error")
        elif self.artifact is not None or not self.error:
            raise ValueError("A failed agent result needs an error and no artifact")


class TextRecognitionAgent(Protocol):
    def recognize(self, source: SourceAnalysis) -> TextRecognitionArtifact:
        ...


class MusicRecognitionAgent(Protocol):
    def recognize(self, source: SourceAnalysis) -> MusicRecognitionArtifact:
        ...


@dataclass(frozen=True, slots=True)
class RecognitionExecutionReport:
    source_sha256: str
    text_result: AgentRunResult[TextRecognitionArtifact]
    music_result: AgentRunResult[MusicRecognitionArtifact]
    bundle: RecognitionBundle | None
    bundle_error: str | None = None

    @property
    def ready_for_reconciliation(self) -> bool:
        return self.bundle is not None

    def to_dict(self) -> dict[str, object]:
        return {
            "source_sha256": self.source_sha256,
            "text_agent": {
                "name": self.text_result.agent_name,
                "status": self.text_result.status.value,
                "error": self.text_result.error,
                "span_count": (
                    len(self.text_result.artifact.spans)
                    if self.text_result.artifact is not None
                    else None
                ),
            },
            "music_agent": {
                "name": self.music_result.agent_name,
                "status": self.music_result.status.value,
                "error": self.music_result.error,
                "event_count": (
                    len(self.music_result.artifact.candidates)
                    if self.music_result.artifact is not None
                    else None
                ),
            },
            "bundle_ready": self.ready_for_reconciliation,
            "bundle_error": self.bundle_error,
        }


def _execute_agent(source: SourceAnalysis, agent: object, expected_type: type, name: str):
    try:
        recognize = getattr(agent, "recognize")
        artifact = recognize(source)
        if not isinstance(artifact, expected_type):
            raise TypeError(f"{name} agent returned {type(artifact).__name__}, expected {expected_type.__name__}")
        if artifact.source_sha256 != source.source_sha256:
            raise ValueError(f"{name} agent returned an artifact for a different source")
        return AgentRunResult(name, AgentStatus.COMPLETE, artifact=artifact)
    except Exception as exc:
        return AgentRunResult(
            name,
            AgentStatus.FAILED,
            error=f"{type(exc).__name__}: {exc}",
        )


def run_recognition_agents(
    source: SourceAnalysis,
    text_agent: TextRecognitionAgent,
    music_agent: MusicRecognitionAgent,
    *,
    parallel: bool = True,
) -> RecognitionExecutionReport:
    """Run text and music agents independently; one failure does not erase the other.

    The combined bundle is created only when both agents complete successfully
    and both outputs reference the exact source hash being analyzed.
    """
    if parallel:
        with ThreadPoolExecutor(max_workers=2, thread_name_prefix="scoreflow-agent") as pool:
            text_future = pool.submit(
                _execute_agent, source, text_agent, TextRecognitionArtifact, "text"
            )
            music_future = pool.submit(
                _execute_agent, source, music_agent, MusicRecognitionArtifact, "music"
            )
            text_result = text_future.result()
            music_result = music_future.result()
    else:
        text_result = _execute_agent(
            source, text_agent, TextRecognitionArtifact, "text"
        )
        music_result = _execute_agent(
            source, music_agent, MusicRecognitionArtifact, "music"
        )

    bundle = None
    bundle_error = None
    if (
        text_result.status is AgentStatus.COMPLETE
        and music_result.status is AgentStatus.COMPLETE
    ):
        try:
            bundle = RecognitionBundle(
                source_sha256=source.source_sha256,
                text=text_result.artifact,
                music=music_result.artifact,
            )
        except (TypeError, ValueError) as exc:
            bundle_error = f"{type(exc).__name__}: {exc}"

    return RecognitionExecutionReport(
        source_sha256=source.source_sha256,
        text_result=text_result,
        music_result=music_result,
        bundle=bundle,
        bundle_error=bundle_error,
    )
