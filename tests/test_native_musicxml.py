"""MusicXML canonical interchange tests.

Fixtures stay deliberately within the supported one-part semantic subset.
Unsupported features must fail explicitly rather than being silently dropped.
"""
from __future__ import annotations

import unittest
from fractions import Fraction
import xml.etree.ElementTree as ET

from scoreflow.domain.models import (
    Accidental,
    BarlineStyle,
    BeamGroup,
    ChordSymbol,
    Clef,
    ClefSign,
    Duration,
    EndingMark,
    EndingType,
    KeySignature,
    LyricSpan,
    LyricSyllable,
    Measure,
    NoteEvent,
    Pitch,
    ScoreDocument,
    Slur,
    TimeSignature,
    TupletGroup,
)
from scoreflow.domain.musicxml import (
    MusicXMLCodecError,
    UnsupportedMusicXMLFeature,
    export_musicxml,
    import_musicxml,
)
from scoreflow.domain.serialization import score_from_dict
from scoreflow.domain.validation import validate_score


FEATURED_SCORE = """<?xml version="1.0" encoding="UTF-8"?>
<score-partwise version="4.0">
  <work><work-title>Thử nghiệm liên khúc</work-title></work>
  <identification>
    <creator type="composer">Người soạn</creator>
    <miscellaneous>
      <miscellaneous-field name="source-sha256">aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa</miscellaneous-field>
      <miscellaneous-field name="source-uri">source.pdf</miscellaneous-field>
      <miscellaneous-field name="metadata:language">vi</miscellaneous-field>
    </miscellaneous>
  </identification>
  <part-list><score-part id="P1"><part-name>Choir</part-name></score-part></part-list>
  <part id="P1">
    <measure number="0" implicit="yes">
      <attributes>
        <divisions>3</divisions>
        <key><fifths>2</fifths><mode>major</mode></key>
        <time symbol="6/8"><beats>6</beats><beat-type>8</beat-type></time>
        <clef number="1"><sign>G</sign><line>2</line></clef>
      </attributes>
      <barline location="left">
        <bar-style>regular</bar-style><repeat direction="forward"/>
      </barline>
      <harmony><kind text="Cadd9">other</kind></harmony>
      <note>
        <pitch><step>C</step><alter>0.5</alter><octave>4</octave></pitch>
        <duration>1</duration><tie type="start"/>
        <voice>1</voice><type>eighth</type><time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>
        <staff>1</staff><beam number="1">begin</beam>
        <notations>
          <tied type="start"/><slur type="start" number="1"/><tuplet type="start" number="1"/>
          <articulations><staccato/></articulations>
        </notations>
        <lyric number="1"><syllabic>single</syllabic><text>la</text><extend type="start"/></lyric>
      </note>
      <note>
        <pitch><step>C</step><alter>0.5</alter><octave>4</octave></pitch>
        <duration>1</duration><tie type="stop"/>
        <voice>1</voice><type>eighth</type><time-modification><actual-notes>3</actual-notes><normal-notes>2</normal-notes></time-modification>
        <staff>1</staff><beam number="1">end</beam>
        <notations><tied type="stop"/><slur type="stop" number="1"/><tuplet type="stop" number="1"/></notations>
        <lyric number="1"><extend type="stop"/></lyric>
      </note>
    </measure>
    <measure number="1">
      <note>
        <pitch><step>D</step><octave>4</octave></pitch>
        <duration>3</duration><voice>1</voice><type>quarter</type><staff>1</staff>
      </note>
      <barline location="right">
        <bar-style>light-heavy</bar-style>
        <ending number="1" type="start"/>
        <repeat direction="backward" times="2"/>
      </barline>
    </measure>
  </part>
</score-partwise>
""".encode("utf-8")


