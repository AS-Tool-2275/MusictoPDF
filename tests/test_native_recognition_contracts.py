"""Tests for independent, evidence-backed recognition artifacts."""
from __future__ import annotations

import unittest
from fractions import Fraction

from scoreflow.domain.models import Duration, Pitch
from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence
from scoreflow.recognition.contracts import (
    MusicRecognitionArtifact,
    NoteCandidate,
    RecognitionBundle,
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
    TextSpan,
)


SOURCE_HASH = "a" * 64
PAGE_HASH = "b" * 64


def evidence(source_hash: str = SOURCE_HASH) -> SourceEvidence:
    return SourceEvidence(
        source_sha256=source_hash,
        page_image_sha256=PAGE_HASH,
        page_index=0,
        bbox=NormalizedBoundingBox(0.1, 0.2, 0.3, 0.1),
        region_label="lyric-lane",
    )


class NativeRecognitionContractTests(unittest.TestCase):
    def test_normalized_bbox_rejects_out_of_page_coordinates(self):
        with self.assertRaises(ValueError):
            NormalizedBoundingBox(0.9, 0.2, 0.2, 0.1)

    def test_evidence_requires_source_hash_and_nonnegative_page(self):
        with self.assertRaises(ValueError):
            SourceEvidence("bad", PAGE_HASH, 0, NormalizedBoundingBox(0, 0, 0.2, 0.2))
        with self.assertRaises(ValueError):
            SourceEvidence(SOURCE_HASH, PAGE_HASH, -1, NormalizedBoundingBox(0, 0, 0.2, 0.2))

    def test_lyric_spans_keep_verse_and_source_evidence_separate(self):
        first = TextSpan(
            "lyric-1", "thương", TextRole.LYRIC, 0.96, RecognitionStatus.CONFIRMED,
            evidence(), source_order=0, verse_number=1, syllabic="single", extender="start",
        )
        second = TextSpan(
            "lyric-2", "nhau", TextRole.LYRIC, 0.84, RecognitionStatus.REVIEW,
            evidence(), source_order=1, verse_number=2,
        )
        artifact = TextRecognitionArtifact(SOURCE_HASH, "text-agent-v1", (first, second))
        self.assertEqual(artifact.spans[0].verse_number, 1)
        self.assertEqual(artifact.spans[1].verse_number, 2)
        self.assertEqual(artifact.spans[0].extender, "start")

    def test_confirmed_music_event_requires_exact_duration_and_pitch(self):
        with self.assertRaises(ValueError):
            NoteCandidate(
                "event-1", None, None, False, 1, "1", 0, 0.99,
                RecognitionStatus.CONFIRMED, evidence(),
            )
        confirmed = NoteCandidate(
            "event-2", Pitch("C", 4), Duration(Fraction(1, 2)), False, 1, "1",
            0, 0.99, RecognitionStatus.CONFIRMED, evidence(),
        )
        self.assertEqual(confirmed.duration.quarter_units, Fraction(1, 2))

    def test_uncertain_music_event_can_retain_partial_evidence_for_review(self):
        candidate = NoteCandidate(
            "event-review", None, None, False, 1, "1", 0, 0.42,
            RecognitionStatus.REVIEW, evidence(),
        )
        artifact = MusicRecognitionArtifact(SOURCE_HASH, "music-agent-v1", (candidate,))
        self.assertIsNone(artifact.candidates[0].pitch)
        self.assertEqual(artifact.candidates[0].status, RecognitionStatus.REVIEW)

    def test_rest_cannot_carry_a_pitch(self):
        with self.assertRaises(ValueError):
            NoteCandidate(
                "rest-1", Pitch("D", 4), Duration(Fraction(1, 1)), True, 1,
                "1", 0, 0.95, RecognitionStatus.CONFIRMED, evidence(),
            )

    def test_bundle_requires_both_agents_to_reference_same_source(self):
        text = TextRecognitionArtifact(SOURCE_HASH, "text-v1", ())
        music = MusicRecognitionArtifact(SOURCE_HASH, "music-v1", ())
        bundle = RecognitionBundle(SOURCE_HASH, text, music)
        self.assertEqual(bundle.text.source_sha256, bundle.music.source_sha256)
        with self.assertRaises(ValueError):
            RecognitionBundle("c" * 64, text, music)

    def test_artifact_rejects_evidence_from_a_different_source(self):
        span = TextSpan(
            "lyric-other-source", "lời", TextRole.LYRIC, 0.9,
            RecognitionStatus.REVIEW, evidence("c" * 64), source_order=0,
        )
        with self.assertRaises(ValueError):
            TextRecognitionArtifact(SOURCE_HASH, "text-v1", (span,))

    def test_text_agent_cannot_silently_confirm_unknown_role(self):
        with self.assertRaises(ValueError):
            TextSpan(
                "unknown-1", "?", TextRole.UNKNOWN, 0.99,
                RecognitionStatus.CONFIRMED, evidence(), source_order=0,
            )


if __name__ == "__main__":
    unittest.main()
