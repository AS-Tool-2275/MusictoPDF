"""Tests for the isolated HOMR MusicXML adapter."""
from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from PIL import Image
from io import BytesIO

from scoreflow.recognition.homr_engine import (
    HomrConfig,
    HomrExecutionError,
    _parse_musicxml,
)
from scoreflow.source import analyze_source


def make_page():
    image = Image.new("RGB", (400, 300), "white")
    output = BytesIO()
    image.save(output, format="PNG")
    return analyze_source(output.getvalue(), "homr-fixture.png").pages[0]


class HomrMusicXmlAdapterTests(unittest.TestCase):
    def test_parses_pitch_duration_tie_and_approximate_imgpos_as_review_observation(self):
        page = make_page()
        xml = """<?xml version="1.0" encoding="UTF-8"?>
        <score-partwise version="4.0">
          <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
          <part id="P1"><measure number="1">
            <attributes><divisions>4</divisions></attributes>
            <!-- imgpos: 120, 80 -->
            <note>
              <pitch><step>F</step><alter>1</alter><octave>4</octave></pitch>
              <duration>2</duration><tie type="start"/>
              <voice>1</voice><staff>1</staff>
              <type>eighth</type><dot/>
              <accidental>sharp</accidental>
            </note>
            <!-- imgpos: 180, 90 -->
            <note><rest/><duration>4</duration><voice>1</voice><staff>1</staff><type>quarter</type></note>
          </measure></part>
        </score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "page.musicxml"
            path.write_text(xml, encoding="utf-8")
            result = _parse_musicxml(path, page, radius=5)

        self.assertEqual(len(result.symbols), 2)
        note, rest = result.symbols
        self.assertEqual(note.pitch.step, "F")
        self.assertEqual(note.pitch.octave, 4)
        self.assertEqual(note.pitch.alter, 1)
        self.assertEqual(note.duration.quarter_units, 1 / 2)
        self.assertTrue(note.tie_start)
        self.assertEqual(note.dots, 1)
        self.assertEqual(note.staff_index, 1)
        self.assertEqual(note.confidence, 0.0)
        self.assertEqual(rest.is_rest, True)
        self.assertEqual(rest.duration.quarter_units, 1)
        self.assertEqual(note.onset, 0)
        self.assertEqual(rest.onset, 1 / 2)
        self.assertTrue(any("approximate attention points" in item for item in result.warnings))

    def test_skips_events_without_imgpos_instead_of_inventing_geometry(self):
        page = make_page()
        xml = """<score-partwise><part id="P1"><measure number="1">
        <attributes><divisions>1</divisions></attributes>
        <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
        </measure></part></score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "page.musicxml"
            path.write_text(xml, encoding="utf-8")
            result = _parse_musicxml(path, page, radius=5)
        self.assertEqual(result.symbols, ())
        self.assertTrue(any("without HOMR imgpos" in item for item in result.warnings))

    def test_rejects_imgpos_outside_source_raster(self):
        page = make_page()
        xml = """<score-partwise><part id="P1"><measure number="1">
        <!-- imgpos: 900, 900 -->
        <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
        </measure></part></score-partwise>"""
        with TemporaryDirectory() as directory:
            path = Path(directory) / "page.musicxml"
            path.write_text(xml, encoding="utf-8")
            with self.assertRaisesRegex(HomrExecutionError, "outside the source page"):
                _parse_musicxml(path, page, radius=5)

    def test_config_rejects_invalid_timeout(self):
        with self.assertRaises(ValueError):
            HomrConfig(timeout_seconds=0)


if __name__ == "__main__":
    unittest.main()
