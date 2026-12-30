from __future__ import annotations

import unittest
import pymupdf

from scoreflow.engraving.pdf_visual_qa import inspect_rendered_pdf


def make_pdf(*, blank: bool = False, ratio: float = 16 / 9) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=900, height=900 / ratio)
    if not blank:
        page.draw_line((20, 20), (200, 200), color=(0, 0, 0), width=2)
        page.insert_text((40, 80), "Lord please hear", fontsize=18)
    data = doc.tobytes()
    doc.close()
    return data


class PDFVisualQATests(unittest.TestCase):
    def test_nonblank_16x9_pdf_passes_base_checks_but_release_requires_advanced_qa(self):
        report = inspect_rendered_pdf(make_pdf(), expected_lyrics=["Lord", "please"])
        self.assertEqual(report["base_pdf_checks"]["status"], "PASS")
        self.assertIn(report["advanced_visual_qa"]["status"], {"PASS", "UNAVAILABLE", "ERROR", "REVIEW"})
        if report["advanced_visual_qa"]["status"] != "PASS":
            self.assertEqual(report["status"], "REVIEW")
            self.assertFalse(report["release_ready"])
        self.assertEqual(report["base_pdf_checks"]["page_count"], 1)

    def test_missing_lyric_text_is_review_not_pass(self):
        report = inspect_rendered_pdf(make_pdf(), expected_lyrics=["không có trong PDF"])
        self.assertEqual(report["base_pdf_checks"]["status"], "REVIEW")
        self.assertEqual(report["status"], "REVIEW")
        self.assertFalse(report["release_ready"])

    def test_blank_pdf_fails(self):
        report = inspect_rendered_pdf(make_pdf(blank=True))
        self.assertEqual(report["status"], "FAIL")


if __name__ == "__main__":
    unittest.main()
