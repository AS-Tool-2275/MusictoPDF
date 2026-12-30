"""Reproducible, non-destructive Python-native vs Verovio renderer benchmark."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import json
import time
from typing import Any

import pymupdf

from scoreflow.engraving.pdf_visual_qa import inspect_rendered_pdf
from scoreflow.engraving.python_renderer import render_score_pdf
from scoreflow.domain.models import ScoreDocument


def _semantic_digest(score: ScoreDocument) -> str:
    payload = json.dumps(score.to_dict(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(payload.encode("utf-8")).hexdigest()


def _render_verovio_pdf(musicxml_bytes: bytes) -> bytes:
    try:
        import verovio
    except ImportError as exc:
        raise RuntimeError("Verovio Python binding is not installed in this runtime.") from exc
    try:
        toolkit = verovio.toolkit()
        toolkit.setOptions({
            "pageWidth": 1600,
            "pageHeight": 900,
            "scale": 100,
            "adjustPageHeight": False,
            "breaks": "encoded",
            "header": "none",
            "footer": "none",
        })
        loaded = toolkit.loadData(musicxml_bytes.decode("utf-8"))
        if not loaded:
            raise RuntimeError("Verovio could not load the supplied MusicXML.")
        count = int(toolkit.getPageCount())
        if count < 1:
            raise RuntimeError("Verovio returned no pages.")
        output = pymupdf.open()
        try:
            for index in range(1, count + 1):
                svg = toolkit.renderToSVG(index)
                if not svg or "<svg" not in svg:
                    raise RuntimeError(f"Verovio did not return SVG for page {index}.")
                svg_doc = pymupdf.open(stream=svg.encode("utf-8"), filetype="svg")
                try:
                    one_page_pdf = svg_doc.convert_to_pdf()
                finally:
                    svg_doc.close()
                with pymupdf.open(stream=one_page_pdf, filetype="pdf") as page_doc:
                    output.insert_pdf(page_doc)
            return output.tobytes(garbage=4, deflate=True)
        finally:
            output.close()
    except Exception as exc:
        if isinstance(exc, RuntimeError):
            raise
        raise RuntimeError(f"Verovio render/conversion failed: {type(exc).__name__}: {exc}") from exc


def render_musicxml_source_preview(musicxml_bytes: bytes) -> tuple[bytes, dict[str, Any]]:
    """Render the original MusicXML through Verovio as a watermarked REVIEW preview.

    This path intentionally bypasses canonical import only to preserve a readable
    source preview for MusicXML features that the current typed model cannot yet
    represent. It is never release-ready and never produces a canonical ScoreDocument.
    """
    if not isinstance(musicxml_bytes, bytes) or not musicxml_bytes:
        raise ValueError("MusicXML preview requires non-empty bytes.")
    source_hash = sha256(musicxml_bytes).hexdigest()
    pdf_bytes = _render_verovio_pdf(musicxml_bytes)
    document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        page_sizes = []
        for page in document:
            rect = page.rect
            page_sizes.append([round(rect.width, 2), round(rect.height, 2)])
            page.insert_text(
                pymupdf.Point(18, rect.height - 18),
                "REVIEW PREVIEW — SOURCE MUSICXML NOT FULLY MODELED",
                fontsize=8,
                fontname="helv",
                color=(0.65, 0.05, 0.05),
                overlay=True,
            )
        marked_pdf = document.tobytes(garbage=4, deflate=True)
    finally:
        document.close()
    report = {
        "status": "REVIEW",
        "release_ready": False,
        "preview_only": True,
        "renderer": "Verovio direct MusicXML source preview",
        "layout_mode": "encoded",
        "source_musicxml_sha256": source_hash,
        "page_count": len(page_sizes),
        "page_sizes_pt": page_sizes,
        "page_ratios": [
            round(width / height, 5) if height else 0
            for width, height in page_sizes
        ],
        "semantic_validation": "NOT_RUN",
        "reason": (
            "Direct source preview is provided because the current canonical model "
            "does not yet support every source MusicXML presentation/playback construct."
        ),
        "watermark": "REVIEW PREVIEW — SOURCE MUSICXML NOT FULLY MODELED",
    }
    return marked_pdf, report


def benchmark_renderers(
    score: ScoreDocument,
    musicxml_bytes: bytes,
    *,
    expected_lyrics: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Render the same input through both backends and return comparative diagnostics.

    The benchmark never changes the selected renderer and never claims a backend
    passed when it was unavailable or failed. Both PDF outputs are independently
    inspected using the same QA function.
    """
    before = _semantic_digest(score)
    results: dict[str, Any] = {}
    python_pdf = None
    started = time.perf_counter()
    try:
        artifact = render_score_pdf(score)
        python_pdf = artifact.pdf_bytes
        results["python_native"] = {
            "status": "RENDERED",
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "pdf_bytes": len(python_pdf),
            "renderer_report": artifact.report,
            "visual_qa": inspect_rendered_pdf(python_pdf, expected_lyrics=expected_lyrics),
        }
    except Exception as exc:
        results["python_native"] = {
            "status": "FAILED",
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "error": f"{type(exc).__name__}: {exc}",
        }

    started = time.perf_counter()
    try:
        verovio_pdf = _render_verovio_pdf(musicxml_bytes)
        results["verovio"] = {
            "status": "RENDERED",
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "pdf_bytes": len(verovio_pdf),
            "visual_qa": inspect_rendered_pdf(verovio_pdf, expected_lyrics=expected_lyrics),
        }
    except Exception as exc:
        results["verovio"] = {
            "status": "UNAVAILABLE" if "not installed" in str(exc).lower() else "FAILED",
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
            "error": f"{type(exc).__name__}: {exc}",
        }

    after = _semantic_digest(score)
    results["semantic_integrity"] = {
        "before_sha256": before,
        "after_sha256": after,
        "preserved": before == after,
    }
    rendered = [name for name in ("python_native", "verovio") if results.get(name, {}).get("status") == "RENDERED"]
    results["comparison_status"] = "COMPLETE" if len(rendered) == 2 else "PARTIAL"
    results["rendered_backends"] = rendered
    results["selection"] = "NO_AUTOMATIC_SELECTION"
    results["note"] = (
        "Compare page count, 16:9 geometry, lyric extraction, raster integrity and manual notation review. "
        "A faster render is not automatically the better engraver."
    )
    return results
