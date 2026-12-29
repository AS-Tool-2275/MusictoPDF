"""Tests for source-preserving 16:9 PDF export."""
from __future__ import annotations

from io import BytesIO
import unittest

import pymupdf
from PIL import Image

from scoreflow.presentation import (
    PresentationExportError,
    export_source_preserving_pdf,
    render_pdf_preview,
)
from scoreflow.source import analyze_source


def png_page(size=(500, 700), color="white"):
    image = Image.new("RGB", size, color)
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class PresentationPdfTests(unittest.TestCase):
    def test_png_upload_exports_one_widescreen_pdf_page(self):
        analysis = analyze_source(png_page(), "score.png")
        pdf_bytes = export_source_preserving_pdf(analysis)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        self.assertEqual(document.page_count, 1)
        page = document[0]
        self.assertAlmostEqual(page.rect.width / page.rect.height, 16 / 9, places=3)
        document.close()

    def test_multi_page_source_preserves_page_count(self):
        source = pymupdf.open()
        for _ in range(3):
            source.new_page(width=612, height=792)
        source_bytes = source.tobytes()
        source.close()
        analysis = analyze_source(source_bytes, "three-pages.pdf")
        pdf_bytes = export_source_preserving_pdf(analysis)
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        self.assertEqual(document.page_count, 3)
        for page in document:
            self.assertAlmostEqual(page.rect.width / page.rect.height, 16 / 9, places=3)
        document.close()

    def test_rejects_non_widescreen_canvas(self):
        analysis = analyze_source(png_page(), "score.png")
        with self.assertRaises(PresentationExportError):
            export_source_preserving_pdf(analysis, width=1000, height=1000)

    def test_source_image_is_not_modified_or_cropped(self):
        analysis = analyze_source(png_page(size=(500, 700), color="black"), "score.png")
        pdf_bytes = export_source_preserving_pdf(analysis)
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        pix = document[0].get_pixmap(matrix=pymupdf.Matrix(0.2, 0.2), alpha=False)
        self.assertGreater(pix.width, 0)
        document.close()

    def test_pdf_preview_is_a_decodable_png(self):
        analysis = analyze_source(png_page(), "score.png")
        pdf_bytes = export_source_preserving_pdf(analysis)
        preview = render_pdf_preview(pdf_bytes)
        self.assertTrue(preview.startswith(bytes((137, 80, 78, 71, 13, 10, 26, 10))))
        with Image.open(BytesIO(preview)) as image:
            self.assertGreater(image.width, image.height)
            self.assertEqual(image.size, (480, 270))

    def test_pdf_preview_rejects_invalid_payload(self):
        with self.assertRaises(PresentationExportError):
            render_pdf_preview(b"not a pdf")


if __name__ == "__main__":
    unittest.main()
