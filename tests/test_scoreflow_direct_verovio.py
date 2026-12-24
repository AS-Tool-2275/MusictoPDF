import importlib.util
from copy import deepcopy
import tempfile
import unicodedata
import unittest
from pathlib import Path

from scoreflow_direct_verovio import (
    build_verovio_options,
    render_musicxml_to_pdf,
    _discover_text_font_file,
    _apply_musicxml_lyric_font_family,
    _suppress_mei_lyric_extenders,
    _svg_css_font_size_for_physical_points,
    _calibrate_svg_lyric_size_to_pdf,
    _font_missing_characters,
    _suppress_mei_semantic_harmonies,
    _musicxml_title_and_composer,
    _apply_mei_lyric_row_offsets,
    _apply_mei_system_spacing,
    _pdf_content_verification,
    _extract_svg_lyric_occurrences,
    VEROVIO_TEXT_FONT_ALIAS,
)


XML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>ScoreFlow Test Title</work-title></work>
  <identification><creator type="composer">Test Composer</creator></identification>
  <defaults><lyric-font font-family="Noto Sans Condensed" font-size="54" font-weight="bold"/></defaults>
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1">
    <measure number="1">
      <attributes><divisions>4</divisions><time><beats>2</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>
      <direction placement="above"><direction-type><words font-family="Noto Sans" font-size="18">Dm</words></direction-type><staff>1</staff></direction>
      <harmony placement="above"><root><root-step>D</root-step></root><kind text="Dm">minor</kind></harmony>
      <note><pitch><step>C</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><lyric number="1"><syllabic>single</syllabic><text>Con</text><extend type="start"/></lyric></note>
    </measure>
    <measure number="2">
      <note><pitch><step>D</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><lyric number="1"><extend type="stop"/></lyric></note>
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
        self.assertNotIn("inputFrom", options)
        self.assertEqual(options["breaks"], "encoded")
        self.assertEqual(options["pageWidth"], 4064)
        self.assertEqual(options["pageHeight"], 2286)
        self.assertEqual(options["systemMaxPerPage"], 4)
        self.assertFalse(options["adjustPageWidth"])
        self.assertFalse(options["adjustPageHeight"])
        self.assertFalse(options["justifyVertically"])
        self.assertEqual(options["header"], "auto")
        self.assertGreater(options["lyricHeightFactor"], 1.5)
        self.assertEqual(options["minLastJustification"], 0.48)
        self.assertTrue(options["spacingDurDetection"])
        self.assertTrue(options["lyricVerseCollapse"])
        self.assertGreater(options["lyricTopMinMargin"], 2.0)
        self.assertLessEqual(options["lyricTopMinMargin"], 8.0)
        self.assertEqual(options["measureMinWidth"], 18)
        projection = build_verovio_options(
            page_width_mm=406.4,
            page_height_mm=228.6,
            margin_mm=6.35,
            systems_per_page=3,
        )
        self.assertEqual(projection["minLastJustification"], 0.62)


    def test_renderer_options_use_the_registered_unicode_text_font(self):
        options = build_verovio_options(
            page_width_mm=406.4,
            page_height_mm=228.6,
            margin_mm=6.35,
            systems_per_page=4,
        )
        self.assertEqual(options["breaks"], "encoded")
        self.assertEqual(options["fontText"], "Noto Sans Condensed")
        self.assertNotIn("fontAddTextAs", options)
        custom = build_verovio_options(
            page_width_mm=406.4,
            page_height_mm=228.6,
            margin_mm=6.35,
            systems_per_page=4,
            text_font_family="Noto Sans",
        )
        self.assertEqual(custom["fontText"], "Noto Sans")

    def test_svg_font_size_is_calibrated_to_viewbox_and_pdf_canvas(self):
        output_width_px = 406.4 * 96.0 / 25.4
        user_units = _svg_css_font_size_for_physical_points(
            "0 0 40640 22860",
            font_size_pt=32.95,
            output_width_px=output_width_px,
        )
        self.assertAlmostEqual(user_units, 1162.4028, delta=0.001)
        effective_css_px = user_units * output_width_px / 40640
        effective_pdf_pt = effective_css_px * 72.0 / 96.0
        self.assertAlmostEqual(effective_pdf_pt, 32.95, delta=0.001)

    def test_pdf_feedback_calibrates_through_nested_svg_transform(self):
        svg = """<svg xmlns="http://www.w3.org/2000/svg" width="100px" height="100px"
          viewBox="0 0 100 100">
          <g transform="scale(0.01)">
            <g class="syl"><text x="10" y="20" font-family="DejaVu Sans">Con</text></g>
            <g class="syl"><text x="10" y="40" font-family="DejaVu Sans">về</text></g>
          </g>
        </svg>"""
        calibrated_svg, pdf_bytes, styled, measured_pt, attempts = (
            _calibrate_svg_lyric_size_to_pdf(
                svg,
                target_pdf_pt=32.95,
                initial_svg_css_px=32.95 * 96.0 / 72.0,
                output_width_px=100,
                output_height_px=100,
            )
        )
        self.assertGreater(len(pdf_bytes), 100)
        self.assertEqual(styled, 2)
        self.assertGreaterEqual(len(attempts), 2)
        self.assertAlmostEqual(measured_pt, 32.95, delta=0.33)
        self.assertIn('font-size="4393', calibrated_svg)

    def test_svg_font_size_rejects_missing_or_invalid_viewbox(self):
        with self.assertRaises(ValueError):
            _svg_css_font_size_for_physical_points(
                "", font_size_pt=32.95, output_width_px=1536
            )
        with self.assertRaises(ValueError):
            _svg_css_font_size_for_physical_points(
                "0 0 0 22860", font_size_pt=32.95, output_width_px=1536
            )

    def test_font_resolver_requires_complete_vietnamese_glyph_coverage(self):
        required = "Hồng ân Chúa nâng hồn con bước đi đêm ngày ước mơ ắ ể ố ồ ư ứ ờ"
        font_path = _discover_text_font_file(
            "Noto Sans Condensed",
            required_text=required,
        )
        self.assertTrue(font_path.is_file())
        self.assertEqual(_font_missing_characters(font_path, required), [])

    def test_mei_harmony_suppression_keeps_the_visible_direction(self):
        from lxml import etree

        root = etree.fromstring(
            b"""<mei xmlns="http://www.music-encoding.org/ns/mei">
              <music><body><mdiv><score><section><measure>
                <harm><chord root="D">m</chord></harm>
                <dir place="above">Dm</dir>
                <staff><layer><note pname="c" oct="4"/></layer></staff>
              </measure></section></score></mdiv></body></music>
            </mei>"""
        )
        # The visible Dm direction is retained and its duplicate <harm>
        # is suppressed. An unlabelled semantic harmony remains available.
        second_measure = etree.SubElement(
            root.xpath("//*[local-name()='section']")[0], "{http://www.music-encoding.org/ns/mei}measure"
        )
        etree.SubElement(second_measure, "{http://www.music-encoding.org/ns/mei}harm")
        report = _suppress_mei_semantic_harmonies(root)
        self.assertEqual(report["removed_duplicate_harmonies"], 1)
        self.assertEqual(report["preserved_unlabelled_harmonies"], 1)
        self.assertEqual(len(root.xpath("//*[local-name()='harm']")), 1)
        self.assertEqual(root.xpath("string(//*[local-name()='dir'])"), "Dm")

    def test_musicxml_generic_omr_title_is_not_treated_as_real_title(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "placeholder.musicxml"
            source.write_text(
                """<?xml version="1.0"?>
<score-partwise version="4.0">
  <work><work-title>Interpreted score</work-title></work>
  <identification><creator type="composer">Test Composer</creator></identification>
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1"><measure number="1"><note><rest/><duration>1</duration><type>quarter</type></note></measure></part>
</score-partwise>""",
                encoding="utf-8",
            )
            title, composer = _musicxml_title_and_composer(source)
            self.assertIsNone(title)
            self.assertEqual(composer, "Test Composer")

    def test_svg_lyric_extraction_preserves_repeated_syllable_occurrences(self):
        svg = """<svg xmlns="http://www.w3.org/2000/svg">
          <g class="syl"><text>Hồng</text></g>
          <g class="syl"><text>ân</text></g>
          <g class="syl"><text>Hồng</text></g>
        </svg>"""
        self.assertEqual(
            _extract_svg_lyric_occurrences(svg),
            ["Hồng", "ân", "Hồng"],
        )

    def test_pdf_content_verification_accepts_complete_svg_when_pdf_text_map_is_partial(self):
        with tempfile.TemporaryDirectory() as td:
            import pymupdf as fitz
            pdf_path = Path(td) / "partial_text_map.pdf"
            document = fitz.open()
            page = document.new_page(width=406.4, height=228.6)
            # The rendered PDF can have incomplete ToUnicode extraction for
            # some embedded fonts; the SVG still proves all lyrics were drawn.
            page.insert_text((40, 60), "Hồng ân Chúa")
            document.save(pdf_path)
            document.close()

            report = _pdf_content_verification(
                pdf_path,
                ["Hồng", "ân", "Chúa", "nồng", "thắm"],
                "Hồng ân Chúa",
                ["Hồng", "ân", "Chúa", "nồng", "thắm"],
                ["Hồng ân Chúa", "Hồng", "ân", "Chúa", "nồng", "thắm"],
            )
            self.assertEqual(report["status"], "PASS")
            self.assertTrue(report["svg_lyrics_complete"])
            self.assertEqual(report["pdf_text_extraction_status"], "PARTIAL")
            self.assertTrue(report["title_verified_from_svg"])

    def test_pdf_content_verification_blocks_lyrics_missing_from_svg(self):
        with tempfile.TemporaryDirectory() as td:
            import pymupdf as fitz
            pdf_path = Path(td) / "missing_svg_lyrics.pdf"
            document = fitz.open()
            page = document.new_page(width=406.4, height=228.6)
            page.insert_text((40, 60), "Hồng ân Chúa")
            document.save(pdf_path)
            document.close()

            with self.assertRaisesRegex(RuntimeError, "Verovio SVG is missing lyric content"):
                _pdf_content_verification(
                    pdf_path,
                    ["Hồng", "ân", "Chúa", "nồng", "thắm"],
                    "Hồng ân Chúa",
                    ["Hồng", "ân", "Chúa"],
                    ["Hồng ân Chúa"],
                )

    def test_render_only_mei_suppresses_extender_underline(self):
        from lxml import etree
        root = etree.fromstring(
            "<mei><syl con='u'><text>Hồng</text></syl><syl con='b'><text>ân</text></syl></mei>".encode("utf-8")
        )
        count = _suppress_mei_lyric_extenders(root)
        self.assertEqual(count, 1)
        self.assertEqual(root.xpath("string(//*[local-name()='syl'][1]/@con)"), "")
        self.assertEqual(root.xpath("string(//*[local-name()='syl'][1]//*[local-name()='text'])"), "Hồng")
        self.assertEqual(root.xpath("string(//*[local-name()='syl'][2]/@con)"), "b")

    def test_musicxml_title_and_composer_are_read_from_standard_metadata(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "title.musicxml"
            source.write_text(XML, encoding="utf-8")
            self.assertEqual(
                _musicxml_title_and_composer(source),
                ("ScoreFlow Test Title", "Test Composer"),
            )

    def test_musicxml_lyric_family_is_normalized_to_registered_alias(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "in.musicxml"
            output = Path(td) / "normalized.musicxml"
            source.write_text(XML, encoding="utf-8")
            _apply_musicxml_lyric_font_family(
                source, output, VEROVIO_TEXT_FONT_ALIAS
            )
            from lxml import etree
            tree = etree.parse(str(output))
            self.assertEqual(
                tree.xpath("string((//*[local-name()='lyric-font'])[1]/@font-family)"),
                VEROVIO_TEXT_FONT_ALIAS,
            )
            lyrics = tree.xpath("//*[local-name()='lyric']")
            self.assertTrue(all(
                "font-family" not in lyric.attrib
                and "font-weight" not in lyric.attrib
                for lyric in lyrics
            ))
            self.assertTrue(all(
                text.get("font-family") == VEROVIO_TEXT_FONT_ALIAS
                and text.get("font-size") == "54"
                and text.get("font-weight") == "bold"
                for text in tree.xpath("//*[local-name()='lyric']/*[local-name()='text']")
            ))
            self.assertEqual(VEROVIO_TEXT_FONT_ALIAS, "Noto Sans")
            self.assertTrue(all(
                node.get("font-family") == "Noto Sans"
                for node in tree.xpath("//*[local-name()='words' or local-name()='credit-words']")
            ))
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


    def test_mei_system_spacing_retains_multiple_overrides_in_one_section(self):
        import tempfile
        from pathlib import Path
        from lxml import etree
        from scoreflow_direct_verovio import _apply_mei_system_spacing

        musicxml = """<?xml version="1.0"?>
        <score-partwise version="4.0">
          <defaults><scaling><millimeters>7</millimeters><tenths>40</tenths></scaling></defaults>
          <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
          <part id="P1">
            <measure number="1"><print new-system="yes"><system-layout><system-distance>200</system-distance></system-layout></print><note><rest/><duration>1</duration></note></measure>
            <measure number="2"><print new-system="yes"><system-layout><system-distance>250</system-distance></system-layout></print><note><rest/><duration>1</duration></note></measure>
            <measure number="3"><print new-system="yes"><system-layout><system-distance>300</system-distance></system-layout></print><note><rest/><duration>1</duration></note></measure>
          </part>
        </score-partwise>"""
        mei = etree.fromstring(b"""<mei xmlns="http://www.music-encoding.org/ns/mei">
          <music><body><mdiv><score><section>
            <measure n="1"/><measure n="2"/><measure n="3"/>
          </section></score></mdiv></body></music>
        </mei>""")
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "spacing.musicxml"
            source.write_text(musicxml, encoding="utf-8")
            report = _apply_mei_system_spacing(mei, source)

        self.assertEqual(report["system_spacing_overrides_inserted"], 3, report)
        section = next(node for node in mei.iter() if etree.QName(node).localname == "section")
        defs = [
            node for node in section
            if etree.QName(node).localname == "scoreDef"
            and node.get("type") == "scoreflow-layout"
        ]
        self.assertEqual(len(defs), 3)
        self.assertEqual(
            [node.get("spacing.system") for node in defs],
            ["40.000", "50.000", "60.000"],
        )
        self.assertEqual(
            [etree.QName(node).localname for node in section],
            ["scoreDef", "measure", "scoreDef", "measure", "scoreDef", "measure"],
        )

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

            normalized_musicxml = Path(td) / "normalized.musicxml"
            source.write_text(XML, encoding="utf-8")
            report = render_musicxml_to_pdf(
                source,
                output,
                page_width_mm=160.0,
                page_height_mm=228.6,
                margin_mm=6.35,
                systems_per_page=1,
                text_font_family="Noto Sans Condensed",
                report_path=report_path,
                normalized_musicxml_output=normalized_musicxml,
                lyric_font_size_pt=32.95,
            )
            self.assertTrue(output.is_file())
            self.assertGreater(output.stat().st_size, 1000)
            self.assertEqual(report["layout_mode"], "encoded")
            self.assertFalse(report["breaks_auto_recalculation"])
            self.assertEqual(report["page_count"], 2)
            self.assertTrue(report["musicxml_counts_preserved"])
            self.assertTrue(report["all_pages_match_target_size"])
            for page in report["pages"]:
                self.assertAlmostEqual(page["pdf_page_width_mm"], 406.4, delta=0.5)
                self.assertAlmostEqual(page["pdf_page_height_mm"], 228.6, delta=0.5)
            self.assertIn(
                report["font_registration_method"],
                {"registerTextFontFile", "registerTextFont"},
            )
            self.assertEqual(report["text_font_family_alias"], "Noto Sans Condensed")
            self.assertEqual(report["lyric_font_applied_via"], "MEI scoreDef@lyric.fam")
            self.assertAlmostEqual(report["lyric_font_size_target_pdf_pt"], 32.95, delta=0.01)
            self.assertAlmostEqual(report["lyric_font_size_svg_px"], 43.93, delta=0.02)
            self.assertGreaterEqual(report["lyric_syllables_styled"], 1)
            self.assertGreaterEqual(report["lyric_font_scoredef_count"], 1)
            self.assertTrue(report["registered_font_family"])
            self.assertEqual(report["registered_font_family"], "Noto Sans")
            self.assertEqual(report["font_canonical_family"], "Noto Sans")
            self.assertTrue(report["font_registered_after_final_mei_import"])
            self.assertEqual(report["font_registration_after_import_method"], "registerTextFontFile")
            self.assertEqual(report["verovio_options"]["fontText"], report["registered_font_family"])
            self.assertEqual(report["toolkit_log_font_errors"], [])
            self.assertTrue(report["svg_text_font_embedded"])
            # Verify the rendered PDF actually uses the registered font for
            # lyric text, rather than silently falling back to Liberation Serif.
            import pymupdf as fitz
            with fitz.open(output) as document:
                spans = [
                    span
                    for page in document
                    for block in page.get_text("dict").get("blocks", [])
                    for line in block.get("lines", [])
                    for span in line.get("spans", [])
                    if span.get("text", "").strip() in {"Con", "về"}
                ]
            self.assertTrue(spans, "Expected lyric text was not extractable from the vector PDF.")
            # The PDF font's PostScript name can omit the "Condensed"
            # subfamily even when the exact condensed TTF was embedded.
            # Assert the source face by its resolved file path, and separately
            # confirm the PDF text was embedded as a Noto font.
            self.assertTrue(
                str(report.get("text_font_file", "")).endswith("NotoSans-CondensedBold.ttf"),
                {
                    "pdf_fonts": [(span.get("text"), span.get("font")) for span in spans],
                    "svg_font_families": report.get("svg_text_font_families"),
                    "font_file": report.get("text_font_file"),
                    "registered_family": report.get("registered_font_family"),
                    "verovio_options": report.get("verovio_options"),
                },
            )
            self.assertTrue(
                all("NotoSans" in span.get("font", "").replace(" ", "") for span in spans),
                [(span.get("text"), span.get("font")) for span in spans],
            )
            lyric_sizes = [span["size"] for span in spans]
            self.assertTrue(
                all(32.0 <= size <= 34.5 for size in lyric_sizes),
                f"Expected ~33 pt 2027 lyrics, got {lyric_sizes}",
            )
            self.assertTrue(report["title_present"])
            self.assertTrue(report["all_lyric_tokens_present"])
            self.assertEqual(report["title"], "ScoreFlow Test Title")
            self.assertGreaterEqual(report["semantic_harmonies_suppressed_in_mei"], 1)
            with fitz.open(output) as document:
                all_words = [
                    str(word[4]).strip()
                    for page in document
                    for word in page.get_text("words")
                ]
            self.assertEqual(all_words.count("Dm"), 1, f"Chord should render once, got {all_words.count('Dm')} labels")
            self.assertIn("ScoreFlow", " ".join(all_words))
            self.assertTrue(report_path.is_file())
            self.assertTrue(normalized_musicxml.is_file())
            from lxml import etree
            normalized_tree = etree.parse(str(normalized_musicxml))
            normalized_family = report["registered_font_family"]
            self.assertEqual(
                normalized_tree.xpath("string((//*[local-name()='lyric-font'])[1]/@font-family)"),
                normalized_family,
            )
            self.assertTrue(all(
                node.get("font-family") == normalized_family
                for node in normalized_tree.xpath("//*[local-name()='lyric']/*[local-name()='text']")
            ))


    @unittest.skipUnless(
        importlib.util.find_spec("verovio")
        and importlib.util.find_spec("cairosvg")
        and importlib.util.find_spec("pypdf"),
        "Verovio/CairoSVG/pypdf not installed in this environment",
    )
    def test_renderer_keeps_three_lyric_rows_below_staff_without_vertical_overlap(self):
        import pymupdf as fitz
        from lxml import etree
        from pdf_visual_qa import _staff_system_count
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "three_rows.musicxml"
            output = Path(td) / "three_rows.pdf"
            score = XML.replace(
                '<print new-system="yes" new-page="yes"/>',
                "",
                1,
            ).replace(
                '<lyric number="1"><syllabic>single</syllabic><text>Con</text><extend type="start"/></lyric>',
                '<lyric number="1"><syllabic>single</syllabic><text>Con</text><extend type="start"/></lyric>'
                '<lyric number="2"><syllabic>single</syllabic><text>Gọi</text></lyric>'
                '<lyric number="3"><syllabic>single</syllabic><text>Đường</text></lyric>',
                1,
            )
            source.write_text(score, encoding="utf-8")
            from scoreflow_spacing_optimizer import optimize_musicxml_layout
            optimized = Path(td) / "three_rows.optimized.musicxml"
            layout_report = optimize_musicxml_layout(
                source,
                optimized,
                page_width_mm=406.4,
                page_height_mm=228.6,
                margin_mm=6.35,
                systems_per_page=4,
                target_system_count=1,
                lyric_font_size_pt=32.95,
            )
            self.assertEqual(layout_report["status"], "PASS")
            report = render_musicxml_to_pdf(
                optimized, output,
                page_width_mm=160.0, page_height_mm=228.6,
                margin_mm=6.35, systems_per_page=4,
                text_font_family="Noto Sans Condensed",
                lyric_font_size_pt=32.95,
            )
            self.assertEqual(report["page_count"], 1)
            with fitz.open(output) as document:
                page = document[0]
                # PyMuPDF may combine multiple tspan nodes from one lyric
                # baseline into a single text span. Word-level extraction is
                # the correct unit for checking Vietnamese lyric rows.
                staff_count, staff_systems = _staff_system_count(page, dpi=144)
                self.assertEqual(staff_count, 1, staff_systems)
                words = [
                    word
                    for word in page.get_text("words")
                    if unicodedata.normalize("NFC", str(word[4])).strip() in {"Con", "Gọi", "Đường"}
                ]
                by_text = {
                    unicodedata.normalize("NFC", str(word[4])).strip(): word
                    for word in words
                }
                self.assertEqual(
                    set(by_text),
                    {"Con", "Gọi", "Đường"},
                    {
                        "pdf_word_texts": [str(word[4]) for word in page.get_text("words")],
                        "rendered_svg_lyric_text_samples": report.get("rendered_svg_lyric_text_samples"),
                        "mei_layout_marker_report": report.get("mei_layout_marker_report"),
                        "lyric_vertical_positioning": layout_report.get("lyric_vertical_positioning"),
                        "mei_lyric_row_report": report.get("mei_lyric_row_report"),
                        "mei_system_spacing_report": report.get("mei_system_spacing_report"),
                    },
                )
                staff_bottom_pt = staff_systems[0]["bottom_px"] / 2.0
                first_lyric_top_pt = float(by_text["Con"][1])
                self.assertGreaterEqual(
                    first_lyric_top_pt,
                    staff_bottom_pt + 2.0,
                    {
                        "first_lyric_top_pt": first_lyric_top_pt,
                        "staff_bottom_pt": staff_bottom_pt,
                        "mei_lyric_row_report": report.get("mei_lyric_row_report"),
                    },
                )
                baselines = [
                    (float(by_text[word][1]) + float(by_text[word][3])) / 2.0
                    for word in ("Con", "Gọi", "Đường")
                ]
                gaps = [baselines[1] - baselines[0], baselines[2] - baselines[1]]
                self.assertTrue(
                    all(gap >= 44.0 for gap in gaps),
                    f"Lyric rows are still too close: {gaps}",
                )
                optimized_tree = etree.parse(str(optimized))
                first_lyric_y = float(optimized_tree.xpath(
                    "string((//*[local-name()='measure' and @number='1']"
                    "//*[local-name()='lyric' and @number='1'])[1]/@default-y)"
                ))
                expected_first_lyric_y = float(
                    layout_report["lyric_vertical_positioning"][0]["lyric_baselines_tenths"]["1"]
                )
                self.assertAlmostEqual(first_lyric_y, expected_first_lyric_y, delta=0.02)
                self.assertLess(
                    first_lyric_y, -195.0,
                    f"First lyric row did not receive the calibrated downward staff-clearance correction: {first_lyric_y}",
                )

    @unittest.skipUnless(
        importlib.util.find_spec("verovio")
        and importlib.util.find_spec("cairosvg")
        and importlib.util.find_spec("pypdf"),
        "Verovio/CairoSVG/pypdf not installed in this environment",
    )
    def test_optimizer_system_distance_override_changes_rendered_pdf_spacing(self):
        import pymupdf as fitz
        from lxml import etree
        from pdf_visual_qa import _staff_system_count
        from scoreflow_spacing_optimizer import optimize_musicxml_layout

        observed_deltas = []
        spacing_reports = []
        svg_system_samples = []
        for distance_tenths in (220, 460):
            with tempfile.TemporaryDirectory() as td:
                source = Path(td) / "input.musicxml"
                optimized = Path(td) / "optimized.musicxml"
                output = Path(td) / "output.pdf"
                score = XML.replace(
                    '<print new-system="yes" new-page="yes"/>', "", 1
                )
                # The second system must be long enough for the PDF staff
                # detector to measure it. Replicate the four-measure fixture
                # into an eight-measure score so both systems carry content.
                fixture_root = etree.fromstring(score.encode("utf-8"))
                fixture_part = next(
                    node for node in fixture_root
                    if etree.QName(node).localname == "part"
                )
                fixture_measures = [
                    node for node in fixture_part
                    if etree.QName(node).localname == "measure"
                ]
                for offset, fixture_measure in enumerate(fixture_measures, start=5):
                    clone = deepcopy(fixture_measure)
                    clone.set("number", str(offset))
                    fixture_part.append(clone)
                score = etree.tostring(
                    fixture_root, encoding="unicode", xml_declaration=False
                )
                source.write_text(score, encoding="utf-8")
                layout = optimize_musicxml_layout(
                    source,
                    optimized,
                    page_width_mm=160.0,
                    page_height_mm=228.6,
                    margin_mm=6.35,
                    systems_per_page=4,
                    target_system_count=2,
                    lyric_font_size_pt=16.0,
                )
                self.assertEqual(layout["status"], "PASS")
                self.assertEqual(layout["page_break_before_systems_1based"], [])
                self.assertEqual(len(layout["system_starts_1based"]), 2)

                tree = etree.parse(str(optimized))
                defaults = tree.xpath("//*[local-name()='defaults']/*[local-name()='system-layout']/*[local-name()='system-distance']")
                self.assertEqual(len(defaults), 1)
                defaults[0].text = str(distance_tenths)
                second_start = layout["system_starts_1based"][1]
                second_measure = tree.xpath(
                    f"//*[local-name()='measure' and @number='{second_start}']"
                )[0]
                local_distance = second_measure.xpath(
                    "./*[local-name()='print']/*[local-name()='system-layout']/*[local-name()='system-distance']"
                )
                self.assertEqual(len(local_distance), 1)
                local_distance[0].text = str(distance_tenths)
                tree.write(str(optimized), encoding="UTF-8", xml_declaration=True)

                report = render_musicxml_to_pdf(
                    optimized, output,
                    page_width_mm=160.0, page_height_mm=228.6,
                    margin_mm=6.35, systems_per_page=4,
                    text_font_family="Noto Sans Condensed",
                    lyric_font_size_pt=16.0,
                )
                self.assertEqual(report["page_count"], 1)
                spacing_reports.append(report.get("mei_system_spacing_report"))
                svg_system_samples.append(report.get("pages", [{}])[0].get("svg_system_group_samples"))
                self.assertGreater(
                    report.get("mei_system_spacing_report", {}).get("system_spacing_overrides_inserted", 0),
                    0,
                    report.get("mei_system_spacing_report"),
                )
                with fitz.open(output) as document:
                    count, systems = _staff_system_count(document[0], dpi=144)
                self.assertEqual(
                    count,
                    2,
                    {
                        "detected_systems": systems,
                        "mei_layout_marker_report": report.get("mei_layout_marker_report"),
                        "mei_system_spacing_report": report.get("mei_system_spacing_report"),
                        "page_report": report.get("pages", [{}])[0],
                    },
                )
                observed_deltas.append(systems[1]["top_px"] - systems[0]["top_px"])

        self.assertGreater(
            observed_deltas[1],
            observed_deltas[0] + 100,
            f"Per-system print distance was not reflected in PDF: {observed_deltas}; "
            f"MEI reports={spacing_reports}; SVG groups={svg_system_samples}",
        )


if __name__ == "__main__":
    unittest.main()
