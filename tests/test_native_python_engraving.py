"""End-to-end tests for the Python-native vector engraver."""
from __future__ import annotations

from fractions import Fraction
import unittest

import pymupdf

from scoreflow.domain.models import (
    Clef, ClefSign, Duration, KeySignature, LyricSyllable, Measure, NoteEvent,
    Pitch, ScoreDocument, Slur, TimeSignature,
)
from scoreflow.engraving.python_renderer import EngravingError, render_score_pdf


def build_score(measure_count=7):
    measures = []
    event_counter = 0
    for measure_index in range(measure_count):
        events = []
        for beat, step in enumerate(("C", "D", "E", "F")):
            event_counter += 1
            tie_start = measure_index == 0 and beat == 3
            tie_stop = measure_index == 1 and beat == 0
            pitch_step = "C" if tie_start or tie_stop else step
            events.append(NoteEvent(
                f"e{event_counter}",
                Duration(Fraction(1)),
                Pitch(pitch_step, 4),
                onset=Fraction(beat),
                tie_start=tie_start,
                tie_stop=tie_stop,
                lyrics=(LyricSyllable(("Lạy", "Chúa", "con", "đến")[beat], 1),),
            ))
        measures.append(Measure(
            f"m{measure_index+1}", str(measure_index+1), tuple(events),
            time_signature=TimeSignature(4, 4) if measure_index == 0 else None,
            key_signature=KeySignature(0) if measure_index == 0 else None,
        ))
    return ScoreDocument(
        title="Bài kiểm thử",
        composer="ScoreFlow",
        measures=tuple(measures),
        clefs={1: Clef(ClefSign.G, 2)},
        slurs=(Slur("slur-1", "e3", "e10"),) if measure_count >= 3 else (),
    )


class PythonVectorEngravingTests(unittest.TestCase):
    def test_outputs_selectable_vector_pdf_16x9_and_preserves_score_hash(self):
        score = build_score(7)
        artifact = render_score_pdf(score)
        self.assertTrue(artifact.pdf_bytes.startswith(b"%PDF-"))
        self.assertTrue(artifact.report["release_ready"])
        self.assertTrue(artifact.report["semantic_hash_preserved"])
        self.assertEqual(artifact.report["page_count"], 1)
        document = pymupdf.open(stream=artifact.pdf_bytes, filetype="pdf")
        self.assertEqual(document.page_count, 1)
        for page in document:
            self.assertAlmostEqual(page.rect.width / page.rect.height, 16 / 9, places=3)
            self.assertGreater(len(page.get_drawings()), 0)
            self.assertGreater(len(page.get_text().strip()), 0)
            self.assertEqual(len(page.get_images()), 0)
        document.close()
        self.assertTrue(artifact.preview_png.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))))

    def test_review_score_is_watermarked_and_never_release_ready(self):
        from dataclasses import replace
        score = build_score(1)
        measures = list(score.measures)
        events = list(measures[0].events)
        events[-1] = replace(events[-1], tie_start=True)
        measures[0] = replace(measures[0], events=tuple(events))
        review_score = replace(score, measures=tuple(measures))
        artifact = render_score_pdf(review_score)
        self.assertEqual(artifact.report["status"], "REVIEW")
        self.assertFalse(artifact.report["release_ready"])
        self.assertTrue(artifact.report["preview_only"])
        document = pymupdf.open(stream=artifact.pdf_bytes, filetype="pdf")
        self.assertIn("REVIEW PREVIEW", document[0].get_text())
        document.close()

    def test_fail_validation_blocks_pdf_output(self):
        from dataclasses import replace
        score = build_score(2)
        measures = list(score.measures)
        events = list(measures[1].events)
        events[0] = replace(events[0], pitch=Pitch("D", 4), tie_stop=True)
        measures[1] = replace(measures[1], events=tuple(events))
        invalid = replace(score, measures=tuple(measures))
        with self.assertRaisesRegex(EngravingError, "validation failed"):
            render_score_pdf(invalid)

    def test_unrepresentable_microtonal_accidental_fails_closed(self):
        from dataclasses import replace
        score = build_score(1)
        measures = list(score.measures)
        events = list(measures[0].events)
        events[0] = replace(events[0], pitch=Pitch("C", 4, Fraction(1, 2)))
        measures[0] = replace(measures[0], events=tuple(events))
        unsupported = replace(score, measures=tuple(measures))
        with self.assertRaisesRegex(EngravingError, "microtonal pitch alteration"):
            render_score_pdf(unsupported)


if __name__ == "__main__":
    unittest.main()
