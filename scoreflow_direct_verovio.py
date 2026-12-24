#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Direct Verovio renderer that obeys encoded MusicXML system/page breaks.

The layout optimizer is the sole authority for line and page breaks. This
renderer does not run a second spacing or system-break optimizer. It converts
each Verovio SVG page to vector PDF and records its own layout diagnostics.
"""
from __future__ import annotations

import argparse
import io
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from lxml import etree


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _count_musicxml(source: Path) -> dict[str, int]:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.parse(str(source), parser).getroot()
    measures = [x for x in root.iter() if _local(x) == "measure"]
    notes = [x for x in root.iter() if _local(x) == "note"]
    pitches = [x for x in notes if any(_local(y) == "pitch" for y in x)]
    rests = [x for x in notes if any(_local(y) == "rest" for y in x)]
    lyrics = [x for x in root.iter() if _local(x) == "lyric"]
    return {
        "measures": len(measures),
        "note_rest_events": len(notes),
        "pitched_notes": len(pitches),
        "rests": len(rests),
        "lyric_elements": len(lyrics),
    }


def build_verovio_options(
    *,
    page_width_mm: float,
    page_height_mm: float,
    margin_mm: float,
    systems_per_page: int,
    text_font_alias: str = "ScoreFlowLyrics",
    text_font_file: str | None = None,
) -> dict[str, Any]:
    """Build deterministic options; encoded MusicXML controls system/page breaks."""
    if page_width_mm <= 0 or page_height_mm <= 0:
        raise ValueError("Page dimensions must be positive.")
    if margin_mm < 0 or 2 * margin_mm >= min(page_width_mm, page_height_mm):
        raise ValueError("Page margin is invalid for the selected page size.")
    if systems_per_page < 1:
        raise ValueError("systems_per_page must be at least 1.")
    # Verovio page dimensions use tenths of a millimetre (2100 x 2970 = A4).
    options = {
        "inputFrom": "musicxml",
        "breaks": "encoded",
        "pageWidth": int(round(page_width_mm * 10)),
        "pageHeight": int(round(page_height_mm * 10)),
        "pageMarginLeft": int(round(margin_mm * 10)),
        "pageMarginRight": int(round(margin_mm * 10)),
        "pageMarginTop": int(round(margin_mm * 10)),
        "pageMarginBottom": int(round(margin_mm * 10)),
        "systemMaxPerPage": int(systems_per_page),
        "adjustPageHeight": False,
        "adjustPageWidth": False,
        "justifyVertically": True,
        # Balanced/arranger layouts may justify a moderately short final system;
        # projection keeps a much shorter closing phrase compact.
        "minLastJustification": 0.48 if systems_per_page >= 4 else 0.62,
        "spacingDurDetection": True,
        "measureMinWidth": 18,
        "header": "none",
        "footer": "none",
        "mmOutput": True,
        "svgViewBox": True,
        "svgFormatRaw": True,
        "scale": 100,
        "fontText": text_font_alias,
        "lyricWordSpace": 1.6,
        "lyricHeightFactor": 1.15,
        "lyricVerseCollapse": False,
        "lyricNoStartHyphen": False,
    }
    if text_font_file:
        font_path = Path(text_font_file).expanduser()
        if not font_path.is_file():
            raise FileNotFoundError(f"Configured lyric font file does not exist: {font_path}")
        # fontAddTextAs is a repeatable Verovio OptionArray. The Python
        # toolkit requires a JSON/Python list even when registering one font.
        options["fontAddTextAs"] = [f"{text_font_alias}={font_path.resolve()}"]
    return options


def _discover_text_font_file(family: str, configured: str | None = None) -> Path:
    """Resolve an installed static font and fail rather than silently substituting."""
    if configured:
        path = Path(configured).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Configured lyric font file does not exist: {path}")
        return path.resolve()

    fc_match = shutil.which("fc-match")
    if fc_match:
        candidates = [family, "Liberation Sans Narrow", "DejaVu Sans Condensed"]
        for candidate_family in candidates:
            proc = subprocess.run(
                [fc_match, "-f", "%{family}|%{file}", f"{candidate_family}:style=Bold"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=5, check=False,
            )
            if proc.returncode != 0 or "|" not in proc.stdout:
                continue
            resolved_family, raw_path = proc.stdout.strip().split("|", 1)
            font_path = Path(raw_path)
            if not font_path.is_file():
                continue
            if candidate_family == family and family.casefold() not in resolved_family.casefold():
                continue
            # Register fallback faces under the requested MusicXML family alias.
            return font_path.resolve()

    known_paths = (
        "/usr/share/fonts/truetype/noto/NotoSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSansNarrow-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
    )
    for raw_path in known_paths:
        path = Path(raw_path)
        if path.is_file():
            return path.resolve()
    raise RuntimeError(
        "No registerable lyric font found. Install Noto Sans Condensed or Liberation Sans Narrow, "
        "or configure SCOREFLOW_LYRIC_FONT with a static TTF/OTF file."
    )


def render_musicxml_to_pdf(
    input_musicxml: str | Path,
    output_pdf: str | Path,
    *,
    page_width_mm: float = 406.4,
    page_height_mm: float = 228.6,
    margin_mm: float = 6.35,
    systems_per_page: int = 4,
    text_font_alias: str = "ScoreFlowLyrics",
    text_font_source_family: str = "Noto Sans Condensed",
    text_font_file: str | None = None,
    report_path: str | Path | None = None,
) -> dict[str, Any]:
    source = Path(input_musicxml)
    target = Path(output_pdf)
    if not source.is_file():
        raise FileNotFoundError(source)

    before_counts = _count_musicxml(source)
    resolved_font_path = _discover_text_font_file(text_font_source_family, text_font_file)
    options = build_verovio_options(
        page_width_mm=page_width_mm,
        page_height_mm=page_height_mm,
        margin_mm=margin_mm,
        systems_per_page=systems_per_page,
        text_font_alias=text_font_alias,
        text_font_file=str(resolved_font_path),
    )

    try:
        import verovio
    except ImportError as exc:
        raise RuntimeError(
            "Verovio Python package is unavailable. Install the pinned requirement from requirements.txt."
        ) from exc
    try:
        import cairosvg
    except ImportError as exc:
        raise RuntimeError("CairoSVG is required to convert Verovio SVG pages to vector PDF.") from exc
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError as exc:
        raise RuntimeError("pypdf is required to assemble the vector PDF pages.") from exc

    toolkit = verovio.toolkit()
    register_file = getattr(toolkit, "registerTextFontFile", None)
    register_buffer = getattr(toolkit, "registerTextFont", None)
    use_file_registration = callable(register_file)
    use_buffer_registration = not use_file_registration and callable(register_buffer)
    if use_file_registration or use_buffer_registration:
        # The font file is registered after setOptions because setOptions may
        # rebuild the option registry. Registering afterwards ensures that the
        # chosen family alias exists when the MusicXML importer starts.
        options.pop("fontAddTextAs", None)
    toolkit.setOptions(options)

    font_registration_method = None
    registered_font_family = ""
    if use_file_registration:
        registered_font_family = str(register_file(str(resolved_font_path), text_font_alias) or "")
        font_registration_method = "registerTextFontFile"
    elif use_buffer_registration:
        font_bytes = resolved_font_path.read_bytes()
        registered_font_family = str(register_buffer(font_bytes, len(font_bytes), text_font_alias) or "")
        font_registration_method = "registerTextFont"

    if font_registration_method and not registered_font_family:
        raise RuntimeError(
            f"Verovio could not register the lyric font file: {resolved_font_path}"
        )
    loaded = toolkit.loadFile(str(source))
    if loaded is False:
        raise RuntimeError("Verovio rejected the optimized MusicXML input.")
    page_count = int(toolkit.getPageCount())
    if page_count < 1:
        raise RuntimeError("Verovio returned zero pages.")

    writer = PdfWriter()
    page_reports = []
    svg_sizes = []
    for page_number in range(1, page_count + 1):
        svg = toolkit.renderToSVG(page_number)
        if not isinstance(svg, str) or "<svg" not in svg[:2000]:
            raise RuntimeError(f"Verovio returned invalid SVG for page {page_number}.")
        svg_buffer = io.BytesIO()
        cairosvg.svg2pdf(bytestring=svg.encode("utf-8"), write_to=svg_buffer)
        svg_buffer.seek(0)
        reader = PdfReader(svg_buffer)
        if len(reader.pages) != 1:
            raise RuntimeError(
                f"Verovio page {page_number} converted to {len(reader.pages)} PDF pages; expected exactly one."
            )
        page = reader.pages[0]
        writer.add_page(page)
        svg_sizes.append(len(svg.encode("utf-8")))
        page_reports.append({
            "page": page_number,
            "svg_bytes": svg_sizes[-1],
            "pdf_page_width_pt": round(float(page.mediabox.width), 2),
            "pdf_page_height_pt": round(float(page.mediabox.height), 2),
        })

    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as handle:
        writer.write(handle)
    final_reader = PdfReader(str(target))
    if len(final_reader.pages) != page_count:
        raise RuntimeError(
            f"PDF contains {len(final_reader.pages)} pages but Verovio reported {page_count}."
        )

    after_counts = _count_musicxml(source)
    if before_counts != after_counts:
        raise RuntimeError("MusicXML event counts changed during rendering; PDF export was aborted.")

    report = {
        "engine": "ScoreFlow Direct Verovio Renderer",
        "version": "1.0.0",
        "status": "PASS",
        "input_file": source.name,
        "output_file": target.name,
        "verovio_version": getattr(verovio, "__version__", "unknown"),
        "page_count": page_count,
        "page_size_mm": [page_width_mm, page_height_mm],
        "margin_mm": margin_mm,
        "systems_per_page_limit": systems_per_page,
        "layout_mode": "encoded",
        "layout_authority": "ScoreFlow Content-Aware Spacing Optimizer MusicXML print directives",
        "breaks_auto_recalculation": False,
        "musicxml_counts_before": before_counts,
        "musicxml_counts_after": after_counts,
        "musicxml_counts_preserved": before_counts == after_counts,
        "verovio_options": options,
        "text_font_alias": text_font_alias,
        "text_font_source_family": text_font_source_family,
        "text_font_file": str(resolved_font_path),
        "font_registration_method": font_registration_method or "fontAddTextAs_option_array",
        "registered_font_family": registered_font_family or text_font_alias,
        "pages": page_reports,
        "principles": [
            "Verovio is explicitly set to breaks=encoded; it does not decide new system/page breaks.",
            "The MusicXML remains the source of truth; this renderer never inserts or removes musical events.",
            "Every SVG page is converted to vector PDF and assembled without rasterizing the notation.",
            "The resulting PDF must pass independent PDF Visual QA before release.",
        ],
    }
    if report_path:
        report_file = Path(report_path)
        report_file.parent.mkdir(parents=True, exist_ok=True)
        report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Render optimized MusicXML with Verovio encoded breaks.")
    parser.add_argument("input_musicxml")
    parser.add_argument("--out", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--page-width-mm", type=float, default=406.4)
    parser.add_argument("--page-height-mm", type=float, default=228.6)
    parser.add_argument("--margin-mm", type=float, default=6.35)
    parser.add_argument("--systems-per-page", type=int, default=4)
    parser.add_argument("--text-font-alias", default="ScoreFlowLyrics")
    parser.add_argument("--text-font-source-family", default="Noto Sans Condensed")
    parser.add_argument("--text-font-file", default=None)
    args = parser.parse_args()
    try:
        report = render_musicxml_to_pdf(
            args.input_musicxml,
            args.out,
            page_width_mm=args.page_width_mm,
            page_height_mm=args.page_height_mm,
            margin_mm=args.margin_mm,
            systems_per_page=args.systems_per_page,
            text_font_alias=args.text_font_alias,
            text_font_source_family=args.text_font_source_family,
            text_font_file=args.text_font_file,
            report_path=args.report,
        )
        print(json.dumps({
            "status": report["status"],
            "page_count": report["page_count"],
            "layout_mode": report["layout_mode"],
            "breaks_auto_recalculation": report["breaks_auto_recalculation"],
        }, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
