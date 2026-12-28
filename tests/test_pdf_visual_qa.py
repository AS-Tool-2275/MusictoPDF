import tempfile
import unittest
from pathlib import Path

import pymupdf as fitz

from pdf_visual_qa import MIN_LYRIC_WORD_GAP_PT, MIN_LYRIC_STAFF_CLEARANCE_PT, MIN_LYRIC_CHORD_GAP_PT

from pdf_visual_qa import (
    inspect_pdf_layout,
    _staff_system_count,
    musicxml_lyric_word_sequences,
)


def _draw_system(page, top):
    for line_index in range(5):
        y = top + line_index * 5
        page.draw_line((45, y), (565, y), color=(0, 0, 0), width=0.7)


class PdfVisualQaTests(unittest.TestCase):
    def _make_pdf(self, systems_per_page):
        document = fitz.open()
        for count in systems_per_page:
            page = document.new_page(width=612, height=792)
            for index in range(count):
                _draw_system(page, 55 + index * 80)
        return document

    def test_matches_eight_source_systems_split_evenly_across_two_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "score.pdf"
            document = self._make_pdf([4, 4])
            document.save(path)
            document.close()

            report = inspect_pdf_layout(
                path,
                expected_system_count=8,
                expected_systems_per_page=[4, 4],
            )

            self.assertEqual(report["actual_system_count"], 8)
            self.assertEqual(report["actual_systems_per_page"], [4, 4])
            self.assertEqual(report["status"], "PASS")

    def test_short_horizontal_lyric_fragments_are_not_counted_as_staffs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "short_lyric_strokes.pdf"
            document = fitz.open()
            page = document.new_page(width=600, height=800)
            _draw_system(page, 100)
            # Five short parallel strokes mimic horizontal glyph/text artifacts,
            # but do not span enough of the page to be a notation staff.
            x_ranges = [(100, 215), (145, 280), (115, 245), (175, 285), (95, 230)]
            for index, (left, right) in enumerate(x_ranges):
                y = 300 + index * 10
                page.draw_line((left, y), (right, y), width=0.7)
            document.save(path)
            document.close()
            with fitz.open(path) as rendered:
                count, systems = _staff_system_count(rendered[0])
            self.assertEqual(count, 1)
            self.assertGreaterEqual(systems[0]["width_ratio"], 0.45)

    def test_short_aligned_staff_lines_are_still_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "short_staff.pdf"
            document = fitz.open()
            page = document.new_page(width=600, height=800)
            _draw_system(page, 100)
            # A genuinely short staff may have perfectly aligned lines and a
            # width below 45% of the page. It must not be discarded by the
            # lyric-artifact guard.
            for line_index in range(5):
                y = 300 + line_index * 5
                page.draw_line((100, y), (300, y), color=(0, 0, 0), width=0.7)
            # Lyrics placed safely below the staff must not cause rejection.
            page.insert_text((105, 355), "short staff lyric", fontsize=12)
            document.save(path)
            document.close()

            with fitz.open(path) as rendered:
                count, systems = _staff_system_count(rendered[0])

            self.assertEqual(count, 2, systems)
            self.assertLess(systems[1]["width_ratio"], 0.45)

    def test_short_aligned_horizontal_strokes_inside_text_are_not_staffs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "aligned_lyric_artifact.pdf"
            document = fitz.open()
            page = document.new_page(width=600, height=800)
            _draw_system(page, 100)
            # Adversarial lyric-like content: five short, aligned horizontal
            # bands sit inside extracted word boxes. Geometry alone makes them
            # resemble a staff, but they are text artifacts, not a second staff.
            for line_index in range(5):
                y = 300 + line_index * 5
                page.draw_line((100, y), (280, y), color=(0, 0, 0), width=0.7)
                page.insert_text((108, y + 3), f"Verse{line_index + 1}", fontsize=9)
            document.save(path)
            document.close()

            with fitz.open(path) as rendered:
                count, systems = _staff_system_count(rendered[0])

            self.assertEqual(count, 1, systems)

    def test_one_lyric_word_overlap_does_not_create_a_short_staff(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "single_lyric_word_artifact.pdf"
            document = fitz.open()
            page = document.new_page(width=600, height=800)
            _draw_system(page, 100)
            # The five short bands have staff-like geometry, but a single
            # lyric row occupies part of their vertical envelope. This mirrors
            # the large-print case where a word box covers only 2-3 line peaks.
            for line_index in range(5):
                y = 300 + line_index * 5
                page.draw_line((100, y), (280, y), color=(0, 0, 0), width=0.7)
            page.insert_text((108, 324), "Lyric", fontsize=14)
            document.save(path)
            document.close()

            with fitz.open(path) as rendered:
                count, systems = _staff_system_count(rendered[0])

            self.assertEqual(count, 1, systems)

    def test_detects_orphan_last_system(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "score.pdf"
            document = self._make_pdf([3, 1])
            document.save(path)
            document.close()

            report = inspect_pdf_layout(
                path,
                expected_system_count=4,
                expected_systems_per_page=[2, 2],
            )

            self.assertEqual(report["actual_systems_per_page"], [3, 1])
            self.assertTrue(
                any(issue["code"] == "orphan_last_system" for issue in report["warnings"])
            )
            self.assertEqual(report["status"], "REVIEW")

    def test_detects_lyrics_inside_the_staff_envelope(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "staff_lyric_overlap.pdf"
            document = fitz.open()
            page = document.new_page(width=600, height=800)
            _draw_system(page, 100)
            page.insert_text((80, 118), "Lyric sample", fontsize=28)
            document.save(path)
            document.close()
            report = inspect_pdf_layout(path, expected_system_count=1)
            self.assertGreater(report["staff_lyric_clearance_issue_count"], 0)
            self.assertEqual(report["text_geometry_status"], "REVIEW")

    def test_accepts_lyrics_with_safe_staff_clearance(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "staff_lyric_clearance.pdf"
            document = fitz.open()
            page = document.new_page(width=600, height=800)
            _draw_system(page, 100)
            page.insert_text((80, 190), "Lyric sample", fontsize=28)
            document.save(path)
            document.close()
            report = inspect_pdf_layout(path, expected_system_count=1)
            self.assertEqual(report["staff_lyric_clearance_issue_count"], 0)

    def test_flags_lyrics_inside_the_configured_page_edge_safe_margin(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "edge_margin.pdf"
            document = self._make_pdf([1])
            page = document[0]
            # The right edge remains inside the page, but leaves less than
            # the 6.35 mm projection/print safe margin.
            page.insert_text((555, 250), "Lành", fontsize=18)
            document.save(path)
            document.close()

            report = inspect_pdf_layout(path)
            self.assertEqual(report["out_of_page_text_count"], 0)
            self.assertGreater(report["page_edge_clearance_issue_count"], 0)
            self.assertEqual(report["text_geometry_status"], "REVIEW")
            self.assertTrue(any(
                warning["code"] == "pdf_text_inside_unsafe_page_edge_margin"
                for warning in report["warnings"]
            ))

    def test_musicxml_lyric_word_sequences_join_syllabic_fragments(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "syllabic.musicxml"
            path.write_text("""<?xml version="1.0"?>
<score-partwise version="4.0">
  <part-list><score-part id="P1"><part-name>Voice</part-name></score-part></part-list>
  <part id="P1"><measure number="1">
    <note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><type>quarter</type>
      <lyric number="1"><syllabic>begin</syllabic><text>Al</text></lyric></note>
    <note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><type>quarter</type>
      <lyric number="1"><syllabic>end</syllabic><text>pha</text></lyric></note>
    <note><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><type>quarter</type>
      <lyric number="1"><syllabic>single</syllabic><text>Beta</text></lyric></note>
  </measure></part>
</score-partwise>""", encoding="utf-8")
            sequences = musicxml_lyric_word_sequences(path)

        self.assertEqual(sequences, [["Alpha", "Beta"]])

    def test_detects_adjacent_lyric_words_fused_into_one_pdf_text_box(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fused_lyrics.pdf"
            document = self._make_pdf([1])
            page = document[0]
            page.insert_text((100, 250), "AlphaBeta", fontsize=24)
            page.insert_text((100, 220), "C", fontsize=18)
            document.save(path)
            document.close()

            report = inspect_pdf_layout(
                path,
                expected_system_count=1,
                lyric_tokens=["Alpha", "Beta"],
                lyric_word_sequences=[["Alpha", "Beta"]],
                chord_tokens=["C"],
            )

            self.assertGreater(report["fused_lyric_word_count"], 0)
            self.assertGreater(report["lyric_chord_clearance_issue_count"], 0)
            self.assertEqual(report["text_geometry_status"], "REVIEW")
            issue = report["page_details"][0]["text_geometry"]["fused_lyric_words"][0]
            self.assertEqual(issue["segments"], ["alpha", "beta"])
            self.assertTrue(any(
                warning["code"] == "pdf_fused_lyric_words"
                for warning in report["warnings"]
            ))

    def test_does_not_flag_one_legitimate_multisyllabic_word_as_fused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "one_word.pdf"
            document = self._make_pdf([1])
            page = document[0]
            page.insert_text((100, 250), "AlphaBeta", fontsize=24)
            page.insert_text((100, 220), "C", fontsize=18)
            document.save(path)
            document.close()

            report = inspect_pdf_layout(
                path,
                expected_system_count=1,
                lyric_tokens=["Al", "pha"],
                lyric_word_sequences=[["AlphaBeta"]],
                chord_tokens=["C"],
            )

            self.assertEqual(report["fused_lyric_word_count"], 0)
            self.assertEqual(report["page_details"][0]["text_geometry"]["lyric_tokens_checked"], 1)
            self.assertGreater(report["lyric_chord_clearance_issue_count"], 0)

    def test_detects_overlapping_text_boxes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "score.pdf"
            document = self._make_pdf([1])
            page = document[0]
            page.insert_text((80, 250), "Hong", fontsize=14)
            page.insert_text((82, 250), "an", fontsize=14)
            document.save(path)
            document.close()

            report = inspect_pdf_layout(path)
            self.assertGreater(report["text_collision_count"], 0)
            self.assertEqual(report["text_geometry_status"], "REVIEW")

    def test_detects_large_overlap_between_large_lyric_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "score.pdf"
            document = self._make_pdf([1])
            page = document[0]
            page.insert_text((80, 250), "Hồng ân Chúa", fontsize=32.95)
            page.insert_text((80, 228.3), "Lòng hân hoan", fontsize=32.95)
            document.save(path)
            document.close()

            report = inspect_pdf_layout(path)
            self.assertGreater(report["text_collision_count"], 0)
            self.assertEqual(report["text_geometry_status"], "REVIEW")

    def test_flags_lyric_word_gap_below_large_print_readability_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tight_word_gap.pdf"
            document = self._make_pdf([1])
            page = document[0]
            page.insert_text((80, 250), "người", fontsize=32)
            first = page.get_text("words")[0]
            page.insert_text((first[2] + 4.0, 250), "gieo", fontsize=32)
            document.save(path)
            document.close()
            report = inspect_pdf_layout(path)
            self.assertGreater(report["tight_word_gap_count"], 0)
            self.assertEqual(report["text_geometry_status"], "REVIEW")

    def test_splits_positioned_words_when_pdf_omits_interword_whitespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "positioned_words.pdf"
            document = fitz.open()
            page = document.new_page(width=600, height=800)
            page.insert_text((80, 250), "người", fontsize=32)
            first = page.get_text("words")[0]
            page.insert_text((first[2] + 4.0, 250), "gieo", fontsize=32)
            document.save(path)
            document.close()
            report = inspect_pdf_layout(path)
            self.assertGreater(report["tight_word_gap_count"], 0)
            self.assertEqual(report["text_geometry_status"], "REVIEW")

    def test_three_mm_word_gap_is_the_physical_minimum(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "three_mm_word_gap.pdf"
            document = self._make_pdf([1])
            page = document[0]
            page.insert_text((80, 250), "người", fontsize=12)
            first = page.get_text("words")[0]
            page.insert_text((first[2] + MIN_LYRIC_WORD_GAP_PT + 0.2, 250), "gieo", fontsize=12)
            document.save(path)
            document.close()
            report = inspect_pdf_layout(path)
            self.assertEqual(report["tight_word_gap_count"], 0)

    def test_stacked_verse_rows_are_not_mistaken_for_collisions(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "score.pdf"
            document = self._make_pdf([1])
            page = document[0]
            page.insert_text((80, 250), "Con", fontsize=10)
            page.insert_text((80, 239), "bao", fontsize=10)
            document.save(path)
            document.close()

            report = inspect_pdf_layout(path)
            self.assertEqual(report["text_collision_count"], 0)
            self.assertEqual(report["text_geometry_status"], "PASS")



    def test_staff_clearance_only_flags_words_present_in_musicxml_lyrics(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lyric_inventory.pdf"
            document = fitz.open()
            page = document.new_page(width=600, height=800)
            _draw_system(page, 100)
            # Both labels are deliberately placed in the staff-clearance zone.
            page.insert_text((80, 126), "Dm", fontsize=12)
            page.insert_text((160, 126), "Hong", fontsize=12)
            document.save(path)
            document.close()

            report = inspect_pdf_layout(path, lyric_tokens=["Hong"])
            self.assertEqual(report["staff_lyric_clearance_issue_count"], 1)
            issue = report["page_details"][0]["text_geometry"]["staff_lyric_clearance_issues"][0]
            self.assertEqual(issue["text"], "Hong")
            self.assertTrue(report["page_details"][0]["text_geometry"]["lyric_inventory_supplied"])

    def test_detects_lyric_row_too_close_to_next_system_chord(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lyric_chord_collision.pdf"
            document = self._make_pdf([2])
            page = document[0]
            page.insert_text((120, 120), "lời cuối khổ một", fontsize=18)
            page.insert_text((120, 130), "Am", fontsize=18)
            document.save(path)
            document.close()
            report = inspect_pdf_layout(
                path,
                expected_system_count=2,
                lyric_tokens=["lời", "cuối", "khổ", "một"],
                chord_tokens=["Am"],
            )
            self.assertGreater(report["lyric_chord_clearance_issue_count"], 0)
            self.assertEqual(report["text_geometry_status"], "REVIEW")
            issue = report["page_details"][0]["text_geometry"]["lyric_chord_clearance_issues"][0]
            self.assertEqual(issue["chord"], "Am")
            self.assertLess(issue["vertical_gap_pt"], MIN_LYRIC_CHORD_GAP_PT)
            self.assertEqual(issue["required_gap_pt"], MIN_LYRIC_CHORD_GAP_PT)

    def test_detects_chord_overlapping_lyric_within_the_same_system(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "same_system_lyric_chord_collision.pdf"
            document = fitz.open()
            page = document.new_page(width=600, height=800)
            _draw_system(page, 100)
            # Use ASCII here so the default Helvetica test font does not
            # corrupt a Vietnamese glyph before the geometry logic runs.
            page.insert_text((100, 250), "Hong an Chua", fontsize=28)
            # Separate text baselines but overlapping glyph boxes, as a
            # rendered chord positioned too close above a lyric row.
            page.insert_text((100, 220), "Bb", fontsize=18)
            document.save(path)
            document.close()

            report = inspect_pdf_layout(
                path,
                expected_system_count=1,
                lyric_tokens=["Hong", "an", "Chua"],
                chord_tokens=["Bb"],
            )
            self.assertGreater(report["lyric_chord_clearance_issue_count"], 0)
            issue = report["page_details"][0]["text_geometry"]["lyric_chord_clearance_issues"][0]
            self.assertEqual(issue["chord"], "Bb")
            self.assertEqual(issue["scope"], "same_page")
            self.assertLess(issue["vertical_gap_pt"], MIN_LYRIC_CHORD_GAP_PT)

    def test_accepts_lyric_and_chord_with_safe_cross_system_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "lyric_chord_safe.pdf"
            document = self._make_pdf([2])
            page = document[0]
            page.insert_text((120, 70), "lời cuối khổ một", fontsize=18)
            page.insert_text((120, 130), "Am", fontsize=18)
            document.save(path)
            document.close()
            report = inspect_pdf_layout(
                path,
                expected_system_count=2,
                lyric_tokens=["lời", "cuối", "khổ", "một"],
                chord_tokens=["Am"],
            )
            self.assertEqual(report["lyric_chord_clearance_issue_count"], 0)

    def test_staff_clearance_requires_ten_points(self):
        self.assertEqual(MIN_LYRIC_STAFF_CLEARANCE_PT, 10.0)
        self.assertEqual(MIN_LYRIC_CHORD_GAP_PT, 14.0)

    def test_staffless_page_is_a_visual_integrity_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "blank_page.pdf"
            document = fitz.open()
            document.new_page(width=600, height=800)
            document.save(path)
            document.close()

            report = inspect_pdf_layout(path)
            self.assertEqual(report["status"], "REVIEW")
            self.assertEqual(report["staffless_pages"], [1])
            self.assertTrue(
                any(issue["code"] == "pdf_page_without_staff" for issue in report["warnings"])
            )


    def test_accepts_exact_16_by_9_landscape_page_size(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wide.pdf"
            document = fitz.open()
            page = document.new_page(width=16 * 72, height=9 * 72)
            _draw_system(page, 100)
            _draw_system(page, 300)
            document.save(path)
            document.close()
            report = inspect_pdf_layout(
                path, expected_page_size_mm=(406.4, 228.6)
            )
            self.assertEqual(report["page_size_mismatches"], [])
            self.assertEqual(report["status"], "PASS")

    def test_reviews_portrait_or_wrong_page_size_against_16_by_9_contract(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "portrait.pdf"
            document = fitz.open()
            page = document.new_page(width=612, height=792)
            _draw_system(page, 100)
            document.save(path)
            document.close()
            report = inspect_pdf_layout(
                path, expected_page_size_mm=(406.4, 228.6)
            )
            self.assertEqual(len(report["page_size_mismatches"]), 1)
            self.assertTrue(any(
                issue["code"] == "pdf_page_size_mismatch"
                for issue in report["warnings"]
            ))
            self.assertEqual(report["status"], "REVIEW")

    def test_detects_multi_system_page_with_excessive_vertical_whitespace(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "underfilled.pdf"
            document = fitz.open()
            page = document.new_page(width=16 * 72, height=9 * 72)
            _draw_system(page, 80)
            _draw_system(page, 115)
            document.save(path)
            document.close()
            report = inspect_pdf_layout(path)
            self.assertEqual(report["actual_system_count"], 2)
            self.assertTrue(any(
                issue["code"] == "pdf_page_underfilled"
                for issue in report["warnings"]
            ))
            self.assertEqual(report["status"], "REVIEW")


if __name__ == "__main__":
    unittest.main()
