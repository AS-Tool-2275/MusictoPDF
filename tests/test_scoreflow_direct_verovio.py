import importlib.util
import tempfile
import unittest
from pathlib import Path

from scoreflow_direct_verovio import build_verovio_options, render_musicxml_to_pdf, _discover_text_font_file, _apply_canonical_lyric_font


XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>2</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><lyric number="1"><syllabic>single</syllabic><text>Con</text><extend type="start"/></lyric></note>
    </measure>
    <measure number="2">
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><lyric number="1"><syllabic>single</syllabic><text>đi</text><extend type="stop"/></lyric></note>
    </measure>
    <measure number="3">
      <print new-system="yes" new-page="yes"/>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><lyric number="1"><syllabic>single</syllabic><text>về</text></lyric></note>
    </measure>
    <measure number="4">
      <note><rest/><duration>4</duration><voice>1</voice><type>quarter</type></note>
    </measure>
  </part>
</score-partwise>
"""


class DirectVerovioTests(unittest.TestCase):
    def test_renderer_options_keep_encoded_breaks(self):
        options = build_verovio_options(
            page_width_mm=406.4,
            page_height_mm=228.6,
            margin_mm=6.35,
            systems_per_page=4,
        )
        self.assertEqual(options["breaks"], "encoded")
        self.assertEqual(options["pageWidth"], 4064)
        self.assertEqual(options["pageHeight"], 2286)
        self.assertEqual(options["systemMaxPerPage"], 4)
        self.assertFalse(options["adjustPageWidth"])
        self.assertFalse(options["adjustPageHeight"])
        self.assertTrue(options["justifyVertically"])
        self.assertEqual(options["minLastJustification"], 0.48)
        self.assertTrue(options["spacingDurDetection"])
        self.assertEqual(options["measureMinWidth"], 18)
        projection = build_verovio_options(
            page_width_mm=406.4,
            page_height_mm=228.6,
            margin_mm=6.35,
            systems_per_page=3,
        )
        self.assertEqual(projection["minLastJustification"], 0.62)


    def test_renderer_options_use_canonical_registered_font_family(self):
        options = build_verovio_options(
            page_width_mm=406.4,
            page_height_mm=228.6,
            margin_mm=6.35,
            systems_per_page=4,
            text_font_family="Liberation Sans",
        )
        self.assertEqual(options["fontText"], "Liberation Sans")
        self.assertNotIn("fontAddTextAs", options)

    def test_normalizer_rewrites_musicxml_font_hints_to_canonical_family(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "normalized.musicxml"
            source.write_text(XML, encoding="utf-8")
            _apply_canonical_lyric_font(source, output, "Liberation Sans")
            from lxml import etree
            tree = etree.parse(str(output))
            lyric = tree.xpath("//*[local-name()='lyric'][1]")[0]
            default = tree.xpath("//*[local-name()='lyric-font'][1]")[0]
            self.assertEqual(lyric.get("font-family"), "Liberation Sans")
            self.assertEqual(default.get("font-family"), "Liberation Sans")
            self.assertEqual(len(tree.xpath("//*[local-name()='pitch']")), 3)
            self.assertEqual(len(tree.xpath("//*[local-name()='rest']")), 1)

    def test_explicit_font_file_is_required_to_exist(self):
        with tempfile.TemporaryDirectory() as td:
            font_file = Path(td) / "font.ttf"
            font_file.write_bytes(b"test-font")
            resolved = _discover_text_font_file("Noto Sans Condensed", str(font_file))
            self.assertEqual(resolved, font_file.resolve())
            with self.assertRaises(FileNotFoundError):
                _discover_text_font_file("Noto Sans Condensed", str(font_file.with_name("missing.ttf")))

    @unittest.skipUnless(
        importlib.util.find_spec("verovio")
        and importlib.util.find_spec("cairosvg")
        and importlib.util.find_spec("pypdf"),
        "Verovio/CairoSVG/pypdf not installed in this environment",
    )
    def test_direct_renderer_obeys_encoded_page_break_and_keeps_musicxml(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "input.musicxml"
            output = Path(td) / "output.pdf"
            report_path = Path(td) / "render.json"
            source.write_text(XML, encoding="utf-8")
            normalized = Path(td) / "normalized.musicxml"
            report = render_musicxml_to_pdf(
                source,
                output,
                normalized_musicxml_out=normalized,
                page_width_mm=406.4,
                page_height_mm=228.6,
                margin_mm=6.35,
                systems_per_page=1,
                report_path=report_path,
            )
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 1000)
            self.assertEqual(report["layout_mode"], "encoded")
            self.assertFalse(report["breaks_auto_recalculation"])
            self.assertEqual(report["page_count"], 2)
            self.assertTrue(report["musicxml_counts_preserved"])
            self.assertIn(
                report["font_registration_method"],
                {"registerTextFontFile", "registerTextFont", "fontAddTextAs_option_array"},
            )
            self.assertTrue(report["registered_font_family"])
            self.assertTrue(normalized.is_file())
            from lxml import etree
            normalized_tree = etree.parse(str(normalized))
            self.assertEqual(
                normalized_tree.xpath("string((//*[local-name()='lyric'])[1]/@font-family)"),
                report["registered_font_family"],
            )
            self.assertTrue(report_path.is_file())


if __name__ == "__main__":
    unittest.main()
