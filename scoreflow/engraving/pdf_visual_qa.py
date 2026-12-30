"""Independent checks against the actual rendered PDF bytes (not layout-plan estimates)."""
from __future__ import annotations

import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory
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
    expected_system_count: int | None = None,
    expected_systems_per_page: Iterable[int] | None = None,
    expected_chords: Iterable[str] = (),
    require_advanced: bool = True,
) -> dict[str, Any]:
    """Run lightweight PDF checks plus optional archive-grade raster/text geometry QA."""
    if not isinstance(pdf_bytes, bytes) or not pdf_bytes.startswith(b"%PDF-"):
        return {"status": "FAIL", "release_ready": False, "blockers": ["Input is not a PDF byte stream."]}
    blockers: list[str] = []
    warnings: list[str] = []
    page_reports: list[dict[str, Any]] = []
    expected_lyric_values = tuple(expected_lyrics)
    expected_chord_values = tuple(expected_chords)
    expected = [value for value in (_normalize(item) for item in expected_lyric_values) if value]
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

    base_status = "FAIL" if blockers else "REVIEW" if warnings else "PASS"
    advanced_report: dict[str, Any]
    if not require_advanced:
        advanced_report = {"status": "NOT_REQUIRED", "release_ready": False}
    else:
        try:
            from scoreflow.engraving.advanced_pdf_visual_qa import inspect_pdf_layout
            with TemporaryDirectory(prefix="scoreflow_pdf_qa_") as temp_dir:
                pdf_path = Path(temp_dir) / "rendered_output.pdf"
                pdf_path.write_bytes(pdf_bytes)
                advanced_report = inspect_pdf_layout(
                    pdf_path,
                    expected_system_count=expected_system_count,
                    expected_systems_per_page=(
                        list(expected_systems_per_page)
                        if expected_systems_per_page is not None else None
                    ),
                    lyric_tokens=list(expected_lyric_values),
                    chord_tokens=list(expected_chord_values),
                    dpi=144,
                )
        except (ImportError, ModuleNotFoundError) as exc:
            advanced_report = {
                "status": "UNAVAILABLE",
                "release_ready": False,
                "error": f"Optional advanced QA dependencies are not installed: {exc}",
                "install_hint": "Install requirements-visual-qa.txt.",
            }
        except Exception as exc:
            advanced_report = {
                "status": "ERROR",
                "release_ready": False,
                "error": f"{type(exc).__name__}: {exc}",
            }

    advanced_status = str(advanced_report.get("status", "REVIEW")).upper()
    if base_status == "FAIL" or advanced_status == "FAIL":
        status = "FAIL"
    elif base_status != "PASS" or advanced_status != "PASS":
        status = "REVIEW"
    else:
        status = "PASS"
    combined_warnings = list(warnings)
    if advanced_status != "PASS":
        combined_warnings.append(
            "Advanced raster/text-geometry PDF QA did not PASS; release remains REVIEW."
        )
    return {
        "status": status,
        "release_ready": status == "PASS",
        "base_pdf_checks": {
            "status": base_status,
            "page_count": len(page_reports),
            "pages": page_reports,
            "expected_lyrics_count": len(expected),
            "missing_lyrics": warnings,
            "blockers": blockers,
        },
        "advanced_visual_qa": advanced_report,
        "advanced_visual_qa_required": require_advanced,
        "expected_system_count": expected_system_count,
        "expected_systems_per_page": (
            list(expected_systems_per_page)
            if expected_systems_per_page is not None else None
        ),
        "expected_chords_count": len(expected_chord_values),
        "warnings": combined_warnings,
        "scope": [
            "actual PDF page structure and aspect ratio",
            "downsampled raster non-blank check",
            "extractable text span page-edge bounds",
            "actual raster staff-system count and per-page layout",
            "lyric word gaps, staff clearance, lyric/chord separation and page-edge margins",
        ],
        "limitation": (
            "Advanced QA is a geometric signal, not a substitute for human review of "
            "musical symbols, pitches, durations, ties, accidentals or engraving quality."
        ),
    }
