"""Regression tests for native ScoreFlow SVG primitives."""
import unittest
from xml.etree import ElementTree as ET

from scoreflow_svg_renderer import SVGRenderer, SVG_NS

NS = {"svg": SVG_NS}


class SVGRendererTests(unittest.TestCase):
    def test_staff_returns_five_ordered_lines(self):
        renderer = SVGRenderer(120, 80)
        ys = renderer.staff(10, 20, 100, 2)
        self.assertEqual(ys, (20, 22, 24, 26, 28))
        root = ET.fromstring(renderer.to_string())
        lines = root.findall("svg:line", NS)
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(line.get("data-role") == "staff-line" for line in lines))

    def test_draws_ledger_line_barline_and_notehead(self):
        renderer = SVGRenderer(100, 60)
        renderer.ledger_line(20, 28, 35)
        renderer.barline(40, 10, 30)
        renderer.notehead("quarter", 50, 24, 4)
        root = ET.fromstring(renderer.to_string())
        roles = [node.get("data-role") for node in root]
        self.assertEqual(roles, ["ledger-line", "barline", "smufl-glyph"])
        glyph = root.findall("svg:text", NS)[0]
        self.assertEqual(glyph.get("data-glyph"), "noteheadBlack")
        self.assertTrue(glyph.text)

    def test_svg_dimensions_are_explicit_and_valid(self):
        root = ET.fromstring(SVGRenderer(100, 50).to_string())
        self.assertEqual(root.get("width"), "100mm")
        self.assertEqual(root.get("height"), "50mm")
        self.assertEqual(root.get("viewBox"), "0 0 100 50")

    def test_rejects_non_finite_or_invalid_geometry(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "finite"):
                    SVGRenderer(value, 50)
        renderer = SVGRenderer(100, 50)
        with self.assertRaisesRegex(ValueError, "greater"):
            renderer.ledger_line(20, 20, 30)
        with self.assertRaisesRegex(ValueError, "positive"):
            renderer.staff(0, 0, 10, 0)

    def test_rejects_unsupported_note_type_instead_of_approximating(self):
        renderer = SVGRenderer(100, 50)
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            renderer.notehead("unknown-duration", 10, 10, 4)

    def test_escapes_untrusted_attribute_text(self):
        renderer = SVGRenderer(100, 50)
        renderer.barline(10, 5, 20, stroke='red" onload="alert(1)')
        serialized = renderer.to_string()
        self.assertNotIn('onload="alert(1)"', serialized)
        ET.fromstring(serialized)


if __name__ == "__main__":
    unittest.main()
