"""Regression tests for ScoreFlow vector-preserving PDF export."""
from __future__ import annotations

import unittest

import pymupdf

from scoreflow.presentation import (
    VectorPreservationError,
    audit_vector_preservation,
    export_vector_preserving_pdf,
    inspect_vector_music_content,
)


def make_pdf(*, symbol_text="ABCD", pages=1, notation_font=True):
    document = pymupdf.open()
    for _ in range(pages):
        page = document.new_page(width=595.276, height=841.89)
        for offset in range(5):
            y = 180 + offset * 12
            page.draw_line((36, y), (555, y), color=(0, 0, 0), width=0.8)
        if notation_font:
            # Deterministic built-in font selected explicitly by the test pattern.
            page.insert_text((60, 160), symbol_text, fontname="helv", fontsize=18)
        else:
            page.insert_text((60, 160), "Ordinary text", fontname="tiro", fontsize=18)
    payload = document.tobytes()
    document.close()
    return payload


class VectorPreservationTests(unittest.TestCase):
    def test_export_preserves_glyphs_paths_and_16_9_pages(self):
        source = make_pdf(pages=2)
        profile = inspect_vector_music_content(source, music_font_pattern="Helvetica")
        self.assertEqual(profile["page_count"], 2)
        self.assertGreater(profile["recognized_music_glyph_count"], 0)

        output = export_vector_preserving_pdf(source, source_name="test-score.pdf")
        report = audit_vector_preservation(
            source, output, music_font_pattern="Helvetica"
        )
        self.assertEqual(report.status, "PASS")
        self.assertEqual(report.source_page_count, 2)
        self.assertEqual(report.output_page_count, 2)
        for page in report.pages:
            self.assertTrue(page.music_glyph_sequence_equal)
            self.assertTrue(page.all_text_sequence_equal)
            self.assertTrue(page.vector_path_signature_equal)
            self.assertTrue(page.output_is_16_9)

        exported = pymupdf.open(stream=output, filetype="pdf")
        try:
            self.assertEqual(exported.page_count, 2)
            self.assertEqual(len(exported[0].get_images(full=True)), 0)
        finally:
            exported.close()

    def test_changed_music_glyph_fails_audit(self):
        source = make_pdf(symbol_text="ABCD")
        altered = make_pdf(symbol_text="ABCE")
        report = audit_vector_preservation(
            source, altered, music_font_pattern="Helvetica"
        )
        self.assertEqual(report.status, "FAIL")
        self.assertFalse(report.pages[0].music_glyph_sequence_equal)
        self.assertFalse(report.pages[0].all_text_sequence_equal)

    def test_unknown_or_non_music_font_is_review_not_pass(self):
        source = make_pdf(notation_font=False)
        output = export_vector_preserving_pdf(source)
        report = audit_vector_preservation(source, output)
        self.assertEqual(report.status, "REVIEW")
        self.assertEqual(report.recognized_music_glyph_count, 0)

    def test_page_count_mismatch_fails_audit(self):
        source = make_pdf(pages=1)
        output = export_vector_preserving_pdf(make_pdf(pages=2))
        report = audit_vector_preservation(
            source, output, music_font_pattern="Helvetica"
        )
        self.assertEqual(report.status, "FAIL")
        self.assertIn("Số trang", report.notes[0])

    def test_rejects_non_pdf_input(self):
        with self.assertRaises(VectorPreservationError):
            export_vector_preserving_pdf(b"not a pdf")

    def test_rejects_non_16_9_canvas(self):
        with self.assertRaises(VectorPreservationError):
            export_vector_preserving_pdf(make_pdf(), width=1000, height=1000)


if __name__ == "__main__":
    unittest.main()
