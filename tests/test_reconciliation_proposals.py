from __future__ import annotations

from fractions import Fraction
import unittest

from scoreflow.domain.models import Duration, Pitch
from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence
from scoreflow.recognition.contracts import (
    MusicRecognitionArtifact,
    NoteCandidate,
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
    TextSpan,
)
from scoreflow.recognition.reconciliation import propose_anchor_reconciliation


SOURCE = "a" * 64
PAGE = "b" * 64


def text_span(
    span_id: str,
    text: str,
    x: float,
    *,
    role: TextRole = TextRole.LYRIC,
    line_index: int | None = 0,
    verse_number: int | None = 1,
    staff_index: int | None = 1,
    page_hash: str = PAGE,
) -> TextSpan:
    return TextSpan(
        span_id=span_id,
        text=text,
        role=role,
        confidence=0.96,
        status=RecognitionStatus.REVIEW,
        evidence=SourceEvidence(
            SOURCE, page_hash, 0,
            NormalizedBoundingBox(x, 0.62, 0.04, 0.025),
            region_label="lyric-candidate" if role is TextRole.LYRIC else "chord-candidate",
        ),
        source_order=int(x * 1000),
        verse_number=verse_number,
        staff_index=staff_index,
        line_index=line_index,
        role_confidence=0.92,
    )


def note_candidate(
    event_id: str,
    x: float,
    source_order: int,
    *,
    onset: Fraction,
    chord_tone: bool = False,
    page_hash: str = PAGE,
    measure_number: str = "1",
) -> NoteCandidate:
    return NoteCandidate(
        event_id=event_id,
        pitch=Pitch("C", 4),
        duration=Duration(Fraction(1)),
        is_rest=False,
        staff_index=1,
        voice="1",
        source_order=source_order,
        confidence=0.94,
        status=RecognitionStatus.REVIEW,
        evidence=SourceEvidence(
            SOURCE, page_hash, 0,
            NormalizedBoundingBox(x, 0.48, 0.01, 0.018),
            region_label="note-candidate",
        ),
        onset=onset,
        chord_tone=chord_tone,
        measure_number=measure_number,
    )


