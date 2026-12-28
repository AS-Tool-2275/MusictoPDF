import importlib.util
import json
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
    _register_verovio_text_font,
    _load_mei_with_registered_text_font,
    _set_verovio_options,
    _musicxml_unresolved_note_types,
    _apply_mei_lyric_row_offsets,
    _apply_mei_system_spacing,
    _pdf_content_verification,
    _extract_svg_lyric_occurrences,
    _convert_svg_page_to_pdf_bytes,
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
      <print new-page="yes"/>
      <note><pitch><step>E</step><octave>4</octave></pitch><duration>4</duration><voice>1</voice><type>quarter</type><lyric number="1"><syllabic>single</syllabic><text>về</text></lyric></note>
    </measure>
    <measure number="4">
      <note><rest/><duration>4</duration><voice>1</voice><type>quarter</type></note>
    </measure>
  </part>
</score-partwise>
"""


class DirectVerovioTests(unittest.TestCase):
    def test_mei_font_is_registered_after_input_format_switch_and_before_load(self):
        calls = []

        class FakeToolkit:
            def setInputFrom(self, value):
                calls.append(("setInputFrom", value))
                return True

            def registerTextFontFile(self, path, alias):
                calls.append(("registerTextFontFile", Path(path).name, alias))
                return "Noto Sans"

            def loadData(self, payload):
                calls.append(("loadData", payload))
                self.assert_font_registered = any(
                    item[0] == "registerTextFontFile" for item in calls
                )
                return self.assert_font_registered

            def getLog(self):
                return ""

        with tempfile.TemporaryDirectory() as td:
            font_file = Path(td) / "NotoSans-CondensedBold.ttf"
            font_file.write_bytes(b"fake-font-bytes")
            toolkit = FakeToolkit()
            canonical, method = _load_mei_with_registered_text_font(
                toolkit,
                "<mei><music/></mei>",
                font_file,
                expected_canonical_family="Noto Sans",
            )

        self.assertEqual(canonical, "Noto Sans")
        self.assertEqual(method, "registerTextFontFile")
        self.assertEqual(
            [item[0] for item in calls],
            ["setInputFrom", "registerTextFontFile", "loadData"],
        )

    def test_verovio_python_options_are_passed_as_native_dictionary(self):
        class FakeToolkit:
            def __init__(self):
                self.payload = None

            def setOptions(self, payload):
                self.payload = payload
                return True

        toolkit = FakeToolkit()
        options = {"breaks": "encoded", "fontText": "Noto Sans"}
        self.assertTrue(_set_verovio_options(toolkit, options))
        self.assertIsInstance(toolkit.payload, dict)
        self.assertEqual(toolkit.payload, options)

    def test_unknown_or_missing_visible_musicxml_note_type_is_preflighted(self):
        bad = XML.replace(
            "<duration>4</duration><voice>1</voice><type>quarter</type>",
            "<duration>4</duration><voice>1</voice><type>2048</type>",
            1,
        )
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "bad.musicxml"
            source.write_text(bad, encoding="utf-8")
            issues = _musicxml_unresolved_note_types(source)
        self.assertEqual(len(issues), 1)
        self.assertEqual(issues[0]["type"], "2048")
        self.assertEqual(issues[0]["measure"], "1")

    def test_hidden_rest_without_resolvable_note_type_is_preflighted(self):
        score = XML.replace(
            '<note><rest/><duration>4</duration><voice>1</voice><type>quarter</type></note>',
            '<note print-object="no"><rest/><duration>2048</duration><voice>1</voice></note>',
            1,
        )
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "hidden_rest.musicxml"
            source.write_text(score, encoding="utf-8")
            issues = _musicxml_unresolved_note_types(source)
        self.assertEqual(len(issues), 1)
        self.assertTrue(issues[0]["hidden_rest"])
        self.assertIsNone(issues[0]["type"])

    def test_page_without_lyrics_can_be_rendered_without_lyric_font_calibration(self):
        svg = "<svg xmlns='http://www.w3.org/2000/svg' width='100px' height='100px' viewBox='0 0 100 100'><text>Title</text></svg>"
        pdf_bytes = _convert_svg_page_to_pdf_bytes(
            svg, output_width_px=100, output_height_px=100
        )
        self.assertGreater(len(pdf_bytes), 100)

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
        self.assertEqual(options["lyricWordSpace"], 4.0)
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

    def test_pdf_content_verification_reports_missing_source_title_as_not_provided(self):
        with tempfile.TemporaryDirectory() as td:
            import pymupdf as fitz
            pdf_path = Path(td) / "no_source_title.pdf"
            document = fitz.open()
            page = document.new_page(width=406.4, height=228.6)
            page.insert_text((40, 60), "Interpreted score Hồng")
            document.save(pdf_path)
            document.close()

            report = _pdf_content_verification(
                pdf_path,
                ["Hồng"],
                None,
                ["Hồng"],
                ["Interpreted score", "Hồng"],
            )

            self.assertEqual(report["status"], "PASS")
            self.assertEqual(report["title_verification_status"], "NOT_PROVIDED")
            self.assertIsNone(report["title_present"])
            self.assertIsNone(report["title_verified_from_svg"])
            self.assertIsNone(report["title_verified_from_pdf"])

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
            self.assertEqual(VEROVIO_TEXT_FONT_ALIAS, "Noto Sans Condensed")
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


    def test_mei_system_spacing_is_attached_to_receiving_system_boundary(self):
        from lxml import etree
        from scoreflow_direct_verovio import _apply_mei_system_spacing
        from scoreflow_spacing_optimizer import _font_vertical_metrics, _lyric_vertical_metrics

        font_metrics = _font_vertical_metrics(None, 16.0)
        points_per_tenth = 72.0 * (7.0 / 40.0) / 25.4
        terminal = _lyric_vertical_metrics(
            3,
            16.0,
            lowest_note_y_tenths=-40.0,
            points_per_tenth=points_per_tenth,
            font_line_height_pt=font_metrics["line_height_pt"],
        )
        terminal_below_staff_mm = (
            terminal["terminal_height_mm"] - terminal["staff_height_mm"]
        )
        target_gap_mm = 38.0
        distance_tenths = round((terminal_below_staff_mm + target_gap_mm) * 40.0 / 7.0)
        musicxml = f"""<?xml version="1.0"?>
        <score-partwise version="4.0">
          <defaults><scaling><millimeters>7</millimeters><tenths>40</tenths></scaling></defaults>
          <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
          <part id="P1">
            <measure number="1">
              <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type>
                <lyric number="1"><text>one</text></lyric>
                <lyric number="2"><text>two</text></lyric>
                <lyric number="3"><text>three</text></lyric>
              </note>
            </measure>
            <measure number="2">
              <print new-system="yes"><system-layout><system-distance>{distance_tenths}</system-distance></system-layout></print>
              <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type></note>
            </measure>
            <measure number="3">
              <print new-system="yes" new-page="yes"/>
              <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><voice>1</voice><type>quarter</type></note>
            </measure>
          </part>
        </score-partwise>"""
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "source.musicxml"
            source.write_text(musicxml, encoding="utf-8")
            mei = etree.fromstring(b"""<mei xmlns="http://www.music-encoding.org/ns/mei">
              <music><body><mdiv><score><scoreDef spacing.system="46"/>
                <section>
                  <scoreDef spacing.system="32"/>
                  <measure n="1"/>
                  <measure n="2"/>
                  <section>
                    <scoreDef spacing.system="22" type="scoreflow-layout"/>
                    <measure n="3"/>
                  </section>
                </section>
              </score></mdiv></body></music>
            </mei>""")
            report = _apply_mei_system_spacing(
                mei,
                source,
                lyric_font_size_pt=16.0,
            )

        self.assertEqual(report["status"], "PASS", report)
        self.assertEqual(report["system_spacing_mode"], "musicxml_system_distance_residual_gap_mm")
        self.assertEqual(report["score_defs_updated"], 2, report)
        self.assertEqual(report["score_defs_inserted"], 1, report)
        self.assertEqual(report["stale_scoreflow_layout_defs_removed"], 1, report)
        actual_system = report["per_system_spacing"][0]
        # The adapter derives clearance from the MusicXML-encoded distance
        # minus the measured lyric extent. Assert that relationship directly
        # rather than assuming the fixture's pitch maps to a guessed staff Y.
        self.assertAlmostEqual(
            actual_system["required_gap_after_lyrics_mm"],
            actual_system["encoded_system_distance_mm"]
            - actual_system["previous_lyric_terminal_below_staff_mm"],
            delta=0.05,
        )
        self.assertEqual(
            report["spacing_system_maximum_value_mm"],
            actual_system["required_gap_after_lyrics_mm"],
            report,
        )
        self.assertAlmostEqual(
            actual_system["spacing_system_value_mm"],
            actual_system["required_gap_after_lyrics_mm"],
            delta=0.01,
        )
        self.assertEqual(
            actual_system["encoded_system_distance_mm"],
            round(distance_tenths * 7.0 / 40.0, 2),
        )
        self.assertEqual(actual_system["system_distance_source"], "print_system_layout")
        mei_measure_1 = mei.xpath("//*[local-name()='measure' and @n='1']")[0]
        mei_measure_2 = mei.xpath("//*[local-name()='measure' and @n='2']")[0]
        mei_measure_3 = mei.xpath("//*[local-name()='measure' and @n='3']")[0]
        local_2 = mei_measure_2.getprevious()
        self.assertEqual(local_2.get("type"), "scoreflow-system-spacing")
        self.assertEqual(
            local_2.get("spacing.system"),
            str(actual_system["spacing_system_value_mei_units"]),
        )
        self.assertAlmostEqual(
            actual_system["spacing_system_value_mm"],
            actual_system["spacing_system_value_mei_units"]
            * report["mei_unit_mm"],
            delta=report["mei_unit_mm"] + 0.01,
        )
        self.assertFalse(
            any(
                node is not None and node.get("type") == "scoreflow-system-spacing"
                for node in [mei_measure_1.getprevious(), mei_measure_3.getprevious()]
            )
        )
        self.assertEqual(
            [item["page_start"] for item in report["per_system_spacing"]],
            [False, True],
        )
        self.assertFalse(any(
            node.get("type") in {"scoreflow-layout", "scoreflow-system-spacing"}
            and node is not local_2
            for node in mei.iter() if etree.QName(node).localname == "scoreDef"
        ))

    def test_mei_system_spacing_falls_back_to_musicxml_default_distance(self):
        from lxml import etree
        from scoreflow_direct_verovio import _apply_mei_system_spacing

        musicxml = XML.replace(
            '<defaults><lyric-font font-family="Noto Sans Condensed" font-size="54" font-weight="bold"/></defaults>',
            '<defaults><scaling><millimeters>7</millimeters><tenths>40</tenths></scaling>'
            '<system-layout><system-distance>240</system-distance></system-layout>'
            '<lyric-font font-family="Noto Sans Condensed" font-size="54" font-weight="bold"/></defaults>',
            1,
        ).replace(
            '<measure number="2">',
            '<measure number="2"><print new-system="yes"/>',
            1,
        )
        mei = etree.fromstring(b"""<mei xmlns="http://www.music-encoding.org/ns/mei">
          <music><body><mdiv><score><scoreDef/>
            <section>
              <measure n="1"/>
              <measure n="2"/>
              <measure n="3"/>
              <measure n="4"/>
            </section>
          </score></mdiv></body></music>
        </mei>""")

        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "default_distance.musicxml"
            source.write_text(musicxml, encoding="utf-8")
            report = _apply_mei_system_spacing(
                mei, source, lyric_font_size_pt=16.0
            )

        self.assertEqual(report["status"], "PASS", report)
        self.assertEqual(report["system_spacing_mode"], "musicxml_system_distance_residual_gap_mm")
        receiving = next(
            item for item in report["per_system_spacing"]
            if item["receiving_system_start_measure_1based"] == 2
        )
        self.assertEqual(receiving["system_distance_source"], "defaults_system_layout")
        self.assertAlmostEqual(receiving["encoded_system_distance_mm"], 42.0, delta=0.01)
        mei_measure_2 = mei.xpath("//*[local-name()='measure' and @n='2']")[0]
        local_2 = mei_measure_2.getprevious()
        self.assertEqual(local_2.get("type"), "scoreflow-system-spacing")
        self.assertEqual(
            local_2.get("spacing.system"),
            str(receiving["spacing_system_value_mei_units"]),
        )
        self.assertAlmostEqual(
            receiving["spacing_system_value_mm"],
            receiving["spacing_system_value_mei_units"] * report["mei_unit_mm"],
            delta=report["mei_unit_mm"] + 0.01,
        )
        self.assertLess(
            receiving["spacing_system_value_mm"],
            receiving["encoded_system_distance_mm"],
        )
        self.assertAlmostEqual(
            report["spacing_system_maximum_value_mm"],
            receiving["required_gap_after_lyrics_mm"],
            delta=0.01,
        )

    def test_font_vertical_metrics_are_relative_to_selected_size(self):
        from scoreflow_spacing_optimizer import _font_vertical_metrics

        reports = [
            _font_vertical_metrics(None, size)
            for size in (14.0, 16.0, 24.0, 32.95, 40.0)
        ]
        line_height_ems = [report["line_height_em"] for report in reports]
        self.assertTrue(all(1.0 <= value <= 1.8 for value in line_height_ems), reports)
        self.assertLess(max(line_height_ems) - min(line_height_ems), 0.10, reports)
        for report in reports:
            self.assertAlmostEqual(
                report["baseline_clearance_pt"],
                report["line_height_pt"] * 0.36,
                delta=0.01,
            )

    def test_mei_lyric_rows_use_ordered_rank_per_section_and_staff(self):
        from lxml import etree

        musicxml = """<?xml version="1.0"?>
        <score-partwise version="4.0">
          <defaults><scaling><millimeters>7</millimeters><tenths>40</tenths></scaling></defaults>
        </score-partwise>"""
        mei = etree.fromstring(b"""<mei xmlns="http://www.music-encoding.org/ns/mei">
          <music><body><mdiv><score>
            <section xml:id="verse-section">
              <measure>
                <staff n="1"><layer>
                  <note><verse n="1"><syl>verse one</syl></verse></note>
                  <note><verse n="3"><syl>verse three</syl></verse></note>
                  <note><verse n="4"><syl>verse four</syl></verse></note>
                  <note><verse n="7"><syl>verse seven</syl></verse></note>
                </layer></staff>
                <staff n="2"><layer>
                  <note><verse n="1"><syl>second staff</syl></verse></note>
                </layer></staff>
              </measure>
            </section>
            <section xml:id="chorus-section">
              <measure><staff n="1"><layer>
                <note><verse n="4"><syl>chorus numbered four</syl></verse></note>
              </layer></staff></measure>
            </section>
          </score></mdiv></body></music>
        </mei>""")
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "source.musicxml"
            source.write_text(musicxml, encoding="utf-8")
            report = _apply_mei_lyric_row_offsets(
                mei,
                lyric_font_size_pt=16.0,
                musicxml_source=source,
            )

        samples = {item["text"]: item for item in report["samples"]}
        self.assertEqual(report["status"], "PASS", report)
        self.assertEqual(report["verse_groups"], 3, report)
        self.assertEqual(samples["verse one"]["row_index"], 0)
        self.assertEqual(samples["verse three"]["row_index"], 1)
        self.assertEqual(samples["verse four"]["row_index"], 2)
        self.assertEqual(samples["verse seven"]["row_index"], 3)
        self.assertEqual(samples["second staff"]["row_index"], 0)
        self.assertEqual(samples["chorus numbered four"]["row_index"], 0)
        self.assertLess(samples["verse seven"]["vo"], samples["verse four"]["vo"])
        self.assertLess(samples["verse four"]["vo"], samples["verse three"]["vo"])
        self.assertLess(samples["verse three"]["vo"], samples["verse one"]["vo"])
        self.assertAlmostEqual(
            samples["chorus numbered four"]["vo"],
            samples["verse one"]["vo"],
            delta=0.001,
        )
        self.assertAlmostEqual(
            report["font_metrics"]["line_height_pt"],
            16.0 * report["font_metrics"]["line_height_em"],
            delta=0.01,
        )

    @unittest.skipUnless(
        importlib.util.find_spec("verovio")
        and importlib.util.find_spec("cairosvg")
        and importlib.util.find_spec("pypdf"),
        "Verovio/CairoSVG/pypdf not installed in this environment",
    )
    @unittest.skipUnless(
        importlib.util.find_spec("verovio")
        and importlib.util.find_spec("cairosvg")
        and importlib.util.find_spec("pypdf"),
        "Verovio/CairoSVG/pypdf not installed in this environment",
    )
    def test_page_without_lyrics_does_not_abort_a_multi_page_score(self):
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "no_lyrics_on_page_two.musicxml"
            output = Path(td) / "output.pdf"
            score = XML.replace(
                '<lyric number="1"><syllabic>single</syllabic><text>về</text></lyric>',
                "",
                1,
            )
            source.write_text(score, encoding="utf-8")
            report = render_musicxml_to_pdf(
                source,
                output,
                page_width_mm=160.0,
                page_height_mm=228.6,
                margin_mm=6.35,
                systems_per_page=1,
                text_font_family="Noto Sans Condensed",
                lyric_font_size_pt=32.95,
            )
            self.assertTrue(output.is_file())
            self.assertEqual(report["page_count"], 2)
            statuses = [
                page["lyric_size_verification_status"]
                for page in report["pages"]
            ]
            self.assertEqual(statuses, ["PASS", "NOT_APPLICABLE"])
            self.assertTrue(report["pdf_content_verification"]["svg_lyrics_complete"])
            self.assertIsNone(report["pages"][1]["lyric_font_size_svg_css_px"])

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
                self.assertAlmostEqual(page["pdf_page_width_mm"], 160.0, delta=0.5)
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
            self.assertEqual(report["registered_font_family"], "Noto Sans Condensed")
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
                page_width_mm=160.0,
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
    def test_lyric_spacing_generalizes_across_font_sizes_and_page_shapes(self):
        import pymupdf as fitz
        from lxml import etree
        from pdf_visual_qa import _staff_system_count

        profiles = (
            (14.0, 210.0, 297.0),
            (20.0, 297.0, 210.0),
            (32.95, 406.4, 228.6),
        )
        for font_size, page_width_mm, page_height_mm in profiles:
            with self.subTest(
                font_size=font_size,
                page_width_mm=page_width_mm,
                page_height_mm=page_height_mm,
            ):
                with tempfile.TemporaryDirectory() as td:
                    source = Path(td) / "multi_verse.musicxml"
                    output = Path(td) / "multi_verse.pdf"
                    score = XML.replace(
                        '<print new-page="yes"/>',
                        "",
                        1,
                    ).replace(
                        '<lyric number="1"><syllabic>single</syllabic><text>Con</text><extend type="start"/></lyric>',
                        '<lyric number="1"><syllabic>single</syllabic><text>Con</text><extend type="start"/></lyric>'
                        '<lyric number="3"><syllabic>single</syllabic><text>Gọi</text></lyric>'
                        '<lyric number="4"><syllabic>single</syllabic><text>Đường</text></lyric>',
                        1,
                    )
                    # Give the staff lines enough horizontal content to remain
                    # detectable at 144 DPI on wider landscape pages. Only the
                    # first four measures carry lyric samples; extra measures
                    # carry notes/rests only and do not alter the lyric test.
                    fixture_root = etree.fromstring(score.encode("utf-8"))
                    fixture_part = next(
                        node for node in fixture_root
                        if etree.QName(node).localname == "part"
                    )
                    fixture_measures = [
                        node for node in fixture_part
                        if etree.QName(node).localname == "measure"
                    ]
                    next_number = max(int(node.get("number", "0")) for node in fixture_measures) + 1
                    for cycle in range(2):
                        for original in fixture_measures:
                            clone = deepcopy(original)
                            clone.set("number", str(next_number))
                            next_number += 1
                            for child in list(clone):
                                if etree.QName(child).localname == "print":
                                    clone.remove(child)
                            for lyric in list(clone.iter()):
                                if etree.QName(lyric).localname == "lyric":
                                    parent = lyric.getparent()
                                    if parent is not None:
                                        parent.remove(lyric)
                            fixture_part.append(clone)
                    score = etree.tostring(
                        fixture_root, encoding="unicode", xml_declaration=False
                    )
                    source.write_text(score, encoding="utf-8")
                    from scoreflow_spacing_optimizer import optimize_musicxml_layout
                    optimized = Path(td) / "multi_verse.optimized.musicxml"
                    layout_report = optimize_musicxml_layout(
                        source,
                        optimized,
                        page_width_mm=page_width_mm,
                        page_height_mm=page_height_mm,
                        margin_mm=6.35,
                        systems_per_page=4,
                        target_system_count=2,
                        lyric_font_size_pt=font_size,
                    )
                    self.assertEqual(layout_report["status"], "PASS", layout_report)
                    self.assertEqual(
                        len(layout_report["system_starts_1based"]),
                        2,
                        layout_report,
                    )
                    report = render_musicxml_to_pdf(
                        optimized,
                        output,
                        page_width_mm=page_width_mm,
                        page_height_mm=page_height_mm,
                        margin_mm=6.35,
                        systems_per_page=4,
                        text_font_family="Noto Sans Condensed",
                        lyric_font_size_pt=font_size,
                    )
                    self.assertEqual(report["page_count"], 1)
                    self.assertTrue(report["pages"][0]["matches_target_physical_size"])
                    self.assertAlmostEqual(
                        report["lyric_font_vertical_metrics"]["font_size_pt"],
                        font_size,
                        delta=0.01,
                    )
                    self.assertEqual(
                        report["mei_lyric_row_report"]["font_metrics"]["line_height_pt"],
                        report["lyric_font_vertical_metrics"]["line_height_pt"],
                    )
                    with fitz.open(output) as document:
                        page = document[0]
                        self.assertAlmostEqual(page.rect.width, page_width_mm * 72.0 / 25.4, delta=1.0)
                        self.assertAlmostEqual(page.rect.height, page_height_mm * 72.0 / 25.4, delta=1.0)
                        count, systems = _staff_system_count(page, dpi=144)
                        diagnostic_words = [
                            [round(float(value), 2) if isinstance(value, (int, float)) else str(value)
                             for value in word[:5]]
                            for word in page.get_text("words")
                        ]
                        self.assertEqual(count, 2, {
                            "staff_candidates": systems,
                            "text_words": diagnostic_words,
                            "layout_report": layout_report,
                        })
                        words = [
                            word for word in page.get_text("words")
                            if unicodedata.normalize("NFC", str(word[4])).strip()
                            in {"Con", "Gọi", "Đường"}
                        ]
                        by_text = {
                            unicodedata.normalize("NFC", str(word[4])).strip(): word
                            for word in words
                        }
                        self.assertEqual(set(by_text), {"Con", "Gọi", "Đường"})
                        staff_bottom_pt = systems[0]["bottom_px"] / 2.0
                        self.assertGreaterEqual(
                            float(by_text["Con"][1]),
                            staff_bottom_pt + 2.0,
                            {
                                "font_size_pt": font_size,
                                "staff_bottom_pt": staff_bottom_pt,
                                "first_lyric_top_pt": float(by_text["Con"][1]),
                                "mei_lyric_row_report": report.get("mei_lyric_row_report"),
                            },
                        )
                        baselines = [
                            (float(by_text[word][1]) + float(by_text[word][3])) / 2.0
                            for word in ("Con", "Gọi", "Đường")
                        ]
                        line_height_pt = float(
                            report["lyric_font_vertical_metrics"]["line_height_pt"]
                        )
                        gaps = [
                            baselines[1] - baselines[0],
                            baselines[2] - baselines[1],
                        ]
                        self.assertTrue(
                            all(gap >= line_height_pt + 2.0 for gap in gaps),
                            {
                                "font_size_pt": font_size,
                                "line_height_pt": line_height_pt,
                                "baseline_gaps_pt": gaps,
                                "mei_lyric_row_report": report.get("mei_lyric_row_report"),
                            },
                        )
                        next_staff_top_pt = systems[1]["top_px"] / 2.0
                        final_lyric_bottom_pt = float(by_text["Đường"][3])
                        self.assertGreaterEqual(
                            next_staff_top_pt - final_lyric_bottom_pt,
                            10.0,
                            {
                                "font_size_pt": font_size,
                                "final_lyric_bottom_pt": final_lyric_bottom_pt,
                                "next_staff_top_pt": next_staff_top_pt,
                                "staff_candidates": systems,
                                "spacing_report": report.get("mei_system_spacing_report"),
                            },
                        )

    @unittest.skipUnless(
        importlib.util.find_spec("verovio")
        and importlib.util.find_spec("cairosvg")
        and importlib.util.find_spec("pypdf"),
        "Verovio/CairoSVG/pypdf not installed in this environment",
    )
    def test_top_down_spacing_reserves_the_complete_three_verse_block_before_next_staff(self):
        import pymupdf as fitz
        from lxml import etree
        from pdf_visual_qa import _staff_system_count, inspect_pdf_layout
        from scoreflow_spacing_optimizer import optimize_musicxml_layout

        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "three_verses_then_single_verse.musicxml"
            optimized = Path(td) / "three_verses_then_single_verse.optimized.musicxml"
            output = Path(td) / "three_verses_then_single_verse.pdf"
            score = XML.replace(
                '<print new-page="yes"/>',
                "",
                1,
            ).replace(
                '<lyric number="1"><syllabic>single</syllabic><text>Con</text><extend type="start"/></lyric>',
                '<lyric number="1"><syllabic>single</syllabic><text>Con</text><extend type="start"/></lyric>'
                '<lyric number="2"><syllabic>single</syllabic><text>Gọi</text></lyric>'
                '<lyric number="3"><syllabic>single</syllabic><text>Đường</text></lyric>',
                1,
            )
            fixture_root = etree.fromstring(score.encode("utf-8"))
            fixture_part = next(
                node for node in fixture_root
                if etree.QName(node).localname == "part"
            )
            fixture_measures = [
                node for node in fixture_part
                if etree.QName(node).localname == "measure"
            ]
            # Expand to two six-measure systems so staff geometry is realistic
            # at projection scale. Keep the three-row block in system 1 and
            # exactly one lyric row at the start of system 2.
            for cycle in range(2):
                for original_index, original in enumerate(fixture_measures):
                    clone = deepcopy(original)
                    clone.set("number", str(len([
                        node for node in fixture_part
                        if etree.QName(node).localname == "measure"
                    ]) + 1))
                    for child in list(clone):
                        if etree.QName(child).localname == "print":
                            clone.remove(child)
                    if not (cycle == 0 and original_index == 2):
                        for lyric in list(clone.iter()):
                            if etree.QName(lyric).localname == "lyric":
                                parent = lyric.getparent()
                                if parent is not None:
                                    parent.remove(lyric)
                    fixture_part.append(clone)
            # The original copy of measure 3 remains in system 1, while its
            # first clone (measure 7) is the single-row lyric start of system 2.
            # Remove the original lyric so the acceptance fixture has only one
            # occurrence of "về" in the receiving system.
            for lyric in list(fixture_measures[2].iter()):
                if etree.QName(lyric).localname == "lyric":
                    parent = lyric.getparent()
                    if parent is not None:
                        parent.remove(lyric)
            source.write_bytes(etree.tostring(
                fixture_root, encoding="UTF-8", xml_declaration=True, pretty_print=True
            ))

            layout = optimize_musicxml_layout(
                source,
                optimized,
                page_width_mm=406.4,
                page_height_mm=228.6,
                margin_mm=6.35,
                systems_per_page=4,
                fixed_system_starts_1based=[1, 7],
                target_system_count=2,
                lyric_font_size_pt=16.0,
            )
            self.assertEqual(layout["status"], "PASS", layout)
            self.assertEqual(layout["system_count"], 2, layout)
            self.assertEqual(layout["system_starts_1based"], [1, 7], layout)
            self.assertEqual(layout["systems_per_page_actual"], [2], layout)
            self.assertEqual(layout["page_break_before_systems_1based"], [], layout)
            self.assertEqual(
                [item["lyric_verse_rows"] for item in layout["system_distance_mm_by_system"]],
                [3, 1],
                layout["system_distance_mm_by_system"],
            )

            optimized_tree = etree.parse(str(optimized))
            measures = optimized_tree.xpath("//*[local-name()='part'][1]/*[local-name()='measure']")
            receiving_start = int(layout["system_starts_1based"][1])
            receiving_print = measures[receiving_start - 1].xpath("./*[local-name()='print']")[0]
            encoded_distance = float(receiving_print.xpath(
                "string(./*[local-name()='system-layout']/*[local-name()='system-distance'])"
            ))
            expected_previous_distance = (
                layout["system_distance_mm_by_system"][0]["system_distance_mm"] * 40.0 / 7.0
            )
            self.assertAlmostEqual(
                encoded_distance,
                expected_previous_distance,
                delta=1.0,
                msg="The receiving system must carry the previous system's complete lyric-block distance.",
            )

            report = render_musicxml_to_pdf(
                optimized,
                output,
                page_width_mm=406.4,
                page_height_mm=228.6,
                margin_mm=6.35,
                systems_per_page=4,
                text_font_family="Noto Sans Condensed",
                lyric_font_size_pt=16.0,
            )
            self.assertEqual(report["page_count"], 1)
            spacing = report["mei_system_spacing_report"]
            self.assertEqual(spacing["status"], "PASS", spacing)
            receiving_spacing = next(
                item for item in spacing["per_system_spacing"]
                if item["receiving_system_start_measure_1based"] == receiving_start
            )
            self.assertAlmostEqual(
                receiving_spacing["encoded_system_distance_mm"],
                layout["system_distance_mm_by_system"][0]["system_distance_mm"],
                delta=0.2,
            )
            self.assertGreater(
                receiving_spacing["previous_lyric_terminal_below_staff_mm"],
                20.0,
                receiving_spacing,
            )

            with fitz.open(output) as document:
                page = document[0]
                count, systems = _staff_system_count(page, dpi=144)
                self.assertEqual(count, 2, {
                    "detected_systems": systems,
                    "page_count": report.get("page_count"),
                    "page_reports": report.get("pages"),
                    "mei_layout_marker_report": report.get("mei_layout_marker_report"),
                    "musicxml_system_starts": layout.get("system_starts_1based"),
                    "spacing_report": spacing,
                })
                final_verse = [
                    word for word in page.get_text("words")
                    if unicodedata.normalize("NFC", str(word[4])).strip() == "Đường"
                ]
                self.assertEqual(len(final_verse), 1, page.get_text("words"))
                next_staff_top_pt = systems[1]["top_px"] / 2.0
                final_verse_bottom_pt = float(final_verse[0][3])
                self.assertGreaterEqual(
                    next_staff_top_pt - final_verse_bottom_pt,
                    10.0,
                    {
                        "next_staff_top_pt": next_staff_top_pt,
                        "final_verse_bottom_pt": final_verse_bottom_pt,
                        "systems": systems,
                        "spacing_report": spacing,
                    },
                )
                visual_qa = inspect_pdf_layout(
                    output,
                    expected_system_count=2,
                    expected_systems_per_page=[2],
                    lyric_tokens=["Con", "Gọi", "Đường", "về"],
                    chord_tokens=["Dm"],
                    expected_page_size_mm=(406.4, 228.6),
                )
                self.assertEqual(visual_qa["status"], "PASS", visual_qa)
                self.assertEqual(visual_qa["text_geometry_status"], "PASS", visual_qa)

    @unittest.skipUnless(
        importlib.util.find_spec("verovio")
        and importlib.util.find_spec("cairosvg")
        and importlib.util.find_spec("pypdf"),
        "Verovio/CairoSVG/pypdf not installed in this environment",
    )
    def test_renderer_applies_conservative_system_gap_from_lyric_geometry(self):
        import pymupdf as fitz
        from lxml import etree
        from pdf_visual_qa import _staff_system_count
        from scoreflow_spacing_optimizer import optimize_musicxml_layout
        from scoreflow_direct_verovio import build_verovio_options

        renderer_options = build_verovio_options(
            page_width_mm=160.0,
            page_height_mm=228.6,
            margin_mm=6.35,
            systems_per_page=4,
            text_font_family="Noto Sans Condensed",
            lyric_font_size_pt=16.0,
        )
        self.assertNotIn("spacingSystem", renderer_options)
        self.assertNotIn("spacingStaff", renderer_options)

        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "input.musicxml"
            optimized = Path(td) / "optimized.musicxml"
            output = Path(td) / "output.pdf"
            score = XML.replace(
                '<print new-system="yes" new-page="yes"/>', "", 1
            )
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

            report = render_musicxml_to_pdf(
                optimized, output,
                page_width_mm=160.0, page_height_mm=228.6,
                margin_mm=6.35, systems_per_page=4,
                text_font_family="Noto Sans Condensed",
                lyric_font_size_pt=16.0,
            )
            self.assertEqual(report["page_count"], 1)
            spacing_report = report.get("mei_system_spacing_report", {})
            self.assertEqual(spacing_report.get("status"), "PASS", spacing_report)
            self.assertEqual(
                spacing_report.get("system_spacing_mode"),
                "musicxml_system_distance_residual_gap_mm",
                spacing_report,
            )
            self.assertGreater(
                max(
                    item["spacing_system_value_mm"]
                    for item in spacing_report.get("per_system_spacing", [])
                    if not item["page_start"]
                ),
                0,
                spacing_report,
            )
            self.assertGreater(spacing_report.get("score_defs_inserted", 0), 0, spacing_report)
            # Local MEI values are retained as per-system provenance; Verovio
            # 6.5.0 also needs the conservative toolkit minimum to make those
            # clearances visible in the final PDF geometry.
            self.assertGreater(
                spacing_report.get("global_spacing_system_minimum_mei_units", 0),
                12,
                spacing_report,
            )
            self.assertEqual(
                spacing_report.get("spacing_system_scope"),
                "conservative_global_minimum_from_max_per_system_residual_gap",
                spacing_report,
            )
            self.assertGreaterEqual(
                spacing_report.get("global_spacing_system_minimum_mm", 0.0),
                spacing_report.get("spacing_system_maximum_value_mm", 0.0) - 0.1,
                spacing_report,
            )
            with fitz.open(output) as document:
                count, systems = _staff_system_count(document[0], dpi=144)
            self.assertEqual(count, 2, {
                "detected_systems": systems,
                "spacing_report": spacing_report,
                "page_report": report.get("pages", [{}])[0],
            })
            top_to_top_px = systems[1]["top_px"] - systems[0]["top_px"]
            first_system_plan = layout["system_distance_mm_by_system"][0]
            expected_top_to_top_px = (
                first_system_plan["staff_height_mm"]
                + first_system_plan["system_distance_mm"]
            ) * 144.0 / 25.4
            geometry_context = {
                "top_to_top_px": top_to_top_px,
                "expected_top_to_top_px": expected_top_to_top_px,
                "detected_systems": systems,
                "spacing_report": spacing_report,
                "svg_system_group_samples": report.get("pages", [{}])[0].get("svg_system_group_samples"),
            }
            self.assertGreaterEqual(
                top_to_top_px,
                expected_top_to_top_px - 12.0,
                geometry_context,
            )
            # Local MEI values and the conservative toolkit minimum must not
            # stack into an oversized blank band between otherwise adjacent
            # systems. Allow only rasterization/engraving rounding tolerance.
            self.assertLessEqual(
                top_to_top_px,
                expected_top_to_top_px + 24.0,
                geometry_context,
            )


if __name__ == "__main__":
    unittest.main()
