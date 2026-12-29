import unittest
from fractions import Fraction

from scoreflow.domain.models import (
    Duration,
    LyricSyllable,
    Measure,
    NoteEvent,
    Pitch,
    ScoreDocument,
    StaffSystem,
    VerseTextLine,
)


class NativeDomainModelTests(unittest.TestCase):
    def test_pitch_and_duration_preserve_exact_values(self):
        pitch = Pitch("F", 4, Fraction(-1, 2))
        duration = Duration(Fraction(1, 3))
        self.assertEqual(pitch.alter, Fraction(-1, 2))
        self.assertEqual(duration.quarter_units, Fraction(1, 3))

    def test_note_requires_pitch_unless_rest(self):
        with self.assertRaises(ValueError):
            NoteEvent("n1", Duration(Fraction(1, 1)))
        rest = NoteEvent("r1", Duration(Fraction(1, 1)), is_rest=True)
        self.assertTrue(rest.is_rest)

    def test_lyric_verse_and_melisma_are_representable(self):
        lyric = LyricSyllable(
            "thương", verse_number=2, syllabic="single", extender="start"
        )
        self.assertEqual(lyric.verse_number, 2)
        self.assertEqual(lyric.extender, "start")

    def test_score_rejects_duplicate_measure_ids(self):
        measure = Measure("m1", "1", ())
        with self.assertRaises(ValueError):
            ScoreDocument("Test", measures=(measure, measure))

    def test_source_system_and_text_line_keep_explicit_order(self):
        system = StaffSystem("s1", ("m1",), source_page=1, source_order=0)
        line = VerseTextLine(verse_number=1, system_id="s1", text="Lời ca", source_order=0)
        self.assertEqual(system.measure_ids, ("m1",))
        self.assertEqual(line.system_id, system.system_id)


if __name__ == "__main__":
    unittest.main()
