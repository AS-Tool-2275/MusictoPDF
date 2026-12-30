from __future__ import annotations

import unittest

from scoreflow.domain.models import (
    Clef, ClefSign, Duration, KeySignature, Measure, NoteEvent, Pitch,
    ScoreDocument, StaffSystem, TimeSignature,
)
from scoreflow.domain.musicxml import export_musicxml
from scoreflow.engraving.benchmark import benchmark_renderers


class RendererBenchmarkTests(unittest.TestCase):
    def test_same_canonical_score_is_rendered_by_python_and_verovio(self):
        measure = Measure(
            "m1", "1",
            (NoteEvent("e1", Duration(1), Pitch("C", 4), onset=0),),
            time_signature=TimeSignature(4, 4),
            key_signature=KeySignature(0),
        )
        score = ScoreDocument(
            title="Renderer benchmark fixture",
            part_id="P1",
            part_name="Voice",
            measures=(measure,),
            systems=(StaffSystem("s1", ("m1",), 1, 0, 1),),
            clefs={1: Clef(ClefSign.G, 2)},
        )
        musicxml = export_musicxml(score)
        result = benchmark_renderers(score, musicxml)
        self.assertEqual(result["semantic_integrity"]["preserved"], True)
        self.assertEqual(result["python_native"]["status"], "RENDERED")
        self.assertEqual(result["verovio"]["status"], "RENDERED")
        self.assertEqual(result["comparison_status"], "COMPLETE")


if __name__ == "__main__":
    unittest.main()
