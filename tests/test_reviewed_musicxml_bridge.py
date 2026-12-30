"""Safety and semantic tests for reviewed OMR to MusicXML bridging."""
from __future__ import annotations

from fractions import Fraction
import unittest

from scoreflow.domain.models import (
    Clef, ClefSign, Duration, KeySignature, Pitch, TimeSignature,
)
from scoreflow.domain.musicxml import export_musicxml, import_musicxml
from scoreflow.domain.validation import validate_score
from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence
from scoreflow.recognition.contracts import (
    MusicRecognitionArtifact, NoteCandidate, RecognitionStatus,
)
from scoreflow.recognition.musicxml_bridge import (
    ChordAnchor, LyricAnchor, MusicXMLBridgeError, build_score_from_reviewed_music,
)


SOURCE_HASH = "a" * 64
PAGE_HASH = "b" * 64


def candidate(
    event_id: str,
    source_order: int,
    measure_number: str,
    onset: Fraction,
    pitch: Pitch,
    *,
    duration: Fraction = Fraction(1),
    chord_tone: bool = False,
    tie_start: bool = False,
    tie_stop: bool = False,
    beams=(),
    staff: int = 1,
    page_index: int = 0,
):
    evidence = SourceEvidence(
        source_sha256=SOURCE_HASH,
        page_image_sha256=PAGE_HASH,
        page_index=page_index,
        bbox=NormalizedBoundingBox(.1, .2, .05, .05),
        region_label="music-symbol",
    )
    return NoteCandidate(
        event_id=event_id,
        pitch=pitch,
        duration=Duration(duration),
        is_rest=False,
        staff_index=staff,
        voice="1",
        source_order=source_order,
        confidence=.9,
        status=RecognitionStatus.CONFIRMED,
        evidence=evidence,
        onset=onset,
        notated_type="quarter" if duration == 1 else None,
        tie_start=tie_start,
        tie_stop=tie_stop,
        measure_number=measure_number,
        reviewed_by="reviewer-test",
        chord_tone=chord_tone,
        beams=tuple(beams),
    )


def build(artifact, **kwargs):
    settings = {
        "title": "Bridge test",
        "part_name": "Voice",
        "clefs": {1: Clef(ClefSign.G, 2)},
        "time_signature": TimeSignature(4, 4),
        "key_signature": KeySignature(0),
        "time_signature_reviewed": True,
        "key_signature_reviewed": True,
        "lyrics_reviewed": True,
        "chords_reviewed": True,
        "reviewer_id": "reviewer-test",
    }
    settings.update(kwargs)
    return build_score_from_reviewed_music(artifact, **settings)


