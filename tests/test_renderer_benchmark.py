from __future__ import annotations

import unittest

import pymupdf

from scoreflow.domain.models import (
    Clef, ClefSign, Duration, KeySignature, Measure, NoteEvent, Pitch,
    ScoreDocument, StaffSystem, TimeSignature,
)
from scoreflow.domain.musicxml import export_musicxml
from scoreflow.engraving.benchmark import benchmark_renderers, render_musicxml_source_preview


class RendererBenchmarkTests(unittest.TestCase):
    def test_unsupported_source_preview_stays_watermarked_review(self):
        musicxml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <score-partwise version="4.0">
          <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
          <part id="P1"><measure number="1">
            <attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time><clef><sign>G</sign><line>2</line></clef></attributes>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><type>quarter</type></note>
          </measure></part>
        </score-partwise>"""
        pdf, report = render_musicxml_source_preview(musicxml)
        self.assertTrue(pdf.startswith(b"%PDF-"))
        self.assertEqual(report["status"], "REVIEW")
        self.assertFalse(report["release_ready"])
        with pymupdf.open(stream=pdf, filetype="pdf") as document:
            self.assertEqual(document.page_count, 1)
            self.assertIn("REVIEW PREVIEW", document[0].get_text())

    def test_same_canonical_score_is_rendered_by_python_and_verovio(self):
        measure = Measure(
            "m1", "1",
            (NoteEvent("e1", Duration(1), Pitch("C", 4), onset=0),),
            time_signature=TimeSignature(4, 4),
            key_signature=KeySignature(0),
        )
        score = ScoreDocument(
            title="Renderer benchmark fixture",
            part_id="P1",
            part_name="Voice",
            measures=(measure,),
            systems=(StaffSystem("s1", ("m1",), 1, 0, 1),),
            clefs={1: Clef(ClefSign.G, 2)},
        )
        musicxml = export_musicxml(score)
        result = benchmark_renderers(score, musicxml)
        self.assertEqual(result["semantic_integrity"]["preserved"], True)
        self.assertEqual(result["python_native"]["status"], "RENDERED")
        self.assertEqual(result["verovio"]["status"], "RENDERED")
        self.assertEqual(result["comparison_status"], "COMPLETE")


if __name__ == "__main__":
    unittest.main()
