"""Tests for font-backed SMuFL glyph metrics."""
import tempfile
import unittest
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen

from scoreflow_font_metrics import SMuFLFontMetrics
from scoreflow_glyphs import get_glyph


def _build_test_font(path: Path) -> None:
    builder = FontBuilder(1000, isTTF=True)
    glyph_order = [".notdef", "noteheadBlack"]
    builder.setupGlyphOrder(glyph_order)
    builder.setupCharacterMap({0xE0A4: "noteheadBlack"})
    glyphs = {}
    pen = TTGlyphPen(None)
    pen.moveTo((100, 100))
    pen.lineTo((700, 100))
    pen.lineTo((700, 500))
    pen.lineTo((100, 500))
    pen.closePath()
    glyphs["noteheadBlack"] = pen.glyph()
    glyphs[".notdef"] = TTGlyphPen(None).glyph()
    builder.setupGlyf(glyphs)
    builder.setupHorizontalMetrics({".notdef": (500, 0), "noteheadBlack": (800, 100)})
    builder.setupHorizontalHeader(ascent=800, descent=-200)
    builder.setupNameTable({"familyName": "ScoreFlow Test", "styleName": "Regular"})
    builder.setupOS2(sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    builder.setupPost()
    builder.setupMaxp()
    builder.save(path)


class SMuFLFontMetricsTests(unittest.TestCase):
    def test_reads_real_advance_and_outline_bounds(self):
        with tempfile.TemporaryDirectory() as directory:
            font_path = Path(directory) / "fixture.ttf"
            _build_test_font(font_path)
            with SMuFLFontMetrics(font_path) as metrics:
                result = metrics.measure(get_glyph("noteheadBlack"))
                self.assertEqual(result.glyph_name, "noteheadBlack")
                self.assertEqual(result.units_per_em, 1000)
                self.assertEqual(result.advance_width, 800)
                self.assertEqual(result.bounds, (100.0, 100.0, 700.0, 500.0))
                scaled = result.scaled(10)
                self.assertAlmostEqual(scaled.advance_width, 8.0)
                self.assertEqual(scaled.bounds, (1.0, 1.0, 7.0, 5.0))

    def test_missing_glyph_fails_without_substitution(self):
        with tempfile.TemporaryDirectory() as directory:
            font_path = Path(directory) / "fixture.ttf"
            _build_test_font(font_path)
            with SMuFLFontMetrics(font_path) as metrics:
                with self.assertRaisesRegex(KeyError, "no cmap entry"):
                    metrics.measure(get_glyph("gClef"))

    def test_missing_font_path_is_explicit(self):
        with self.assertRaises(FileNotFoundError):
            SMuFLFontMetrics("/path/that/does/not/exist/Bravura.ttf")

    def test_rejects_non_positive_scale(self):
        with tempfile.TemporaryDirectory() as directory:
            font_path = Path(directory) / "fixture.ttf"
            _build_test_font(font_path)
            with SMuFLFontMetrics(font_path) as metrics:
                result = metrics.measure(get_glyph("noteheadBlack"))
                with self.assertRaisesRegex(ValueError, "positive"):
                    result.scaled(0)


if __name__ == "__main__":
    unittest.main()
