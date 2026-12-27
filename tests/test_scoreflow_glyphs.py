"""Tests for the SMuFL glyph registry."""
import unittest

from scoreflow_glyphs import (
    GLYPHS, flag_for_type, get_glyph, glyph_character,
    notehead_for_type, rest_for_type,
)


class SmuflGlyphRegistryTests(unittest.TestCase):
    def test_core_noteheads_use_canonical_smufl_codepoints(self):
        expected = {
            "noteheadDoubleWhole": 0xE0A0,
            "noteheadWhole": 0xE0A2,
            "noteheadHalf": 0xE0A3,
            "noteheadBlack": 0xE0A4,
        }
        for name, codepoint in expected.items():
            with self.subTest(name=name):
                self.assertEqual(get_glyph(name).codepoint, codepoint)

    def test_note_type_resolution(self):
        self.assertEqual(notehead_for_type("whole").name, "noteheadWhole")
        self.assertEqual(notehead_for_type("half").name, "noteheadHalf")
        self.assertEqual(notehead_for_type("quarter").name, "noteheadBlack")
        self.assertEqual(notehead_for_type("32nd").name, "noteheadBlack")
        with self.assertRaises(ValueError):
            notehead_for_type("unknown")

    def test_rest_resolution(self):
        self.assertEqual(rest_for_type("quarter").name, "restQuarter")
        self.assertEqual(rest_for_type("16th").name, "rest16th")
        with self.assertRaises(ValueError):
            rest_for_type("32nd")

    def test_flag_direction_and_level(self):
        self.assertEqual(flag_for_type("eighth", "up").name, "flag8thUp")
        self.assertEqual(flag_for_type("16th", "down").name, "flag16thDown")
        self.assertEqual(flag_for_type("32nd", "up").name, "flag32ndUp")
        with self.assertRaises(ValueError):
            flag_for_type("quarter", "up")
        with self.assertRaises(ValueError):
            flag_for_type("eighth", "sideways")

    def test_character_and_unicode_representation(self):
        glyph = get_glyph("accidentalSharp")
        self.assertEqual(glyph.unicode_string, "U+E262")
        self.assertEqual(glyph_character("accidentalSharp"), chr(0xE262))

    def test_unknown_glyph_is_not_guessed(self):
        with self.assertRaises(KeyError):
            get_glyph("inventedNotehead")

    def test_registry_is_not_empty(self):
        self.assertGreaterEqual(len(GLYPHS), 20)


if __name__ == "__main__":
    unittest.main()
