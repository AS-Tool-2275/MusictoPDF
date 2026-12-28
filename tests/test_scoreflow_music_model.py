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


    def test_parses_key_time_and_clef_attributes_without_losing_source(self):
        score = parse_musicxml(_score("""
          <attributes>
            <divisions>4</divisions>
            <key><fifths>-2</fifths><mode>minor</mode></key>
            <time symbol="common"><beats>3</beats><beats>2</beats>
              <beat-type>8</beat-type><beat-type>8</beat-type></time>
            <staves>2</staves>
            <clef number="1"><sign>G</sign><line>2</line></clef>
            <clef number="2"><sign>F</sign><line>4</line><clef-octave-change>-1</clef-octave-change></clef>
          </attributes>
        """))
        event = score.parts[0].measures[0].events[0]
        attrs = event.attributes
        self.assertEqual(attrs.divisions, "4")
        self.assertEqual((attrs.keys[0].fifths, attrs.keys[0].mode), ("-2", "minor"))
        self.assertEqual(attrs.times[0].beats, ("3", "2"))
        self.assertEqual(attrs.times[0].beat_types, ("8", "8"))
        self.assertEqual(attrs.times[0].symbol, "common")
        self.assertEqual((attrs.clefs[0].sign, attrs.clefs[0].line), ("G", "2"))
        self.assertEqual(attrs.clefs[1].octave_change, "-1")
        self.assertIn("<attributes>", attrs.source_xml)

    def test_parses_direction_words_dynamics_tempo_and_offset(self):
        score = parse_musicxml(_score("""
          <direction placement="above">
            <direction-type><words>dolce</words><dynamics><p/><dim/></dynamics></direction-type>
            <offset>2</offset><sound tempo="72"/>
          </direction>
        """))
        direction = score.parts[0].measures[0].events[0].direction
        self.assertEqual(direction.words, ("dolce",))
        self.assertEqual(direction.dynamics, ("p", "dim"))
        self.assertEqual(direction.tempo, "72")
        self.assertEqual(direction.offset, "2")
        self.assertEqual(direction.placement, "above")
        self.assertIn("<sound", direction.source_xml)

    def test_keeps_multiple_attributes_and_direction_events_in_original_order(self):
        score = parse_musicxml(_score("""
          <attributes><divisions>2</divisions></attributes>
          <direction><direction-type><words>rit.</words></direction-type></direction>
          <attributes><key><fifths>1</fifths></key></attributes>
        """))
        events = score.parts[0].measures[0].events
        self.assertEqual([event.kind for event in events],
                         ["attributes", "direction", "attributes"])
        self.assertEqual(events[0].attributes.divisions, "2")
        self.assertEqual(events[1].direction.words, ("rit.",))
        self.assertEqual(events[2].attributes.keys[0].fifths, "1")

    def test_parses_sound_and_printed_accidentals_separately_with_tuplet_and_notations(self):
        score = parse_musicxml(_score("""
          <note attack="-1" time-only="1,3">
            <pitch><step>C</step><alter>1</alter><octave>4</octave></pitch>
            <duration>1</duration>
            <tie type="start" time-only="2"/>
            <instrument id="P1-I1"/>
            <voice>1</voice>
            <accidental cautionary="yes" parentheses="yes" bracket="yes">sharp</accidental>
            <time-modification>
              <actual-notes>3</actual-notes><normal-notes>2</normal-notes>
              <normal-type>eighth</normal-type><normal-dot/>
            </time-modification>
            <notations>
              <tied type="start" number="1"/>
              <slur type="start" number="2" placement="below"/>
              <tuplet type="start" number="1" bracket="yes"/>
              <articulations><staccato/></articulations>
            </notations>
            <lyric number="1" time-only="1,3"><syllabic>single</syllabic><text>la</text><extend type="start"/></lyric>
          </note>
        """))
        note = score.parts[0].measures[0].events[0].note

        # Pitch alteration is sound semantics; accidental is the printed glyph.
        self.assertEqual((note.pitch.step, note.pitch.alter), ("C", "1"))
        self.assertEqual(note.accidental.value, "sharp")
        self.assertIn(("cautionary", "yes"), note.accidental.attributes)
        self.assertIn(("parentheses", "yes"), note.accidental.attributes)

        self.assertEqual(note.time_modification.actual_notes, "3")
        self.assertEqual(note.time_modification.normal_notes, "2")
        self.assertEqual(note.time_modification.normal_type, "eighth")
        self.assertEqual(note.time_modification.normal_dots, 1)

        # Playback tie and engraved tied/slur/tuplet markings remain distinct.
        self.assertEqual(note.ties, ("start",))
        self.assertEqual(note.tie_details[0].tie_type, "start")
        self.assertEqual(note.tie_details[0].time_only, "2")
        kinds = [item.kind for item in note.notations]
        self.assertEqual(kinds, ["tied", "slur", "tuplet", "articulations"])
        self.assertEqual(note.notations[1].attributes, (("number", "2"), ("placement", "below"), ("type", "start")))
        self.assertEqual(note.notations[3].children[0].kind, "staccato")

        self.assertEqual(note.instrument_ids, ("P1-I1",))
        self.assertEqual((note.attack, note.release, note.time_only), ("-1", None, "1,3"))
        self.assertEqual(note.lyrics[0].extend_type, "start")
        self.assertEqual(note.lyrics[0].time_only, "1,3")
        self.assertIn(("type", "start"), note.lyrics[0].extend_attributes)

    def test_parses_unpitched_notes_without_inventing_pitch(self):
        score = parse_musicxml(_score("""
          <note>
            <unpitched><display-step>F</display-step><display-octave>5</display-octave></unpitched>
            <duration>1</duration><voice>2</voice><staff>2</staff>
          </note>
        """))
        note = score.parts[0].measures[0].events[0].note
        self.assertIsNone(note.pitch)
        self.assertEqual(note.unpitched.display_step, "F")
        self.assertEqual(note.unpitched.display_octave, "5")
        self.assertIn("<unpitched>", note.unpitched.source_xml)

    def test_preserves_cursor_movement_for_polyphonic_measure_alignment(self):
        score = parse_musicxml(_score("""
          <note><pitch><step>C</step><octave>4</octave></pitch>
            <duration>4</duration><voice>1</voice><staff>1</staff></note>
          <backup><duration>4</duration></backup>
          <note><pitch><step>E</step><octave>3</octave></pitch>
            <duration>2</duration><voice>2</voice><staff>2</staff></note>
          <forward><duration>2</duration><voice>2</voice><staff>2</staff></forward>
        """))
        events = score.parts[0].measures[0].events
        self.assertEqual([event.kind for event in events], ["note", "backup", "note", "forward"])
        self.assertEqual(events[1].cursor_movement.kind, "backup")
        self.assertEqual(events[1].cursor_movement.duration, "4")
        self.assertIsNone(events[1].cursor_movement.voice)
        self.assertEqual(events[3].cursor_movement.duration, "2")
        self.assertEqual(events[3].cursor_movement.voice, "2")
        self.assertEqual(events[3].cursor_movement.staff, "2")

    def test_parses_transposition_and_nonstandard_key_signature_details(self):
        score = parse_musicxml(_score("<note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>", extra="""
          <attributes>
            <key number="1"><cancel location="left">2</cancel>
              <key-step>F</key-step><key-alter>0.5</key-alter>
              <key-accidental>quarter-sharp</key-accidental><key-octave number="1">5</key-octave>
            </key>
            <transpose number="1"><diatonic>-1</diatonic><chromatic>-2</chromatic>
              <octave-change>-1</octave-change><double/></transpose>
          </attributes>
        """))
        attrs = score.parts[0].measures[0].events[0].attributes
        key = attrs.keys[0]
        self.assertEqual(key.number, "1")
        self.assertEqual(key.cancel, "2")
        self.assertEqual(key.cancel_location, "left")
        self.assertEqual(key.key_steps, ("F",))
        self.assertEqual(key.key_alters, ("0.5",))
        self.assertEqual(key.key_accidentals, ("quarter-sharp",))
        self.assertEqual(key.key_octaves, (("1", "5"),))
        transposition = attrs.transpositions[0]
        self.assertEqual((transposition.diatonic, transposition.chromatic), ("-1", "-2"))
        self.assertEqual(transposition.octave_change, "-1")
        self.assertTrue(transposition.double)
        self.assertEqual(transposition.number, "1")

    def test_preserves_grace_timing_and_ordered_lyric_elision_content(self):
        score = parse_musicxml(_score("""
          <note dynamics="72" end-dynamics="45" pizzicato="yes">
            <grace slash="yes" steal-time-following="25"/>
            <pitch><step>D</step><octave>5</octave></pitch>
            <voice>1</voice><staff>1</staff>
            <lyric number="1">
              <syllabic>single</syllabic><text>l'</text><elision smufl="lyrics.elision"/>
              <syllabic>single</syllabic><text>amour</text><extend type="start"/>
            </lyric>
          </note>
        """))
        note = score.parts[0].measures[0].events[0].note
        self.assertTrue(note.grace)
        self.assertIsNone(note.duration)
        self.assertEqual(note.grace_data.slash, "yes")
        self.assertEqual(note.grace_data.steal_time_following, "25")
        self.assertEqual((note.dynamics, note.end_dynamics, note.pizzicato), ("72", "45", "yes"))
        lyric = note.lyrics[0]
        self.assertEqual(lyric.syllabics, ("single", "single"))
        self.assertEqual(
            [item.kind for item in lyric.elements],
            ["syllabic", "text", "elision", "syllabic", "text", "extend"],
        )
        self.assertEqual(lyric.elements[2].attributes, (("smufl", "lyrics.elision"),))

    def test_preserves_multiple_ordered_notations_containers(self):
        score = parse_musicxml(_score("""
          <note>
            <pitch><step>G</step><octave>4</octave></pitch>
            <duration>1</duration><voice>1</voice>
            <notations><slur type="start" number="1"/></notations>
            <notations print-object="no"><articulations><staccato/></articulations>
              <ornaments><trill-mark/></ornaments></notations>
          </note>
        """))
        note = score.parts[0].measures[0].events[0].note
        self.assertEqual(len(note.notation_groups), 2)
        self.assertEqual(note.notation_groups[0].elements[0].kind, "slur")
        self.assertEqual(
            note.notation_groups[1].attributes,
            (("print-object", "no"),),
        )
        self.assertEqual(
            [item.kind for item in note.notation_groups[1].elements],
            ["articulations", "ornaments"],
        )
        self.assertEqual(
            [item.kind for item in note.notations],
            ["slur", "articulations", "ornaments"],
        )

    def test_parses_measure_rest_and_notehead_style_without_losing_legacy_flags(self):
        score = parse_musicxml(_score("""
          <note>
            <rest measure="yes"><display-step>G</display-step><display-octave>4</display-octave></rest>
            <duration>4</duration><voice>1</voice><type>whole</type>
            <notehead parentheses="yes" color="#123456">diamond</notehead>
          </note>
        """))
        note = score.parts[0].measures[0].events[0].note
        self.assertTrue(note.is_rest)
        self.assertTrue(note.rest_data.measure)
        self.assertEqual(note.rest_data.display_step, "G")
        self.assertEqual(note.rest_data.display_octave, "4")
        self.assertIn(("measure", "yes"), note.rest_data.attributes)
        self.assertEqual(note.notehead.value, "diamond")
        self.assertIn(("parentheses", "yes"), note.notehead.attributes)
        self.assertIn(("color", "#123456"), note.notehead.attributes)

    def test_preserves_harmony_display_symbol_and_full_chord_components(self):
        score = parse_musicxml(_score("""
          <harmony placement="above" print-object="no">
            <root><root-step>D</root-step></root>
            <kind text="Dm">minor</kind>
            <inversion>0</inversion>
            <degree><degree-value>7</degree-value><degree-alter>0</degree-alter><degree-type>add</degree-type></degree>
            <offset>2</offset><staff>1</staff>
          </harmony>
        """))
        harmony = score.parts[0].measures[0].events[0].harmony
        self.assertEqual((harmony.root_step, harmony.kind, harmony.kind_text), ("D", "minor", "Dm"))
        self.assertIn(("text", "Dm"), harmony.kind_attributes)
        self.assertEqual((harmony.inversion, harmony.offset, harmony.staff), ("0", "2", "1"))
        self.assertEqual((harmony.placement, harmony.print_object), ("above", "no"))
        self.assertEqual([item.kind for item in harmony.components],
                         ["root", "kind", "inversion", "degree", "offset", "staff"])
        self.assertEqual(harmony.components[3].children[0].kind, "degree-value")

    def test_preserves_direction_word_typography_voice_staff_and_dynamic_attributes(self):
        score = parse_musicxml(_score("""
          <direction placement="above">
            <direction-type>
              <words font-family="Noto Sans" font-size="18" default-y="60" font-weight="bold">Dm</words>
              <dynamics><f/><other-dynamics font-size="12">subito</other-dynamics></dynamics>
            </direction-type>
            <offset>3</offset><voice>1</voice><staff>1</staff>
            <sound tempo="96" dynamics="72"/>
          </direction>
        """))
        direction = score.parts[0].measures[0].events[0].direction
        self.assertEqual(direction.words, ("Dm",))
        self.assertEqual(direction.dynamics, ("f", "other-dynamics"))
        self.assertEqual((direction.tempo, direction.offset, direction.placement), ("96", "3", "above"))
        self.assertEqual((direction.voice, direction.staff), ("1", "1"))
        word = direction.direction_types[0].children[0]
        self.assertEqual(word.text, "Dm")
        self.assertIn(("font-size", "18"), word.attributes)
        self.assertEqual(word.attributes[-1], ("font-weight", "bold"))
        self.assertIn(("dynamics", "72"), direction.sound_attributes)

    def test_preserves_unknown_attributes_and_time_children_as_structured_xml(self):
        score = parse_musicxml(_score("""
          <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration>
          </note>
        """, extra="""
          <attributes>
            <divisions>2</divisions>
            <time number="2" symbol="cut">
              <beats>2</beats><beat-type>2</beat-type>
            </time>
            <staff-details number="2"><staff-lines>1</staff-lines></staff-details>
            <measure-style><multiple-rest>4</multiple-rest></measure-style>
          </attributes>
        """))
        attrs = score.parts[0].measures[0].events[0].attributes
        self.assertEqual(attrs.times[0].number, "2")
        self.assertEqual(attrs.times[0].symbol, "cut")
        self.assertEqual([item.kind for item in attrs.components],
                         ["divisions", "time", "staff-details", "measure-style"])
        self.assertEqual(attrs.components[2].children[0].kind, "staff-lines")
        self.assertEqual(attrs.components[3].children[0].text, "4")



    def test_preserves_comments_and_processing_instructions_without_misreading_them(self):
        score = parse_musicxml("""<?xml version="1.0"?>
          <score-partwise version="4.0">
            <work><work-title>Comment-safe score</work-title></work>
            <!-- Editorial header comment -->
            <?score-editor source="test"?>
            <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
            <part id="P1"><measure number="1">
              <!-- Measure annotation, not a musical event -->
              <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration></note>
              <!-- Preserve the comment in measure order -->
              <?score-editor note="next"?>
              <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration></note>
            </measure></part>
          </score-partwise>""")
        measure = score.parts[0].measures[0]
        self.assertEqual(
            [event.kind for event in measure.events],
            ["#comment", "note", "#comment", "#processing-instruction", "note"],
        )
        self.assertIn("Measure annotation", measure.events[0].source_xml)
        self.assertIn("Preserve the comment", measure.events[2].source_xml)
        self.assertIn("score-editor", measure.events[3].source_xml)
        self.assertEqual(sum(event.note is not None for event in measure.events), 2)
        self.assertIn("Editorial header comment", score.source_xml)

if __name__ == "__main__":
    unittest.main()