class MusicXMLCodecTests(unittest.TestCase):
    def test_import_retains_core_music_and_provenance_semantics(self):
        score = import_musicxml(FEATURED_SCORE)
        self.assertEqual(score.title, "Thử nghiệm liên khúc")
        self.assertEqual(score.composer, "Người soạn")
        self.assertEqual(score.part_name, "Choir")
        self.assertEqual(score.source_uri, "source.pdf")
        self.assertEqual(score.metadata["language"], "vi")
        self.assertEqual(score.measures[0].time_signature, TimeSignature(6, 8, "6/8"))
        self.assertEqual(score.measures[0].key_signature, KeySignature(2, "major"))
        self.assertTrue(score.measures[0].implicit)
        self.assertTrue(score.measures[0].repeat_forward)
        self.assertTrue(score.measures[1].repeat_backward)
        self.assertEqual(score.measures[1].repeat_times, 2)
        self.assertEqual(score.measures[1].endings[0], EndingMark("1", EndingType.START, "right"))
        self.assertEqual(score.measures[0].events[0].pitch.alter.numerator, 1)
        self.assertEqual(score.measures[0].events[0].pitch.alter.denominator, 2)
        self.assertEqual(score.measures[0].events[0].duration.quarter_units.denominator, 3)
        self.assertEqual(score.measures[0].beams[0].states, ("begin", "end"))
        self.assertEqual(score.measures[0].tuplets[0].actual_notes, 3)
        self.assertEqual(score.measures[0].chords[0].text, "Cadd9")
        self.assertEqual(score.measures[0].events[0].articulations, ("staccato",))
        self.assertEqual(len(score.lyric_spans), 1)
        self.assertEqual(score.lyric_spans[0].event_ids, ("m1-e1", "m1-e2"))
        self.assertEqual(len(score.slurs), 1)
        self.assertEqual(validate_score(score).status, "PASS")

    def test_import_export_import_round_trip_preserves_canonical_music(self):
        first = import_musicxml(FEATURED_SCORE)
        encoded = export_musicxml(first)
        root = ET.fromstring(encoded)
        self.assertEqual(root.tag, "score-partwise")
        second = import_musicxml(encoded)
        self.assertEqual(second.to_dict(), first.to_dict())

    def test_voice_backup_forward_and_chord_onsets_are_exact(self):
        xml = """<score-partwise version="4.0">
          <part-list><score-part id="P1"><part-name>Part</part-name></score-part></part-list>
          <part id="P1"><measure number="1">
            <attributes><divisions>2</divisions></attributes>
            <note><pitch><step>C</step><octave>4</octave></pitch><duration>2</duration><voice>1</voice><staff>1</staff></note>
            <note><chord/><pitch><step>E</step><octave>4</octave></pitch><duration>2</duration><voice>1</voice><staff>1</staff></note>
            <backup><duration>2</duration></backup>
            <note><pitch><step>G</step><octave>3</octave></pitch><duration>1</duration><voice>2</voice><staff>2</staff></note>
            <note><pitch><step>A</step><octave>3</octave></pitch><duration>1</duration><voice>2</voice><staff>2</staff></note>
          </measure></part></score-partwise>"""
        score = import_musicxml(xml)
        events = score.measures[0].events
        self.assertEqual([event.onset for event in events], [0, 0, 0, 1/2])
        self.assertTrue(events[1].chord_tone)
        restored = import_musicxml(export_musicxml(score))
        self.assertEqual(
            [(e.onset, e.voice, e.staff, e.pitch.step) for e in restored.measures[0].events],
            [(e.onset, e.voice, e.staff, e.pitch.step) for e in events],
        )

    def test_score_json_round_trip_preserves_musicxml_fields(self):
        score = import_musicxml(FEATURED_SCORE)
        self.assertEqual(score_from_dict(score.to_dict()).to_dict(), score.to_dict())

    def test_export_round_trip_from_canonical_model(self):
        n1 = NoteEvent(
            "n1", Duration(1), Pitch("C", 4), voice="1", staff=1, tie_start=True,
            lyrics=(LyricSyllable("xin", 1),), accidental=Accidental.NATURAL,
            onset=0, notated_type="quarter", dots=1,
        )
        n2 = NoteEvent(
            "n2", Duration(1), Pitch("C", 4), voice="1", staff=1, tie_stop=True,
            onset=1, notated_type="quarter",
        )
        measure = Measure(
            "bar1", "1", (n1, n2), time_signature=TimeSignature(4, 4),
            key_signature=KeySignature(-1, "minor"),
            beams=(BeamGroup("beam1", ("n1", "n2"), 1, ("begin", "end")),),
            chords=(ChordSymbol("chord1", "Fm", "n1"),),
            repeat_forward=True, repeat_backward=True, repeat_times=2,
            endings=(EndingMark("1", EndingType.START, "right"),),
        )
        score = ScoreDocument(
            "Canonical", composer="Composer", part_id="P2", part_name="Tenor",
            source_uri="input.png", metadata={"origin": "scan"},
            measures=(measure,), clefs={1: Clef(ClefSign.G, 2)},
            slurs=(Slur("sl1", "n1", "n2"),),
        )
        restored = import_musicxml(export_musicxml(score))
        self.assertEqual(restored.title, score.title)
        self.assertEqual(restored.composer, score.composer)
        self.assertEqual(restored.part_id, score.part_id)
        self.assertEqual(restored.part_name, score.part_name)
        self.assertEqual(restored.source_uri, score.source_uri)
        self.assertEqual(dict(restored.metadata), dict(score.metadata))
        self.assertEqual(restored.measures[0].repeat_times, 2)
        self.assertEqual(restored.measures[0].key_signature, score.measures[0].key_signature)
        self.assertEqual(restored.measures[0].time_signature, score.measures[0].time_signature)
        self.assertEqual(restored.slurs[0].start_event_id, "m1-e1")

    def test_unsupported_multiple_parts_and_grace_notes_fail_closed(self):
        multi = """<score-partwise version="4.0"><part-list>
          <score-part id="P1"><part-name>A</part-name></score-part>
          <score-part id="P2"><part-name>B</part-name></score-part>
          </part-list><part id="P1"><measure number="1"/></part>
          <part id="P2"><measure number="1"/></part></score-partwise>"""
        with self.assertRaises(UnsupportedMusicXMLFeature):
            import_musicxml(multi)
        grace = """<score-partwise version="4.0"><part-list><score-part id="P1"><part-name>A</part-name></score-part></part-list>
          <part id="P1"><measure number="1"><note><grace/><pitch><step>C</step><octave>4</octave></pitch></note></measure></part></score-partwise>"""
        with self.assertRaises(UnsupportedMusicXMLFeature):
            import_musicxml(grace)

    def test_invalid_xml_and_invalid_onsets_are_rejected(self):
        with self.assertRaises(MusicXMLCodecError):
            import_musicxml(b"<score-partwise>")
        with self.assertRaises(ValueError):
            NoteEvent("bad", Duration(1), Pitch("C", 4), onset=-1)

    def test_export_rejects_unanchored_layout_lyrics_without_losing_them(self):
        from scoreflow.domain.models import VerseTextLine, StaffSystem
        note = NoteEvent("n1", Duration(1), Pitch("C", 4))
        score = ScoreDocument(
            "Text", measures=(Measure("m1", "1", (note,)),),
            systems=(StaffSystem("s1", ("m1",), 1, 0),),
            verse_lines=(VerseTextLine(1, "s1", "Lời ca", 0),),
        )
        with self.assertRaises(UnsupportedMusicXMLFeature):
            export_musicxml(score)

    def test_full_measure_rest_is_preserved_by_musicxml_round_trip(self):
        xml = """<score-partwise version="4.0">
          <part-list><score-part id="P1"><part-name>Choir</part-name></score-part></part-list>
          <part id="P1"><measure number="1">
            <attributes><divisions>1</divisions><time><beats>4</beats><beat-type>4</beat-type></time></attributes>
            <note><rest measure="yes"/><duration>4</duration><voice>1</voice><staff>1</staff></note>
          </measure></part></score-partwise>"""
        score = import_musicxml(xml)
        rest = score.measures[0].events[0]
        self.assertTrue(rest.is_rest)
        self.assertTrue(rest.measure_rest)
        restored = import_musicxml(export_musicxml(score))
        self.assertTrue(restored.measures[0].events[0].measure_rest)

    def test_export_and_import_rejects_loss_of_unsupported_pitch_alter(self):
        score = ScoreDocument(
            "Rational pitch",
            measures=(Measure("m1", "1", (
                NoteEvent("n1", Duration(1), Pitch("C", 4, Fraction(1, 3))),
            )),),
        )
        with self.assertRaises(UnsupportedMusicXMLFeature):
            export_musicxml(score)

    def test_unmodeled_score_layout_and_note_overrides_fail_closed(self):
        prefix = """<score-partwise version="4.0">
          <part-list><score-part id="P1"><part-name>A</part-name></score-part></part-list>
          <part id="P1"><measure number="1">"""
        suffix = """</measure></part></score-partwise>"""
        mapped = import_musicxml(prefix + "<print new-system=\"yes\"/>" + suffix)
        self.assertEqual(len(mapped.systems), 1)
        self.assertEqual(mapped.systems[0].measure_ids, ("m1",))
        with self.assertRaises(UnsupportedMusicXMLFeature):
            import_musicxml(
                prefix + "<print new-system=\"yes\"><system-layout/></print>" + suffix
            )
        with self.assertRaises(UnsupportedMusicXMLFeature):
            import_musicxml(prefix + "<note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><stem>up</stem></note>" + suffix)
        with self.assertRaises(UnsupportedMusicXMLFeature):
            import_musicxml("""<score-partwise version="4.0"><defaults/>
              <part-list><score-part id="P1"><part-name>A</part-name></score-part></part-list>
              <part id="P1"><measure number="1"><note><rest/><duration>1</duration></note></measure></part>
              </score-partwise>""")

    def test_unmodeled_musicxml_attribute_and_lyric_metadata_fail_closed(self):
        with self.assertRaises(UnsupportedMusicXMLFeature):
            import_musicxml("""<score-partwise version="4.0">
              <part-list><score-part id="P1"><part-name>A</part-name></score-part></part-list>
              <part id="P1"><measure number="1"><attributes><staves>2</staves></attributes>
              <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
              </measure></part></score-partwise>""")
        with self.assertRaises(UnsupportedMusicXMLFeature):
            import_musicxml("""<score-partwise version="4.0">
              <part-list><score-part id="P1"><part-name>A</part-name></score-part></part-list>
              <part id="P1"><measure number="1">
              <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><lyric name="chorus"><text>la</text></lyric></note>
              </measure></part></score-partwise>""")
    def test_musicxml_version_must_match_the_declared_v4_profile(self):
        with self.assertRaises(UnsupportedMusicXMLFeature):
            import_musicxml("""<score-partwise version="3.1">
              <part-list><score-part id="P1"><part-name>A</part-name></score-part></part-list>
              <part id="P1"><measure number="1"><note><rest/><duration>1</duration></note></measure></part>
              </score-partwise>""")


if __name__ == "__main__":
    unittest.main()
