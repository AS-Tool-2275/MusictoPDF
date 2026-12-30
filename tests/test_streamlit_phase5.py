"""Headless Streamlit acceptance for the MusicXML-to-vector-PDF workflow."""
from __future__ import annotations

from pathlib import Path
import unittest

from streamlit.testing.v1 import AppTest


MUSICXML = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>Phase 5 Streamlit smoke test</work-title></work>
  <part-list>
    <score-part id="P1"><part-name>Voice</part-name></score-part>
  </part-list>
  <part id="P1">
    <measure number="1">
      <attributes>
        <divisions>1</divisions>
        <key><fifths>0</fifths><mode>major</mode></key>
        <time><beats>4</beats><beat-type>4</beat-type></time>
        <clef><sign>G</sign><line>2</line></clef>
      </attributes>
      <note>
        <pitch><step>C</step><octave>4</octave></pitch>
        <duration>1</duration><voice>1</voice><staff>1</staff><type>quarter</type>
        <lyric number="1"><syllabic>single</syllabic><text>Lạy</text></lyric>
      </note>
      <note>
        <pitch><step>D</step><octave>4</octave></pitch>
        <duration>1</duration><voice>1</voice><staff>1</staff><type>quarter</type>
        <lyric number="1"><syllabic>single</syllabic><text>Chúa</text></lyric>
      </note>
      <note>
        <pitch><step>E</step><octave>4</octave></pitch>
        <duration>1</duration><voice>1</voice><staff>1</staff><type>quarter</type>
        <lyric number="1"><syllabic>single</syllabic><text>xin</text></lyric>
      </note>
      <note>
        <pitch><step>F</step><octave>4</octave></pitch>
        <duration>1</duration><voice>1</voice><staff>1</staff><type>quarter</type>
        <lyric number="1"><syllabic>single</syllabic><text>nghe</text></lyric>
      </note>
    </measure>
  </part>
</score-partwise>
""".encode("utf-8")


class StreamlitPhase5WorkflowTests(unittest.TestCase):
    def test_musicxml_upload_review_gate_and_vector_pdf_download_flow(self):
        app_path = Path(__file__).resolve().parents[1] / "app.py"
        at = AppTest.from_file(str(app_path), default_timeout=60).run()
        self.assertFalse(at.exception, msg=str(at.exception))

        uploader = at.file_uploader(key="canonical_musicxml_upload")
        uploader.set_value((
            "phase5_smoke.musicxml",
            MUSICXML,
            "application/vnd.recordare.musicxml+xml",
        ))
        at.run()
        self.assertFalse(at.exception, msg=str(at.exception))

        at.button(key="load_canonical_musicxml").click().run()
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertIn("canonical_score", at.session_state)
        score = at.session_state["canonical_score"]
        self.assertEqual(score.title, "Phase 5 Streamlit smoke test")

        # The render action must remain locked until the human review gate is complete.
        render_button = at.button(key="render_canonical_score")
        self.assertTrue(render_button.disabled)

        # Release-ready export requires a named human review attestation.
        at.text_input(key="canonical_musicxml_reviewer").set_value("reviewer-test")
        at.checkbox(key="canonical_musicxml_review_attested").set_value(True)
        at.run()
        at.button(key="render_canonical_score").click().run()
        self.assertFalse(at.exception, msg=str(at.exception))
        self.assertIn("canonical_score_render", at.session_state)
        artifact = at.session_state["canonical_score_render"]
        self.assertTrue(artifact.pdf_bytes.startswith(b"%PDF-"))
        self.assertTrue(artifact.report["release_ready"])
        self.assertEqual(artifact.report["page_ratio"], "16:9")
        self.assertEqual(artifact.report["human_review_attestation"]["reviewer_id"], "reviewer-test")
        self.assertTrue(artifact.report["human_review_attestation"]["confirmed"])
        # Both the vector PDF and its QA report must be available to the user.
        download_buttons = at.get("download_button")
        self.assertGreaterEqual(len(download_buttons), 2)
        self.assertTrue(
            any("Tải PDF bản nhạc vector 16:9" in button.label for button in download_buttons)
        )
        self.assertTrue(
            any("Tải báo cáo Engraving JSON" in button.label for button in download_buttons)
        )


if __name__ == "__main__":
    unittest.main()
