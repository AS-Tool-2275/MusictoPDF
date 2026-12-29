import unittest
from io import BytesIO

from PIL import Image

from scoreflow.engraving.flags import FlagDirection, FlagRenderer, FlagSpec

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

    def test_flag_specs_use_canonical_smufl_names(self):
        expected = ("8th", "16th", "32nd", "64th")
        for count, suffix in enumerate(expected, start=1):
            self.assertEqual(FlagSpec(count, FlagDirection.UP).glyph_name, f"flag{suffix}Up")
            self.assertEqual(FlagSpec(count, FlagDirection.DOWN).glyph_name, f"flag{suffix}Down")

    def test_flag_renderer_renders_all_eight_examples(self):
        renderer = FlagRenderer()
        image = renderer.render_sheet(staff_space=21, dpi_scale=1.0)
        self.assertEqual(image.size, (900, 520))
        png = renderer.render_png(staff_space=21, dpi_scale=1.0)
        self.assertTrue(png.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))))
        decoded = Image.open(BytesIO(png)).convert("RGB")
        self.assertEqual(decoded.size, (900, 520))
        self.assertGreater(len(decoded.getcolors(maxcolors=1_000_000) or []), 2)


if __name__ == "__main__":
    unittest.main()
