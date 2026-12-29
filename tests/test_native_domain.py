import json
import unittest
from fractions import Fraction

from scoreflow.domain.models import (
    Accidental,
    BarlineStyle,
    BeamGroup,
    ChordSymbol,
    Clef,
    ClefSign,
    Duration,
    KeySignature,
    LyricSyllable,
    Measure,
    NoteEvent,
    Pitch,
    ScoreDocument,
    Slur,
    StaffSystem,
    TimeSignature,
    TupletGroup,
    VerseTextLine,
)


class NativeDomainModelTests(unittest.TestCase):
    def test_pitch_and_duration_preserve_exact_values(self):
        pitch = Pitch("F", 4, Fraction(-1, 2))
        duration = Duration(Fraction(1, 3))
        self.assertEqual(pitch.alter, Fraction(-1, 2))
        self.assertEqual(duration.quarter_units, Fraction(1, 3))

    def test_note_requires_pitch_unless_rest(self):
        with self.assertRaises(ValueError):
            NoteEvent("n1", Duration(Fraction(1, 1)))
        rest = NoteEvent("r1", Duration(Fraction(1, 1)), is_rest=True)
        self.assertTrue(rest.is_rest)
        with self.assertRaises(ValueError):
            NoteEvent("r2", Duration(Fraction(1, 1)), is_rest=True, accidental=Accidental.SHARP)

    def test_lyric_verse_and_melisma_are_representable(self):
        lyric = LyricSyllable("thương", verse_number=2, syllabic="single", extender="start")
        self.assertEqual(lyric.verse_number, 2)
        self.assertEqual(lyric.extender, "start")

    def test_score_rejects_duplicate_measure_ids(self):
        measure = Measure("m1", "1", ())
        with self.assertRaises(ValueError):
            ScoreDocument("Test", measures=(measure, measure))

    def test_source_system_and_text_line_keep_explicit_order(self):
        system = StaffSystem("s1", ("m1",), source_page=1, source_order=0)
        line = VerseTextLine(verse_number=1, system_id="s1", text="Lời ca", source_order=0)
        self.assertEqual(system.measure_ids, ("m1",))
        self.assertEqual(line.system_id, system.system_id)

    def test_time_signature_keeps_exact_measure_length(self):
        self.assertEqual(TimeSignature(6, 8).quarter_units, Fraction(3, 1))
        with self.assertRaises(ValueError):
            TimeSignature(4, 3)

    def test_key_signature_and_clef_are_explicit(self):
        self.assertEqual(KeySignature(-3, "minor").fifths, -3)
        self.assertEqual(Clef(ClefSign.G, 2).sign, ClefSign.G)
        with self.assertRaises(ValueError):
            KeySignature(8)

    def test_beam_tuplet_slur_and_chord_relationships_are_validated(self):
        events = (
            NoteEvent("n1", Duration(Fraction(1, 2)), Pitch("C", 4)),
            NoteEvent("n2", Duration(Fraction(1, 2)), Pitch("D", 4)),
            NoteEvent("n3", Duration(Fraction(1, 2)), Pitch("E", 4)),
        )
        measure = Measure(
            "m1", "1", events,
            left_barline=BarlineStyle.NONE,
            beams=(BeamGroup("b1", ("n1", "n2")),),
            tuplets=(TupletGroup("t1", ("n1", "n2", "n3"), 3, 2),),
            slurs=(Slur("s1", "n1", "n3"),),
            chords=(ChordSymbol("c1", "C", "n1"),),
        )
        self.assertEqual(measure.beams[0].event_ids, ("n1", "n2"))
        with self.assertRaises(ValueError):
            Measure("m2", "2", events, beams=(BeamGroup("b2", ("n1", "missing")),))

    def test_score_rejects_dangling_system_and_lyric_references(self):
        measure = Measure("m1", "1", ())
        with self.assertRaises(ValueError):
            ScoreDocument("Test", measures=(measure,),
                          systems=(StaffSystem("s1", ("missing",), 1, 0),))
        with self.assertRaises(ValueError):
            ScoreDocument("Test", measures=(measure,),
                          systems=(StaffSystem("s1", ("m1",), 1, 0),),
                          verse_lines=(VerseTextLine(1, "missing", "Lời", 0),))

    def test_score_metadata_is_immutable_and_serializable(self):
        metadata = {"source": "scan"}
        score = ScoreDocument(
            "Thử nghiệm", measures=(Measure("m1", "1", ()),),
            systems=(StaffSystem("s1", ("m1",), 1, 0),),
            metadata=metadata, source_sha256="a" * 64,
            clefs={1: Clef(ClefSign.G, 2)},
        )
        metadata["source"] = "mutated"
        self.assertEqual(score.metadata["source"], "scan")
        with self.assertRaises(TypeError):
            score.metadata["source"] = "changed"
        encoded = json.dumps(score.to_dict(), ensure_ascii=False, sort_keys=True)
        decoded = json.loads(encoded)
        self.assertEqual(decoded["source_sha256"], "a" * 64)
        self.assertEqual(decoded["clefs"]["1"]["sign"], "G")

    def test_score_rejects_invalid_source_hash(self):
        with self.assertRaises(ValueError):
            ScoreDocument("Test", source_sha256="not-a-hash")

    def test_cross_measure_tie_and_lyric_span_validation(self):
        from scoreflow.domain.models import LyricSpan
        from scoreflow.domain.validation import validate_score
        first = NoteEvent("n1", Duration(Fraction(1, 1)), Pitch("C", 4), tie_start=True)
        second = NoteEvent("n2", Duration(Fraction(1, 1)), Pitch("C", 4), tie_stop=True)
        score = ScoreDocument(
            "Tie test",
            measures=(Measure("m1", "1", (first,)), Measure("m2", "2", (second,))),
            lyric_spans=(LyricSpan("ly1", "a", 1, ("n1", "n2")),),
            slurs=(Slur("sl1", "n1", "n2"),),
        )
        self.assertEqual(validate_score(score).status, "PASS")

    def test_unmatched_tie_is_review_and_pitch_mismatch_is_fail(self):
        from scoreflow.domain.validation import validate_score
        start = NoteEvent("n1", Duration(Fraction(1, 1)), Pitch("C", 4), tie_start=True)
        open_score = ScoreDocument("Open tie", measures=(Measure("m1", "1", (start,)),))
        self.assertEqual(validate_score(open_score).status, "REVIEW")
        stop = NoteEvent("n2", Duration(Fraction(1, 1)), Pitch("D", 4), tie_stop=True)
        score = ScoreDocument("Mismatch", measures=(Measure("m1", "1", (start,)), Measure("m2", "2", (stop,))))
        report = validate_score(score)
        self.assertEqual(report.status, "FAIL")
        self.assertIn("TIE_PITCH_MISMATCH", {issue.code for issue in report.issues})

    def test_lyric_span_cannot_anchor_to_rest(self):
        from scoreflow.domain.models import LyricSpan
        from scoreflow.domain.validation import validate_score
        rest = NoteEvent("r1", Duration(Fraction(1, 1)), is_rest=True)
        score = ScoreDocument("Rest lyric", measures=(Measure("m1", "1", (rest,)),),
                              lyric_spans=(LyricSpan("ly1", "x", 1, ("r1",)),))
        self.assertEqual(validate_score(score).status, "REVIEW")

    def test_score_round_trip_preserves_semantics(self):
        from scoreflow.domain.models import LyricSpan
        from scoreflow.domain.serialization import score_from_dict
        original = ScoreDocument(
            "Round trip", composer="Composer",
            measures=(
                Measure("m1", "1", (
                    NoteEvent("n1", Duration(Fraction(1, 3)), Pitch("F", 4, Fraction(-1, 2)),
                              tie_start=True, lyrics=(LyricSyllable("a", 1),)),
                ), time_signature=TimeSignature(3, 8), key_signature=KeySignature(-2, "minor"),
                  beams=(), chords=(ChordSymbol("c1", "Dm", "n1"),)),
                Measure("m2", "2", (
                    NoteEvent("n2", Duration(Fraction(1, 3)), Pitch("F", 4, Fraction(-1, 2)),
                              tie_stop=True),
                )),
            ),
            systems=(StaffSystem("s1", ("m1", "m2"), 1, 0, 1),),
            clefs={1: Clef(ClefSign.G, 2)},
            lyric_spans=(LyricSpan("ly1", "a", 1, ("n1", "n2")),),
            slurs=(Slur("sl1", "n1", "n2"),),
            source_sha256="b" * 64,
        )
        restored = score_from_dict(original.to_dict())
        self.assertEqual(restored.to_dict(), original.to_dict())

    def test_global_event_identity_and_system_membership_are_unique(self):
        duplicate = NoteEvent("same", Duration(1), Pitch("C", 4))
        with self.assertRaises(ValueError):
            ScoreDocument(
                "Duplicate event",
                measures=(Measure("m1", "1", (duplicate,)), Measure("m2", "2", (duplicate,))),
            )
        with self.assertRaises(ValueError):
            ScoreDocument(
                "Repeated measure",
                measures=(Measure("m1", "1", ()),),
                systems=(StaffSystem("s1", ("m1",), 1, 0), StaffSystem("s2", ("m1",), 1, 1)),
            )

    def test_beam_and_tuplet_relations_must_stay_in_one_voice_and_source_order(self):
        events = (
            NoteEvent("n1", Duration(Fraction(1, 2)), Pitch("C", 4), voice="1"),
            NoteEvent("n2", Duration(Fraction(1, 2)), Pitch("D", 4), voice="2"),
        )
        with self.assertRaises(ValueError):
            Measure("m1", "1", events, beams=(BeamGroup("b1", ("n1", "n2")),))
        with self.assertRaises(ValueError):
            Measure(
                "m2", "2", events,
                tuplets=(TupletGroup("t1", ("n2", "n1"), 3, 2),),
            )

    def test_single_event_beam_is_only_valid_as_hook(self):
        with self.assertRaises(ValueError):
            BeamGroup("bad", ("n1",))
        hook = BeamGroup("hook", ("n1",), 1, ("forward hook",))
        self.assertEqual(hook.states, ("forward hook",))


    def test_lyric_span_requires_one_voice_lane_and_musical_order(self):
        from scoreflow.domain.models import LyricSpan
        from scoreflow.domain.validation import validate_score
        first = NoteEvent("n1", Duration(1), Pitch("C", 4), voice="1", onset=0)
        second = NoteEvent("n2", Duration(1), Pitch("D", 4), voice="2", onset=1)
        score = ScoreDocument(
            "Two voices",
            measures=(Measure("m1", "1", (first, second)),),
            lyric_spans=(LyricSpan("ly1", "la", 1, ("n1", "n2")),),
        )
        report = validate_score(score)
        self.assertEqual(report.status, "REVIEW")
        self.assertIn("LYRIC_SPAN_CROSSES_VOICES", {issue.code for issue in report.issues})

    def test_slur_order_uses_onset_not_xml_event_array_position(self):
        from scoreflow.domain.validation import validate_score
        start = NoteEvent("start", Duration(1), Pitch("C", 4), onset=Fraction(1, 2))
        end = NoteEvent("end", Duration(1), Pitch("D", 4), onset=Fraction(1, 1))
        score = ScoreDocument(
            "Slur order",
            measures=(Measure("m1", "1", (end, start)),),
            slurs=(Slur("s1", "start", "end"),),
        )
        self.assertEqual(validate_score(score).status, "PASS")


if __name__ == "__main__":
    unittest.main()
