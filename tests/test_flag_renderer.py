import unittest

from scoreflow.engraving.flags import FLAG_GLYPHS, FlagDirection, FlagSpec


class FlagRendererMappingTests(unittest.TestCase):
    def test_smufl_flag_codepoints_are_mapped_for_both_directions(self):
        self.assertEqual(ord(FLAG_GLYPHS[(1, FlagDirection.UP)]), 0xE240)
        self.assertEqual(ord(FLAG_GLYPHS[(1, FlagDirection.DOWN)]), 0xE241)
        self.assertEqual(ord(FLAG_GLYPHS[(4, FlagDirection.UP)]), 0xE246)
        self.assertEqual(ord(FLAG_GLYPHS[(4, FlagDirection.DOWN)]), 0xE247)

    def test_flag_spec_returns_directional_glyph(self):
        self.assertEqual(ord(FlagSpec(2, FlagDirection.DOWN).glyph), 0xE243)

    def test_flag_spec_rejects_unsupported_count(self):
        with self.assertRaises(ValueError):
            FlagSpec(5)


if __name__ == "__main__":
    unittest.main()
