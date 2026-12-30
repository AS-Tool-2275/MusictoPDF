from __future__ import annotations

import unittest
from fractions import Fraction

from scoreflow.domain.models import Duration, Measure, NoteEvent, Pitch, ScoreDocument, StaffSystem
from scoreflow.domain.musicxml import export_musicxml, import_musicxml


def make_score() -> ScoreDocument:
    return ScoreDocument(
        title="Explicit system breaks",
        part_id="P1",
        part_name="Voice",
        measures=(
            Measure("m1", "1", (NoteEvent("e1", Duration(1), Pitch("C", 4)),)),
            Measure("m2", "2", (NoteEvent("e2", Duration(2), Pitch("D", 4)),)),
            Measure("m3", "3", (NoteEvent("e3", Duration(Fraction(1, 2)), Pitch("E", 4)),)),
        ),
        systems=(
            StaffSystem("s1", ("m1", "m2"), 1, 0, 1),
            StaffSystem("s2", ("m3",), 2, 0, 1),
        ),
    )


class MusicXMLSystemBreakTests(unittest.TestCase):
    def test_explicit_system_and_page_breaks_round_trip(self):
        original = make_score()
        xml = export_musicxml(original)
        restored = import_musicxml(xml)
        self.assertEqual(len(restored.systems), 2)
        self.assertEqual(restored.systems[0].measure_ids, ("m1", "m2"))
        self.assertEqual(restored.systems[1].measure_ids, ("m3",))
        self.assertEqual(restored.systems[1].source_page, 2)
        self.assertEqual(restored.systems[1].source_order, 0)
        self.assertEqual(
            [event.duration.quarter_units for measure in restored.measures for event in measure.events],
            [1, 2, 1 / 2],
        )
        self.assertEqual(
            [event.pitch for measure in restored.measures for event in measure.events],
            [Pitch("C", 4), Pitch("D", 4), Pitch("E", 4)],
        )

    def test_unmapped_scores_do_not_get_invented_source_systems(self):
        score = make_score()
        without_layout = ScoreDocument(
            title=score.title, part_id=score.part_id, part_name=score.part_name,
            measures=score.measures,
        )
        restored = import_musicxml(export_musicxml(without_layout))
        self.assertEqual(restored.systems, ())


if __name__ == "__main__":
    unittest.main()
