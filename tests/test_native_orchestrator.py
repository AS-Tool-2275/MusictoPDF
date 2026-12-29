"""Tests for parallel, failure-isolated recognition orchestration."""
from __future__ import annotations

from io import BytesIO
import threading
import unittest

from PIL import Image

from scoreflow.recognition.contracts import (
    MusicRecognitionArtifact,
    TextRecognitionArtifact,
)
from scoreflow.recognition.orchestrator import AgentStatus, run_recognition_agents
from scoreflow.source import analyze_source


def make_source():
    image = Image.new("RGB", (320, 240), "white")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return analyze_source(buffer.getvalue(), "blank.png")


class FakeTextAgent:
    def __init__(self, artifact=None, error=None, barrier=None):
        self.artifact = artifact
        self.error = error
        self.barrier = barrier

    def recognize(self, source):
        if self.barrier is not None:
            self.barrier.wait(timeout=2)
        if self.error is not None:
            raise RuntimeError(self.error)
        return self.artifact or TextRecognitionArtifact(source.source_sha256, "fake-text", ())


class FakeMusicAgent:
    def __init__(self, artifact=None, error=None, barrier=None):
        self.artifact = artifact
        self.error = error
        self.barrier = barrier

    def recognize(self, source):
        if self.barrier is not None:
            self.barrier.wait(timeout=2)
        if self.error is not None:
            raise RuntimeError(self.error)
        return self.artifact or MusicRecognitionArtifact(source.source_sha256, "fake-music", ())


class NativeRecognitionOrchestratorTests(unittest.TestCase):
    def test_two_agents_run_in_parallel_and_create_bundle_only_after_success(self):
        source = make_source()
        barrier = threading.Barrier(2)
        report = run_recognition_agents(
            source,
            FakeTextAgent(barrier=barrier),
            FakeMusicAgent(barrier=barrier),
            parallel=True,
        )
        self.assertEqual(report.text_result.status, AgentStatus.COMPLETE)
        self.assertEqual(report.music_result.status, AgentStatus.COMPLETE)
        self.assertTrue(report.ready_for_reconciliation)
        self.assertEqual(report.bundle.source_sha256, source.source_sha256)

    def test_text_agent_failure_does_not_discard_music_result(self):
        source = make_source()
        report = run_recognition_agents(
            source,
            FakeTextAgent(error="ocr unavailable"),
            FakeMusicAgent(),
        )
        self.assertEqual(report.text_result.status, AgentStatus.FAILED)
        self.assertEqual(report.music_result.status, AgentStatus.COMPLETE)
        self.assertIsNone(report.bundle)
        self.assertIn("ocr unavailable", report.text_result.error)

    def test_music_agent_failure_does_not_discard_text_result(self):
        source = make_source()
        report = run_recognition_agents(
            source,
            FakeTextAgent(),
            FakeMusicAgent(error="omr unavailable"),
        )
        self.assertEqual(report.text_result.status, AgentStatus.COMPLETE)
        self.assertEqual(report.music_result.status, AgentStatus.FAILED)
        self.assertIsNone(report.bundle)
        self.assertIn("omr unavailable", report.music_result.error)

    def test_agent_cannot_return_artifact_for_a_different_source(self):
        source = make_source()
        wrong = "c" * 64
        text_agent = FakeTextAgent(
            artifact=TextRecognitionArtifact(wrong, "wrong-text", ())
        )
        report = run_recognition_agents(source, text_agent, FakeMusicAgent())
        self.assertEqual(report.text_result.status, AgentStatus.FAILED)
        self.assertIn("different source", report.text_result.error)
        self.assertIsNone(report.bundle)

    def test_sequential_mode_uses_the_same_contract(self):
        source = make_source()
        report = run_recognition_agents(
            source, FakeTextAgent(), FakeMusicAgent(), parallel=False
        )
        self.assertTrue(report.ready_for_reconciliation)
        self.assertTrue(report.to_dict()["bundle_ready"])


if __name__ == "__main__":
    unittest.main()
