import tempfile
import unittest
from pathlib import Path

from lxml import etree

from source_metadata import _metadata_from_lines, apply_source_metadata_to_musicxml
from musicxml_qa import _check_schema


class SourceMetadataTests(unittest.TestCase):
    def test_extracts_title_author_links_email_channels_and_copyright(self):
        lines = [
            {"page": 2, "text": "Name: Hồng ân Chúa. Hồng ân Chúa ả ơi là tiếng hát ru của mẹ"},
            {"page": 2, "text": "Author/Composer: Fa lê"},
            {"page": 2, "text": "Link: https://truongca.com/nhac/26140-hong-an-chua"},
            {"page": 2, "text": "Email: info@truongca.com"},
            {"page": 2, "text": "Chanel Piano Tutorial: https://Youtube.com/@PianoTutorialSheetMusic"},
            {"page": 2, "text": "Chanel Beginner Piano Sheet PDF: https://Youtube.com/@PianoPDF"},
            {"page": 2, "text": "Chanel on X: https://x.com/PianoSnap"},
            {"page": 2, "text": "My personal channel: https://www.youtube.com/@SnapPiano"},
            {"page": 2, "text": "Ask a sheet: https://truongca.com/ask.php"},
            {"page": 2, "text": "Copyright Disclaimers - No Rights Reserved"},
            {"page": 2, "text": "This work is shared for educational purposes."},
        ]
        report = _metadata_from_lines(lines, {})
        self.assertEqual(report["title"], "Hồng ân Chúa")
        self.assertEqual(report["composer"], "Fa lê")
        self.assertEqual(report["source_url"], "https://truongca.com/nhac/26140-hong-an-chua")
        self.assertEqual(report["email"], "info@truongca.com")
        self.assertEqual(len(report["channels"]), 4)
        self.assertEqual(len(report["links"]), 1)
        self.assertEqual(report["links"][0]["url"], "https://truongca.com/ask.php")
        self.assertIn("No Rights Reserved", report["copyright_disclaimer"])
        self.assertIn("educational purposes", report["copyright_disclaimer"])

    def test_replaces_interpreted_score_placeholder_with_source_title(self):
        source_xml = """<?xml version="1.0"?>
<score-partwise version="4.0">
  <work><work-title>Interpreted score</work-title></work>
  <movement-title>Interpreted score</movement-title>
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1"><measure number="1">
    <note><rest/><duration>1</duration><voice>1</voice><type>quarter</type></note>
  </measure></part>
</score-partwise>"""
        metadata = {"title": "Hồng ân Chúa", "composer": "Fa lê"}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output = root / "in.musicxml", root / "out.musicxml"
            source.write_text(source_xml, encoding="utf-8")
            report = apply_source_metadata_to_musicxml(source, output, metadata)
            tree = etree.parse(str(output))
            self.assertEqual(
                tree.xpath("string(//*[local-name()='work-title'])"),
                "Hồng ân Chúa",
            )
            self.assertEqual(
                tree.xpath("string(//*[local-name()='movement-title'])"),
                "Hồng ân Chúa",
            )
            self.assertIn("title", report["updated_fields"])

    def test_maps_metadata_to_musicxml_without_creating_lyrics(self):
        source_xml = """<?xml version="1.0"?>
<score-partwise version="4.0">
  <identification><encoding><software>Existing OMR</software></encoding></identification>
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1"><measure number="1">
    <note><pitch><step>C</step><octave>4</octave></pitch><duration>10080</duration><voice>1</voice><type>quarter</type></note>
  </measure></part>
</score-partwise>"""
        metadata = {
            "title": "Hồng ân Chúa",
            "composer": "Fa lê",
            "source_url": "https://truongca.com/nhac/26140-hong-an-chua",
            "email": "info@truongca.com",
            "channels": [{"label": "Piano Tutorial Channel", "url": "https://youtube.com/@PianoTutorialSheetMusic"}],
            "links": [{"label": "Ask a sheet", "url": "https://truongca.com/ask.php"}],
            "copyright_disclaimer": "No Rights Reserved",
            "other_text": ["Hồng ân Chúa, file .PDF", "Powered by TTTH"],
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output = root / "in.musicxml", root / "out.musicxml"
            source.write_text(source_xml, encoding="utf-8")
            report = apply_source_metadata_to_musicxml(source, output, metadata)
            tree = etree.parse(str(output))
            self.assertEqual(tree.xpath("string(//*[local-name()='work-title'])"), "Hồng ân Chúa")
            self.assertEqual(tree.xpath("string(//*[local-name()='creator' and @type='composer'])"), "Fa lê")
            fields = {
                node.get("name"): node.text
                for node in tree.xpath("//*[local-name()='miscellaneous-field']")
            }
            self.assertEqual(fields["source_url"], metadata["source_url"])
            self.assertEqual(fields["contact_email"], metadata["email"])
            self.assertIn("source_link_ask_a_sheet", fields)
            self.assertEqual(fields["source_link_ask_a_sheet"], "https://truongca.com/ask.php")
            self.assertEqual(fields["source_note_1"], "Hồng ân Chúa, file .PDF")
            self.assertEqual(fields["source_note_2"], "Powered by TTTH")
            self.assertEqual(fields["copyright_disclaimer"], metadata["copyright_disclaimer"])
            self.assertEqual(len(tree.xpath("//*[local-name()='lyric']")), 0)
            self.assertTrue(report["metadata_is_separate_from_lyrics"])
            identification = tree.xpath("//*[local-name()='identification']")[0]
            child_names = [etree.QName(node).localname for node in identification]
            self.assertLess(child_names.index("creator"), child_names.index("encoding"))
            schema = _check_schema(tree)
            self.assertTrue(schema["checked"], schema)
            self.assertTrue(schema["valid"], schema)


if __name__ == "__main__":
    unittest.main()
