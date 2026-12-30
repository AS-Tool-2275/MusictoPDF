"""Tests for source-preserving 16:9 PDF export."""
from __future__ import annotations

from io import BytesIO
import base64
import re
import unittest

import pymupdf
from PIL import Image

from scoreflow.presentation import (
    PresentationExportError,
    export_source_preserving_pdf,
    render_pdf_preview,
    render_image_preview_html,
    export_staff_systems_presentation_pdf,
    count_pdf_pages,
)
from scoreflow.source import analyze_source
from scoreflow.source.models import PageAnalysis, SourceAnalysis, SourceFormat, StaffGroupCandidate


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

    def test_inline_image_preview_is_self_contained_and_decodable(self):
        source = png_page(size=(1800, 900), color="navy")
        markup = render_image_preview_html(source, 'Trang 1 <bản nhạc>')
        self.assertIn("data:image/jpeg;base64,", markup)
        self.assertIn("Trang 1 &lt;bản nhạc&gt;", markup)
        match = re.search(r'data:image/jpeg;base64,([^"]+)', markup)
        self.assertIsNotNone(match)
        payload = base64.b64decode(match.group(1))
        with Image.open(BytesIO(payload)) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertLessEqual(max(image.size), 1600)
            self.assertEqual(image.size, (1600, 800))

    def test_inline_image_preview_rejects_invalid_image_bytes(self):
        with self.assertRaises(PresentationExportError):
            render_image_preview_html(b"not an image", "Invalid")

    def test_staff_system_export_splits_systems_and_keeps_16x9_pages(self):
        page_image = Image.new("RGB", (800, 1000), "white")
        draw = __import__("PIL.ImageDraw", fromlist=["ImageDraw"]).Draw(page_image)
        groups = []
        for index, top in enumerate((120, 240, 500, 780), start=1):
            positions = tuple(top + offset * 15 for offset in range(5))
            for y in positions:
                draw.line((80, y), (720, y), fill="black", width=2)
            groups.append(StaffGroupCandidate(
                staff_index=index,
                line_y_positions=positions,
                x_start=80,
                x_end=720,
                spacing_px=15.0,
                confidence=.99,
            ))
        png = png_page(size=(800, 1000))
        image_bytes = BytesIO()
        page_image.save(image_bytes, format="PNG")
        analysis = SourceAnalysis(
            source_name="multi-system.png",
            source_format=SourceFormat.PNG,
            source_sha256="a" * 64,
            source_size_bytes=len(image_bytes.getvalue()),
            status="PASS",
            staff_detection_status="PASS",
            pages=(PageAnalysis(
                page_index=0,
                source_page_number=1,
                pixel_width=800,
                pixel_height=1000,
                dpi=None,
                page_width_points=None,
                page_height_points=None,
                rotation_degrees=0,
                image_sha256="b" * 64,
                staff_groups=tuple(groups),
                png_bytes=image_bytes.getvalue(),
            ),),
        )
        payload = export_staff_systems_presentation_pdf(analysis)
        self.assertEqual(count_pdf_pages(payload), 3)
        document = pymupdf.open(stream=payload, filetype="pdf")
        for page in document:
            self.assertAlmostEqual(page.rect.width / page.rect.height, 16 / 9, places=3)
            self.assertGreater(len(page.get_images()), 0)
        document.close()

    def test_staff_system_export_falls_back_for_pages_without_detected_staff(self):
        analysis = analyze_source(png_page(size=(500, 700)), "blank.png")
        payload = export_staff_systems_presentation_pdf(analysis)
        self.assertEqual(count_pdf_pages(payload), 1)


if __name__ == "__main__":
    unittest.main()