class ReviewedMusicXmlBridgeTests(unittest.TestCase):
    def test_confirmed_candidates_convert_and_round_trip_exactly(self):
        artifact = MusicRecognitionArtifact(
            SOURCE_HASH,
            "omr-fixture",
            (
                candidate("e1", 0, "1", Fraction(0), Pitch("C", 4)),
                candidate("e2", 1, "1", Fraction(1), Pitch("D", 4)),
                candidate("e3", 2, "2", Fraction(0), Pitch("E", 4), duration=Fraction(1, 2)),
            ),
        )
        score = build(artifact)
        self.assertEqual(validate_score(score).status, "PASS")
        self.assertEqual(score.source_sha256, SOURCE_HASH)
        self.assertEqual(len(score.measures), 2)
        xml = export_musicxml(score)
        restored = import_musicxml(xml)
        self.assertEqual(
            [(e.pitch, e.duration.quarter_units, e.onset) for m in restored.measures for e in m.events],
            [(e.pitch, e.duration.quarter_units, e.onset) for m in score.measures for e in m.events],
        )

    def test_lyric_syllables_melisma_chord_and_beams_are_retained(self):
        beam = (("beam-1", 1, "begin"),)
        beam_end = (("beam-1", 1, "end"),)
        artifact = MusicRecognitionArtifact(
            SOURCE_HASH,
            "omr-fixture",
            (
                candidate("e1", 0, "1", Fraction(0), Pitch("C", 4), beams=beam),
                candidate("e2", 1, "1", Fraction(1), Pitch("D", 4), beams=beam_end),
                candidate("e3", 2, "1", Fraction(1), Pitch("E", 4), chord_tone=True),
            ),
        )
        score = build(
            artifact,
            lyric_anchors=(
                LyricAnchor("Lạy", 1, ("e1",)),
                LyricAnchor("Chúa", 1, ("e2", "e3")),
            ),
            chord_anchors=(ChordAnchor("C", "e1"),),
        )
        self.assertEqual(len(score.measures[0].beams), 1)
        self.assertEqual(score.measures[0].chords[0].text, "C")
        self.assertEqual(score.measures[0].events[0].lyrics[0].text, "Lạy")
        self.assertEqual(score.lyric_spans[0].event_ids, ("e2", "e3"))
        restored = import_musicxml(export_musicxml(score))
        self.assertEqual(restored.measures[0].beams[0].states, ("begin", "end"))
        self.assertEqual(restored.measures[0].chords[0].text, "C")
        restored_event_ids = tuple(
            event.event_id for event in restored.measures[0].events[1:3]
        )
        self.assertEqual(restored.lyric_spans[0].event_ids, restored_event_ids)

    def test_review_state_and_missing_measure_number_block_conversion(self):
        base = candidate("e1", 0, "1", Fraction(0), Pitch("C", 4))
        review = __import__("dataclasses").replace(base, status=RecognitionStatus.REVIEW)
        with self.assertRaisesRegex(MusicXMLBridgeError, "REVIEW"):
            build(MusicRecognitionArtifact(SOURCE_HASH, "omr", (review,)))
        missing = __import__("dataclasses").replace(base, measure_number=None)
        with self.assertRaisesRegex(MusicXMLBridgeError, "số ô nhịp"):
            build(MusicRecognitionArtifact(SOURCE_HASH, "omr", (missing,)))

    def test_reused_measure_numbers_across_pages_are_rejected(self):
        artifact = MusicRecognitionArtifact(
            SOURCE_HASH,
            "omr",
            (
                candidate("e1", 0, "1", Fraction(0), Pitch("C", 4), page_index=0),
                candidate("e2", 0, "1", Fraction(0), Pitch("D", 4), page_index=1),
            ),
        )
        with self.assertRaisesRegex(MusicXMLBridgeError, "Số ô nhịp bị lặp"):
            build(artifact)

    def test_missing_clef_or_unreviewed_metadata_blocks_conversion(self):
        artifact = MusicRecognitionArtifact(
            SOURCE_HASH, "omr", (candidate("e1", 0, "1", Fraction(0), Pitch("C", 4)),)
        )
        with self.assertRaisesRegex(MusicXMLBridgeError, "khóa nhạc"):
            build(artifact, clefs={})
        with self.assertRaisesRegex(MusicXMLBridgeError, "xác nhận nhịp"):
            build(artifact, time_signature_reviewed=False)

    def test_unanchored_lyrics_or_chords_are_not_silently_dropped(self):
        artifact = MusicRecognitionArtifact(
            SOURCE_HASH, "omr", (candidate("e1", 0, "1", Fraction(0), Pitch("C", 4)),)
        )
        with self.assertRaisesRegex(MusicXMLBridgeError, "lời ca"):
            build(artifact, lyrics_reviewed=False)
        with self.assertRaisesRegex(MusicXMLBridgeError, "hợp âm"):
            build(artifact, chords_reviewed=False)

    def test_omr_incomplete_or_unsupported_semantics_block_musicxml_conversion(self):
        artifact = MusicRecognitionArtifact(
            SOURCE_HASH,
            "omr",
            (candidate("e1", 0, "1", Fraction(0), Pitch("C", 4)),),
            warnings=(
                "UNSUPPORTED_SEMANTIC: MusicXML slur is not represented.",
            ),
        )
        with self.assertRaisesRegex(MusicXMLBridgeError, "không tạo MusicXML"):
            build(artifact)

        incomplete = MusicRecognitionArtifact(
            SOURCE_HASH,
            "omr",
            (candidate("e1", 0, "1", Fraction(0), Pitch("C", 4)),),
            warnings=("OMR_INCOMPLETE: Event without source position was skipped.",),
        )
        with self.assertRaisesRegex(MusicXMLBridgeError, "event bị bỏ qua"):
            build(incomplete)

    def test_unknown_lyric_or_chord_anchor_is_rejected(self):
        artifact = MusicRecognitionArtifact(
            SOURCE_HASH, "omr", (candidate("e1", 0, "1", Fraction(0), Pitch("C", 4)),)
        )
        with self.assertRaisesRegex(MusicXMLBridgeError, "event chưa CONFIRMED"):
            build(artifact, lyric_anchors=(LyricAnchor("Lạy", 1, ("missing",)),))
        with self.assertRaisesRegex(MusicXMLBridgeError, "event anchor"):
            build(artifact, chord_anchors=(ChordAnchor("C", "missing"),))


if __name__ == "__main__":
    unittest.main()
