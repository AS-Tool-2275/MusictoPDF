from scoreflow_music_model import parse_musicxml


def _score(body, extra=""):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
    <score-partwise version="4.0">
      <work><work-title>Test hymn</work-title></work>
      <identification><creator type="composer">Composer</creator></identification>
      <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
      <part id="P1"><measure number="1">{extra}{body}</measure></part>
    </score-partwise>"""


def test_parses_note_rhythm_pitch_lyrics_beams_and_ties_without_losing_xml():
    xml = _score("""
      <note><pitch><step>C</step><alter>1</alter><octave>4</octave></pitch>
        <duration>1</duration><voice>1</voice><staff>1</staff><type>16th</type>
        <beam number="1">begin</beam><beam number="2">begin</beam>
        <tie type="start"/><lyric number="1"><syllabic>begin</syllabic><text>Ánh</text></lyric>
      </note>""")
    score = parse_musicxml(xml)
    note = score.parts[0].measures[0].events[0].note
    assert score.title == "Test hymn"
    assert score.composer == "Composer"
    assert score.parts[0].name == "Voice"
    assert note.pitch.step == "C" and note.pitch.alter == "1" and note.pitch.octave == 4
    assert note.duration == "1" and note.note_type == "16th"
    assert note.beams == (("1", "begin"), ("2", "begin"))
    assert note.ties == ("start",)
    assert note.lyrics[0].text == "Ánh"
    assert "<pitch>" in note.source_xml


def test_preserves_rests_chord_members_and_unknown_ordered_measure_children():
    score = parse_musicxml(_score("""
      <note><rest/><duration>2</duration><voice>1</voice><type>quarter</type></note>
      <note><chord/><pitch><step>E</step><octave>4</octave></pitch>
        <duration>2</duration><voice>1</voice><type>quarter</type></note>
      <direction><direction-type><words>rit.</words></direction-type></direction>
    """))
    events = score.parts[0].measures[0].events
    assert [event.kind for event in events] == ["note", "note", "direction"]
    assert events[0].note.is_rest is True
    assert events[1].note.chord_member is True
    assert "rit." in events[2].source_xml


def test_parses_harmony_root_and_bass():
    score = parse_musicxml(_score("""
      <harmony><root><root-step>C</root-step><root-alter>1</root-alter></root>
        <kind>major</kind><bass><bass-step>G</bass-step></bass></harmony>
    """))
    harmony = score.parts[0].measures[0].events[0].harmony
    assert harmony.root_step == "C"
    assert harmony.root_alter == "1"
    assert harmony.kind == "major"
    assert harmony.bass_step == "G"


def test_rejects_timewise_instead_of_silently_misreading_it():
    try:
        parse_musicxml("<score-timewise/>")
    except ValueError as exc:
        assert "score-partwise" in str(exc)
    else:
        raise AssertionError("score-timewise must be rejected explicitly")


def test_rejects_malformed_pitch_instead_of_guessing_octave():
    xml = _score("<note><pitch><step>C</step></pitch><duration>1</duration></note>")
    try:
        parse_musicxml(xml)
    except ValueError as exc:
        assert "step and octave" in str(exc)
    else:
        raise AssertionError("incomplete pitch must not be accepted")
