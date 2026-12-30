"""Independent checks against the actual rendered PDF bytes (not layout-plan estimates)."""
from __future__ import annotations

import unicodedata
from typing import Any, Iterable

import pymupdf


def _normalize(value: str) -> str:
    return " ".join(unicodedata.normalize("NFC", value or "").casefold().split())


def inspect_rendered_pdf(
    pdf_bytes: bytes,
    *,
    expected_lyrics: Iterable[str] = (),
    expected_page_ratio: float = 16 / 9,
    ratio_tolerance: float = 0.01,
    edge_tolerance_pt: float = 1.5,
) -> dict[str, Any]:
    """Check PDF structure, page geometry, visible ink, text bounds and lyric presence."""
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
        return {"status": "FAIL", "release_ready": False, "blockers": ["Input is not a PDF byte stream."]}
    blockers: list[str] = []
    warnings: list[str] = []
    page_reports: list[dict[str, Any]] = []
    expected = [value for value in (_normalize(item) for item in expected_lyrics) if value]
    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
            if document.page_count < 1:
                return {"status": "FAIL", "release_ready": False, "blockers": ["PDF has no pages."]}
            all_text: list[str] = []
            for page_index, page in enumerate(document):
                rect = page.rect
                ratio = rect.width / rect.height if rect.height else 0
                if abs(ratio - expected_page_ratio) > ratio_tolerance:
                    blockers.append(f"Page {page_index + 1} aspect ratio {ratio:.4f} is outside tolerance.")
                page_text = page.get_text("text") or ""
                all_text.append(page_text)
                text_bounds = []
                out_of_bounds = 0
                for block in (page.get_text("dict") or {}).get("blocks", []):
                    if block.get("type") != 0:
                        continue
                    for line in block.get("lines", []):
                        for span in line.get("spans", []):
                            text = str(span.get("text") or "").strip()
                            if not text:
                                continue
                            x0, y0, x1, y1 = map(float, span.get("bbox", (0, 0, 0, 0)))
                            text_bounds.append((x0, y0, x1, y1))
                            if (
                                x0 < edge_tolerance_pt or y0 < edge_tolerance_pt
                                or x1 > rect.width - edge_tolerance_pt
                                or y1 > rect.height - edge_tolerance_pt
                            ):
                                out_of_bounds += 1
                if out_of_bounds:
                    blockers.append(f"Page {page_index + 1} contains {out_of_bounds} text spans at/outside page edges.")
                # Downsampled raster inspection catches a structurally valid but blank page.
                pix = page.get_pixmap(matrix=pymupdf.Matrix(0.25, 0.25), alpha=False)
                samples = pix.samples
                channels = max(1, pix.n)
                dark_pixels = 0
                for offset in range(0, len(samples), channels):
                    if min(samples[offset:offset + min(3, channels)]) < 246:
                        dark_pixels += 1
                total_pixels = max(1, pix.width * pix.height)
                ink_ratio = dark_pixels / total_pixels
                if ink_ratio < 0.0005:
                    blockers.append(f"Page {page_index + 1} appears blank after rasterization.")
                page_reports.append({
                    "page": page_index + 1,
                    "width_pt": round(rect.width, 2),
                    "height_pt": round(rect.height, 2),
                    "aspect_ratio": round(ratio, 5),
                    "text_span_count": len(text_bounds),
                    "out_of_bounds_text_spans": out_of_bounds,
                    "raster_ink_ratio": round(ink_ratio, 5),
                })
            normalized_text = _normalize(" ".join(all_text))
            missing_lyrics = [item for item in expected if item not in normalized_text]
            if missing_lyrics:
                warnings.append(
                    "Expected lyric text was not extractable from PDF text layer: "
                    + ", ".join(missing_lyrics[:20])
                )
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        return {
            "status": "FAIL", "release_ready": False,
            "blockers": [f"PDF could not be independently inspected: {type(exc).__name__}: {exc}"],
        }

    status = "FAIL" if blockers else "REVIEW" if warnings else "PASS"
    return {
        "status": status,
        "release_ready": status == "PASS",
        "page_count": len(page_reports),
        "pages": page_reports,
        "expected_lyrics_count": len(expected),
        "missing_lyrics": warnings,
        "blockers": blockers,
        "warnings": warnings,
        "scope": [
            "actual PDF page structure and aspect ratio",
            "downsampled raster non-blank check",
            "extractable text span page-edge bounds",
            "expected lyric text extraction where a PDF text layer exists",
        ],
        "limitation": "This lightweight gate does not replace a full notation-aware collision and staff-clearance visual QA.",
    }
