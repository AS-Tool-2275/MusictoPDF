import unittest
from io import BytesIO
from zipfile import ZipFile

from scoreflow_music_model import parse_musicxml


def _score(body, extra=""):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
    <score-partwise version="4.0">
      <work><work-title>Test hymn</work-title></work>
      <identification><creator type="composer">Composer</creator></identification>
      <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
      <part id="P1"><measure number="1">{extra}{body}</measure></part>
    </score-partwise>"""


class TestScoreFlowMusicModel(unittest.TestCase):
    def test_parses_note_rhythm_pitch_lyrics_beams_and_ties(self):
        xml = _score("""
          <note><pitch><step>C</step><alter>1</alter><octave>4</octave></pitch>
            <duration>1</duration><voice>1</voice><staff>1</staff><type>16th</type>
            <beam number="1">begin</beam><beam number="2">begin</beam>
            <tie type="start"/><lyric number="1"><syllabic>begin</syllabic><text>Ánh</text></lyric>
          </note>""")
        score = parse_musicxml(xml)
        note = score.parts[0].measures[0].events[0].note
        self.assertEqual(score.title, "Test hymn")
        self.assertEqual(score.composer, "Composer")
        self.assertEqual(score.parts[0].name, "Voice")
        self.assertEqual((note.pitch.step, note.pitch.alter, note.pitch.octave), ("C", "1", 4))
        self.assertEqual((note.duration, note.note_type), ("1", "16th"))
        self.assertEqual(note.beams, (("1", "begin"), ("2", "begin")))
        self.assertEqual(note.ties, ("start",))
        self.assertEqual(note.lyrics[0].text, "Ánh")
        self.assertIn("<pitch>", note.source_xml)

    def test_preserves_rests_chord_members_and_unknown_ordered_children(self):
        score = parse_musicxml(_score("""
          <note><rest/><duration>2</duration><voice>1</voice><type>quarter</type></note>
          <note><chord/><pitch><step>E</step><octave>4</octave></pitch>
            <duration>2</duration><voice>1</voice><type>quarter</type></note>
          <direction><direction-type><words>rit.</words></direction-type></direction>
        """))
        events = score.parts[0].measures[0].events
        self.assertEqual([event.kind for event in events], ["note", "note", "direction"])
        self.assertTrue(events[0].note.is_rest)
        self.assertTrue(events[1].note.chord_member)
        self.assertIn("rit.", events[2].source_xml)

    def test_parses_harmony_root_and_bass(self):
        score = parse_musicxml(_score("""
          <harmony><root><root-step>C</root-step><root-alter>1</root-alter></root>
            <kind>major</kind><bass><bass-step>G</bass-step></bass></harmony>
        """))
        harmony = score.parts[0].measures[0].events[0].harmony
        self.assertEqual(harmony.root_step, "C")
        self.assertEqual(harmony.root_alter, "1")
        self.assertEqual(harmony.kind, "major")
        self.assertEqual(harmony.bass_step, "G")


    def test_parses_compressed_mxl_from_container_manifest(self):
        xml = _score("<note><rest/><duration>1</duration><type>quarter</type></note>")
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("META-INF/container.xml", """<?xml version="1.0"?>
              <container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
                <rootfiles><rootfile full-path="scores/main.musicxml"
                  media-type="application/vnd.recordare.musicxml+xml"/></rootfiles>
              </container>""")
            archive.writestr("scores/main.musicxml", xml)
        score = parse_musicxml(buffer.getvalue())
        self.assertEqual(score.title, "Test hymn")
        self.assertTrue(score.parts[0].measures[0].events[0].note.is_rest)

    def test_rejects_unsafe_mxl_rootfile_path(self):
        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            archive.writestr("META-INF/container.xml", """<container>
              <rootfiles><rootfile full-path="../outside.musicxml"/></rootfiles>
              </container>""")
            archive.writestr("../outside.musicxml", _score("<note><rest/></note>"))
        with self.assertRaisesRegex(ValueError, "unsafe"):
            parse_musicxml(buffer.getvalue())

    def test_rejects_timewise_instead_of_silently_misreading_it(self):
        with self.assertRaisesRegex(ValueError, "score-partwise"):
            parse_musicxml("<score-timewise/>")

    def test_rejects_malformed_pitch_instead_of_guessing_octave(self):
        xml = _score("<note><pitch><step>C</step></pitch><duration>1</duration></note>")
        with self.assertRaisesRegex(ValueError, "step and octave"):
            parse_musicxml(xml)


if __name__ == "__main__":
    unittest.main()