class ReconciliationProposalTests(unittest.TestCase):
    def test_lyric_line_gets_monotonic_unique_review_proposals(self):
        text = TextRecognitionArtifact(
            SOURCE, "text-test",
            (
                text_span("t1", "Hồng", 0.20),
                text_span("t2", "ân", 0.48),
            ),
        )
        music = MusicRecognitionArtifact(
            SOURCE, "music-test",
            (
                note_candidate("e1", 0.21, 0, onset=Fraction(0)),
                note_candidate("e2", 0.49, 1, onset=Fraction(1)),
            ),
        )

        result = propose_anchor_reconciliation(text, music)
        self.assertEqual([item.event_ids for item in result.proposals], [("e1",), ("e2",)])
        self.assertTrue(all(item.status is RecognitionStatus.REVIEW for item in result.proposals))
        self.assertTrue(all(item.confidence > 0.0 for item in result.proposals))

    def test_chord_proposal_uses_nearest_note_on_same_staff(self):
        text = TextRecognitionArtifact(
            SOURCE, "text-test",
            (text_span("c1", "Am7", 0.48, role=TextRole.CHORD, line_index=None, verse_number=None),),
        )
        music = MusicRecognitionArtifact(
            SOURCE, "music-test",
            (
                note_candidate("e1", 0.21, 0, onset=Fraction(0)),
                note_candidate("e2", 0.49, 1, onset=Fraction(1)),
            ),
        )

        result = propose_anchor_reconciliation(text, music)
        self.assertEqual(len(result.proposals), 1)
        self.assertEqual(result.proposals[0].event_ids, ("e2",))
        self.assertEqual(result.proposals[0].status, RecognitionStatus.REVIEW)

    def test_multi_syllable_ocr_box_is_not_split_or_auto_anchored(self):
        text = TextRecognitionArtifact(
            SOURCE, "text-test", (text_span("t1", "Hồng ân", 0.20),)
        )
        music = MusicRecognitionArtifact(
            SOURCE, "music-test",
            (note_candidate("e1", 0.21, 0, onset=Fraction(0)),),
        )

        proposal = propose_anchor_reconciliation(text, music).proposals[0]
        self.assertEqual(proposal.event_ids, ())
        self.assertIn("multiple syllables", proposal.reason)

    def test_ambiguous_coincident_noteheads_are_not_auto_selected(self):
        text = TextRecognitionArtifact(
            SOURCE, "text-test", (text_span("t1", "Hồng", 0.20),)
        )
        music = MusicRecognitionArtifact(
            SOURCE, "music-test",
            (
                note_candidate("e1", 0.21, 0, onset=Fraction(0)),
                note_candidate("e2", 0.211, 1, onset=Fraction(0)),
            ),
        )

        proposal = propose_anchor_reconciliation(text, music).proposals[0]
        self.assertEqual(proposal.event_ids, ())
        self.assertIn("ambiguous", proposal.reason.lower())

    def test_missing_line_identity_stays_unresolved(self):
        text = TextRecognitionArtifact(
            SOURCE, "text-test",
            (text_span("t1", "Hồng", 0.20, line_index=None),),
        )
        music = MusicRecognitionArtifact(
            SOURCE, "music-test",
            (note_candidate("e1", 0.21, 0, onset=Fraction(0)),),
        )

        proposal = propose_anchor_reconciliation(text, music).proposals[0]
        self.assertEqual(proposal.event_ids, ())
        self.assertEqual(proposal.status, RecognitionStatus.REVIEW)

    def test_missing_verse_number_keeps_line_based_proposal_review_only(self):
        text = TextRecognitionArtifact(
            SOURCE, "text-test",
            (text_span("t1", "Hồng", 0.20, verse_number=None, line_index=0),),
        )
        music = MusicRecognitionArtifact(
            SOURCE, "music-test",
            (note_candidate("e1", 0.21, 0, onset=Fraction(0)),),
        )

        proposal = propose_anchor_reconciliation(text, music).proposals[0]
        self.assertEqual(proposal.event_ids, ("e1",))
        self.assertIsNone(proposal.verse_number)
        self.assertEqual(proposal.status, RecognitionStatus.REVIEW)
        self.assertIn("verse number is unconfirmed", proposal.reason)

    def test_mismatched_page_image_hash_blocks_all_page_anchors(self):
        text = TextRecognitionArtifact(
            SOURCE, "text-test", (text_span("t1", "Hồng", 0.20),)
        )
        music = MusicRecognitionArtifact(
            SOURCE, "music-test",
            (note_candidate("e1", 0.21, 0, onset=Fraction(0), page_hash="c" * 64),),
        )

        result = propose_anchor_reconciliation(text, music)
        self.assertEqual(result.proposals[0].event_ids, ())
        self.assertIn("hash mismatch", result.proposals[0].reason.lower())
        self.assertEqual(len(result.warnings), 1)

    def test_different_source_documents_are_rejected(self):
        text = TextRecognitionArtifact(
            SOURCE, "text-test", (text_span("t1", "Hồng", 0.20),)
        )
        music = MusicRecognitionArtifact(
            "d" * 64, "music-test", ()
        )
        with self.assertRaisesRegex(ValueError, "different source documents"):
            propose_anchor_reconciliation(text, music)

    def test_out_of_range_note_is_skipped_before_later_valid_lyric_anchor(self):
        text = TextRecognitionArtifact(
            SOURCE, "text-test", (text_span("t1", "Hồng", 0.48),)
        )
        music = MusicRecognitionArtifact(
            SOURCE, "music-test",
            (
                note_candidate("far", 0.05, 0, onset=Fraction(0)),
                note_candidate("near", 0.49, 1, onset=Fraction(1), measure_number="2"),
            ),
        )

        proposal = propose_anchor_reconciliation(text, music).proposals[0]
        self.assertEqual(proposal.event_ids, ("near",))
        self.assertEqual(proposal.status, RecognitionStatus.REVIEW)

    def test_rejected_note_candidates_are_never_anchor_targets(self):
        text = TextRecognitionArtifact(
            SOURCE, "text-test", (text_span("t1", "Hồng", 0.20),)
        )
        rejected = note_candidate("rejected", 0.21, 0, onset=Fraction(0))
        from dataclasses import replace
        rejected = replace(rejected, status=RecognitionStatus.REJECTED)
        music = MusicRecognitionArtifact(SOURCE, "music-test", (rejected,))

        proposal = propose_anchor_reconciliation(text, music).proposals[0]
        self.assertEqual(proposal.event_ids, ())


if __name__ == "__main__":
    unittest.main()
