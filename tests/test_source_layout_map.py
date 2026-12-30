from __future__ import annotations

import unittest
from types import SimpleNamespace

from scoreflow.domain.models import Duration, Measure, NoteEvent, Pitch, ScoreDocument
from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence
from scoreflow.recognition.contracts import MusicRecognitionArtifact, NoteCandidate, RecognitionStatus
from scoreflow.source_layout_map import attach_source_layout, build_source_layout_map


HASH = "a" * 64
PAGE_HASH = "b" * 64


def _staff(index: int, top: int, confidence: float = 0.99):
    return SimpleNamespace(
        staff_index=index,
        line_y_positions=(top, top + 10, top + 20, top + 30, top + 40),
        spacing_px=10.0,
        confidence=confidence,
    )


def _candidate(event_id: str, measure: str, y: float):
    evidence = SourceEvidence(
        source_sha256=HASH, page_image_sha256=PAGE_HASH, page_index=0,
        bbox=NormalizedBoundingBox(0.2, y, 0.02, 0.01),
    )
    return NoteCandidate(
        event_id=event_id, pitch=Pitch("C", 4), duration=Duration(1),
        is_rest=False, staff_index=1, voice="1", source_order=0,
        confidence=0.98, status=RecognitionStatus.CONFIRMED, evidence=evidence,
        measure_number=measure,
    )


class SourceLayoutMapTests(unittest.TestCase):
    def setUp(self):
        self.source = SimpleNamespace(
            source_sha256=HASH,
            pages=(SimpleNamespace(
                page_index=0, source_page_number=1, pixel_height=1000,
                image_sha256=PAGE_HASH,
                staff_groups=(_staff(1, 100), _staff(2, 600)),
            ),),
        )
        self.score = ScoreDocument(
            title="test", source_sha256=HASH,
            measures=(
                Measure("m1", "1", (NoteEvent("e1", Duration(1), Pitch("C", 4)),)),
                Measure("m2", "2", (NoteEvent("e2", Duration(1), Pitch("D", 4)),)),
            ),
            clefs={},
        )
        self.artifact = MusicRecognitionArtifact(
            source_sha256=HASH, producer_id="test",
            candidates=(_candidate("e1", "1", 0.13), _candidate("e2", "2", 0.63)),
        )

    def test_complete_source_mapping_attaches_exact_system_breaks(self):
        mapping = build_source_layout_map(self.source, self.artifact, self.score)
        self.assertEqual(mapping.status, "PASS")
        attached = attach_source_layout(self.score, mapping)
        self.assertEqual(len(attached.systems), 2)
        self.assertEqual(attached.systems[0].measure_ids, ("m1",))
        self.assertEqual(attached.measures[0].source_system_id, attached.systems[0].system_id)

    def test_mapping_refuses_to_skip_a_detected_source_system(self):
        extra_system_source = SimpleNamespace(
            source_sha256=HASH,
            pages=(SimpleNamespace(
                page_index=0, source_page_number=1, pixel_height=1000,
                image_sha256=PAGE_HASH,
                staff_groups=(_staff(1, 100), _staff(2, 300), _staff(3, 600)),
            ),),
        )
        mapping = build_source_layout_map(extra_system_source, self.artifact, self.score)
        self.assertEqual(mapping.status, "REVIEW")
        self.assertTrue(any("do not cover every detected" in item for item in mapping.blockers))

    def test_mapping_refuses_page_hash_mismatch(self):
        source = SimpleNamespace(**{**self.source.__dict__, "pages": (
            SimpleNamespace(**{**self.source.pages[0].__dict__, "image_sha256": "c" * 64}),
        )})
        mapping = build_source_layout_map(source, self.artifact, self.score)
        self.assertEqual(mapping.status, "REVIEW")
        with self.assertRaises(ValueError):
            attach_source_layout(self.score, mapping)


if __name__ == "__main__":
    unittest.main()
