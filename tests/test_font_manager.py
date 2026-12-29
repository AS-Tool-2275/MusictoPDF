import unittest

from scoreflow.engraving.font_manager import (
    load_default_font_bytes,
    load_default_metadata,
    validate_font_assets,
)


class BundledBravuraTests(unittest.TestCase):
    def test_bundled_font_is_decodable_and_readable(self):
        font_bytes = load_default_font_bytes()
        self.assertTrue(font_bytes.startswith(b"OTTO"))
        self.assertGreater(len(font_bytes), 100_000)

    def test_metadata_matches_bravura_and_contains_flag_anchors(self):
        metadata = load_default_metadata()
        self.assertEqual(metadata["fontName"], "Bravura")
        self.assertEqual(metadata["fontVersion"], 1.482)
        for glyph in ("flag8thUp", "flag8thDown", "flag16thUp", "flag16thDown",
                      "flag32ndUp", "flag32ndDown", "flag64thUp", "flag64thDown"):
            self.assertTrue(metadata["glyphsWithAnchors"][glyph])

    def test_assets_validate_together(self):
        self.assertEqual(validate_font_assets()["fontName"], "Bravura")


if __name__ == "__main__":
    unittest.main()
