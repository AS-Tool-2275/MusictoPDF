#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Direct Verovio renderer that obeys encoded MusicXML system/page breaks.

The layout optimizer remains the sole authority for line and page breaks.
This renderer does not choose or move breaks; it applies the optimizer's
residual inter-system clearance as a conservative Verovio spacing minimum,
then converts each SVG page to vector PDF and records layout diagnostics.
"""
from __future__ import annotations

import argparse
from collections import Counter
import io
import json
import math
import re
import shutil
import subprocess
import unicodedata
import sys
import tempfile
from pathlib import Path
from typing import Any

from lxml import etree


VEROVIO_TEXT_FONT_ALIAS = "Noto Sans Condensed"


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _child(node: etree._Element | None, name: str) -> etree._Element | None:
    if node is None:
        return None
    return next((child for child in node if _local(child) == name), None)


def _text(node: etree._Element | None, default: str = "") -> str:
    """Return stripped XML element text with a safe fallback."""
    if node is None:
        return default
    value = (node.text or "").strip()
    return value if value else default


def _musicxml_measure_start_print(measure: etree._Element) -> etree._Element | None:
    """Return a print directive that occurs before the first measure event."""
    event_names = {"note", "backup", "forward", "direction", "harmony"}
    for node in measure:
        if _local(node) in event_names:
            break
        if _local(node) == "print":
            return node
    return None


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
    text_font_family: str = "Noto Sans Condensed",
    lyric_font_size_pt: float = 32.95,
    font_line_height_em: float = 1.36,
) -> dict[str, Any]:
    """Build layout options using a registered Unicode-capable text-font alias."""
    if page_width_mm <= 0 or page_height_mm <= 0:
        raise ValueError("Page dimensions must be positive.")
    if margin_mm < 0 or 2 * margin_mm >= min(page_width_mm, page_height_mm):
        raise ValueError("Page margin is invalid for the selected page size.")
    if systems_per_page < 1:
        raise ValueError("systems_per_page must be at least 1.")
    from scoreflow_spacing_optimizer import _verovio_lyric_size, _verovio_lyric_height_factor

    return {
        "breaks": "encoded",
        # Verovio defaults to a Times-like text font even when lyric-font is
        # present in MusicXML. Use the exact alias registered from the Unicode
        # TTF so accents render consistently in lyrics and directions.
        "fontText": text_font_family,
        # Verovio uses lyricSize for internal spacing/layout and caps it at 8.
        # We post-apply the exact physical text size to SVG class=syl nodes.
        "lyricSize": _verovio_lyric_size(lyric_font_size_pt),
        "pageWidth": int(round(page_width_mm * 10)),
        "pageHeight": int(round(page_height_mm * 10)),
        "pageMarginLeft": int(round(margin_mm * 10)),
        "pageMarginRight": int(round(margin_mm * 10)),
        "pageMarginTop": int(round(margin_mm * 10)),
        "pageMarginBottom": int(round(margin_mm * 10)),
        "systemMaxPerPage": int(systems_per_page),
        # System/staff spacing is carried by the MEI scoreDef attributes
        # inserted after MusicXML import. Do not set global spacingStaff or
        # spacingSystem options here: Verovio gives explicit toolkit options
        # precedence over local scoreDef spacing and would collapse per-system
        # clearance to one global value.
        "adjustPageHeight": False,
        "adjustPageWidth": False,
        # Do not vertically stretch sparse pages: the source break plan
        # and per-system system-distance values own vertical placement.
        "justifyVertically": False,
        "minLastJustification": 0.48 if systems_per_page >= 4 else 0.62,
        "spacingDurDetection": True,
        "measureMinWidth": 18,
        "header": "auto",
        "footer": "none",
        "mmOutput": True,
        "svgViewBox": True,
        "svgFormatRaw": True,
        "svgTextEmbedFont": True,
        "scale": 100,
        # Keep a slightly wider physical gap between consecutive words.
        # PDF Visual QA requires at least 3 mm; the larger renderer-side
        # value absorbs font side-bearing and SVG-to-PDF calibration variance.
        "lyricWordSpace": 4.0,
        # Scale Verovio's internal lyric extents with the selected font size
        # and measured font line box. The 2027 default is a style reference,
        # not a score-specific calibration.
        "lyricHeightFactor": _verovio_lyric_height_factor(
            lyric_font_size_pt, font_line_height_em
        ),
        "lyricVerseCollapse": True,
        "lyricTopMinMargin": 3.5,
        "lyricNoStartHyphen": False,
    }


def _suppress_mei_lyric_extenders(mei_root: etree._Element) -> int:
    """Suppress underline connectors in the render-only MEI, not in MusicXML."""
    suppressed = 0
    for syllable in mei_root.iter():
        if _local(syllable) == "syl" and syllable.get("con") == "u":
            syllable.attrib.pop("con", None)
            suppressed += 1
    return suppressed


def _apply_musicxml_lyric_font_family(
    input_musicxml: str | Path,
    output_musicxml: str | Path,
    family_alias: str,
) -> Path:
    """Set a MusicXML family name matching the alias registered in Verovio."""
    source, target = Path(input_musicxml), Path(output_musicxml)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    tree = etree.parse(str(source), parser)
    root = tree.getroot()
    namespace = etree.QName(root).namespace

    def q(name: str) -> str:
        return f"{{{namespace}}}{name}" if namespace else name

    defaults = next((x for x in root if _local(x) == "defaults"), None)
    if defaults is None:
        defaults = etree.Element(q("defaults"))
        part_list = next((x for x in root if _local(x) == "part-list"), None)
        if part_list is None:
            root.insert(0, defaults)
        else:
            root.insert(list(root).index(part_list), defaults)

    lyric_font = next((x for x in defaults if _local(x) == "lyric-font"), None)
    if lyric_font is None:
        lyric_font = etree.SubElement(defaults, q("lyric-font"))
    lyric_font.set("font-family", family_alias)
    lyric_font.set("font-weight", "bold")

    # Explicitly style each text syllable too. MusicXML's formatted-text
    # component supports these print-style attributes; this avoids engines
    # that fail to apply the <defaults><lyric-font> fallback.
    lyric_font_size = lyric_font.get("font-size")
    for lyric in (x for x in root.iter() if _local(x) == "lyric"):
        for attribute in ("font-size", "font-family", "font-weight"):
            lyric.attrib.pop(attribute, None)
        for text_node in (x for x in lyric if _local(x) == "text"):
            text_node.set("font-family", family_alias)
            text_node.set("font-weight", "bold")
            if lyric_font_size:
                text_node.set("font-size", lyric_font_size)
    for text_node in root.iter():
        node_name = _local(text_node)
        # Preserve explicitly styled direction and credit text (for example,
        # chord symbols and titles). The registered alias is required for
        # lyric syllables; it must not overwrite unrelated source typography.
        if node_name in {"words", "credit-words"}:
            continue
        if "font-family" in text_node.attrib:
            text_node.set("font-family", family_alias)

    target.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    return target



def _register_verovio_text_font(
    toolkit: Any,
    font_path: str | Path,
    alias: str = VEROVIO_TEXT_FONT_ALIAS,
) -> tuple[str, str]:
    """Register one static text face and return its canonical family + API used."""
    path = Path(font_path).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Verovio text font file does not exist: {path}")

    register_file = getattr(toolkit, "registerTextFontFile", None)
    register_buffer = getattr(toolkit, "registerTextFont", None)
    if callable(register_file):
        canonical = str(register_file(str(path), alias) or "")
        method = "registerTextFontFile"
    elif callable(register_buffer):
        font_bytes = path.read_bytes()
        canonical = str(register_buffer(font_bytes, len(font_bytes), alias) or "")
        method = "registerTextFont"
    else:
        raise RuntimeError(
            "This Verovio build has no text-font registration method; "
            "a custom Unicode lyric font cannot be guaranteed."
        )
    if not canonical:
        raise RuntimeError(f"Verovio could not register text font {path.name!r} with alias {alias!r}.")
    return canonical, method


def _load_mei_with_registered_text_font(
    toolkit: Any,
    mei_xml: str,
    font_path: str | Path,
    *,
    expected_canonical_family: str,
    alias: str = VEROVIO_TEXT_FONT_ALIAS,
    options: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """Register the font after selecting MEI input but BEFORE parsing its lyric.fam.

    Verovio resolves scoreDef@lyric.fam during MEI import. Registering after
    loadData() is too late: the importer emits "Text font ... is not registered"
    while building the MEI document resource store.
    """
    if toolkit.setInputFrom("mei") is False:
        raise RuntimeError("Verovio rejected MEI as the normalized input format.")

    canonical, method = _register_verovio_text_font(toolkit, font_path, alias)
    if canonical != expected_canonical_family:
        raise RuntimeError(
            "The canonical text font changed across the MEI input transition: "
            f"{expected_canonical_family!r} -> {canonical!r}."
        )

    # MEI import constructs the initial page/system tree. Break, page-size,
    # and font options must therefore be configured before loadData(), not
    # only re-applied after the tree has already been laid out.
    if options:
        preload_options = {
            key: value
            for key, value in options.items()
            if key not in {"spacingStaff"}
        }
        options_loaded = _set_verovio_options(toolkit, preload_options)
        if options_loaded is False:
            raise RuntimeError(
                "Verovio rejected pre-import MEI page/font options. "
                f"Toolkit log: {toolkit.getLog()!r}"
            )

    loaded = toolkit.loadData(mei_xml)
    if loaded is False:
        raise RuntimeError(
            "Verovio could not import the normalized MEI after text-font registration. "
            f"Toolkit log: {toolkit.getLog()!r}"
        )
    return canonical, method


def _set_verovio_options(toolkit: Any, options: dict[str, Any]) -> Any:
    """Pass a native Python dictionary to the Verovio Python Toolkit."""
    return toolkit.setOptions(dict(options))


MUSICXML_NOTE_TYPE_VALUES = {
    "maxima", "long", "breve", "whole", "half", "quarter", "eighth",
    "16th", "32nd", "64th", "128th", "256th", "512th", "1024th",
}


def _musicxml_unresolved_note_types(source: str | Path) -> list[dict[str, Any]]:
    """Find visible non-grace notes whose MusicXML type cannot be rendered safely."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.parse(str(source), parser).getroot()
    issues: list[dict[str, Any]] = []
    for part_index, part in enumerate(
        (node for node in root if _local(node) == "part"), 1
    ):
        for measure_index, measure in enumerate(
            (node for node in part if _local(node) == "measure"), 1
        ):
            for note_index, note in enumerate(
                (node for node in measure if _local(node) == "note"), 1
            ):
                if _child(note, "grace") is not None:
                    continue
                is_hidden_rest = (
                    _child(note, "rest") is not None
                    and note.get("print-object") == "no"
                )
                # Hidden rests still carry timing and Verovio must map their
                # duration to a conventional MEI dur. QA may infer <type>
                # exactly while retaining print-object="no" and raw duration.
                note_type = _text(_child(note, "type"))
                if note_type not in MUSICXML_NOTE_TYPE_VALUES:
                    issues.append({
                        "part": part.get("id", str(part_index)),
                        "measure": measure.get("number", str(measure_index)),
                        "note_index": note_index,
                        "type": note_type or None,
                        "duration": _text(_child(note, "duration")),
                        "hidden_rest": is_hidden_rest,
                    })
    return issues


def _musicxml_lyric_texts(source: str | Path) -> list[str]:
    """Return every non-empty MusicXML lyric text token in document order."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.parse(str(source), parser).getroot()
    return [
        unicodedata.normalize("NFC", (node.text or "").strip())
        for lyric in (node for node in root.iter() if _local(node) == "lyric")
        for node in lyric
        if _local(node) == "text" and (node.text or "").strip()
    ]


def _font_missing_characters(font_path: str | Path, required_text: str) -> list[str]:
    """Check actual Unicode cmap coverage rather than trusting a family alias."""
    required = {
        ord(character)
        for character in unicodedata.normalize("NFC", required_text or "")
        if not character.isspace()
    }
    if not required:
        return []
    try:
        from fontTools.ttLib import TTFont
    except ImportError as exc:
        raise RuntimeError(
            "fontTools is required to verify Vietnamese font glyph coverage. "
            "Install the pinned application requirements."
        ) from exc

    font = TTFont(str(font_path), lazy=True)
    try:
        cmap: set[int] = set()
        for table in font["cmap"].tables:
            if table.isUnicode():
                cmap.update(table.cmap.keys())
    finally:
        font.close()
    missing = sorted(required - cmap)
    return [chr(codepoint) for codepoint in missing]


def _discover_text_font_file(
    family: str,
    configured: str | None = None,
    *,
    required_text: str = "",
) -> Path:
    """Resolve a static font and reject faces missing any required lyric glyph."""
    if configured:
        path = Path(configured).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"Configured lyric font file does not exist: {path}")
        missing = _font_missing_characters(path, required_text)
        if missing:
            sample = "".join(missing[:24])
            raise RuntimeError(
                f"Configured lyric font {path.name} is missing {len(missing)} "
                f"required Unicode glyph(s): {sample!r}. Choose a Vietnamese-capable TTF."
            )
        return path.resolve()

    checked: set[Path] = set()
    candidates: list[Path] = []

    # Prefer the intended Noto condensed bold face before fontconfig fallbacks.
    # Liberation Sans Narrow lacks several Vietnamese characters used in the
    # score (ư, ắ, ể, ố, ồ...), so a family-name match alone is insufficient.
    for raw_path in (
        "/usr/share/fonts/truetype/noto/NotoSans-CondensedBold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSans-Condensed.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSansNarrow-Bold.ttf",
    ):
        path = Path(raw_path)
        if path.is_file():
            candidates.append(path)

    fc_match = shutil.which("fc-match")
    if fc_match:
        for candidate_family in (
            family,
            "Noto Sans Condensed",
            "DejaVu Sans Condensed",
            "Liberation Sans Narrow",
        ):
            try:
                proc = subprocess.run(
                    [
                        fc_match,
                        "-f",
                        "%{family}|%{file}",
                        f"{candidate_family}:style=Bold",
                    ],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=5,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                continue
            if proc.returncode != 0 or "|" not in proc.stdout:
                continue
            _resolved_family, raw_path = proc.stdout.strip().split("|", 1)
            path = Path(raw_path)
            if path.is_file():
                # Never accept a regular-width Noto Sans fallback when the
                # requested profile is condensed. The full glyph coverage
                # check below is necessary but does not validate text width.
                family_and_file = f"{_resolved_family} {path.name}".casefold()
                if not any(marker in family_and_file for marker in ("condensed", "narrow")):
                    continue
                candidates.append(path)

    rejected: list[dict[str, Any]] = []
    for path in candidates:
        resolved = path.resolve()
        if resolved in checked:
            continue
        checked.add(resolved)
        missing = _font_missing_characters(resolved, required_text)
        if not missing:
            return resolved
        rejected.append({
            "file": resolved.name,
            "missing_glyphs": "".join(missing[:24]),
            "missing_count": len(missing),
        })

    raise RuntimeError(
        "No installed lyric font covers every required Vietnamese character. "
        f"Requested family={family!r}; rejected candidates={rejected!r}. "
        "Install fonts-noto-core or configure SCOREFLOW_LYRIC_FONT with a "
        "Vietnamese-capable static TTF/OTF file."
    )


def _svg_css_font_size_for_physical_points(
    view_box: str,
    *,
    font_size_pt: float,
    output_width_px: float,
) -> float:
    """Convert a physical PDF point size to SVG CSS pixels for a fixed output canvas.

    Verovio can emit an SVG whose viewBox uses a much larger internal
    coordinate space than its physical page dimensions. CairoSVG maps that
    viewBox onto the explicitly requested output canvas. A CSS-pixel font
    size written directly into that coordinate space is scaled down again.
    This conversion keeps the resulting PDF text at the requested point size.
    """
    values = (view_box or "").replace(",", " ").split()
    if len(values) != 4:
        raise ValueError(f"Invalid SVG viewBox: {view_box!r}")
    try:
        _min_x, _min_y, view_width, view_height = (float(value) for value in values)
    except ValueError as exc:
        raise ValueError(f"SVG viewBox contains non-numeric values: {view_box!r}") from exc
    if view_width <= 0 or view_height <= 0:
        raise ValueError(f"SVG viewBox dimensions must be positive: {view_box!r}")
    if font_size_pt <= 0:
        raise ValueError("Physical lyric font size must be positive.")
    if output_width_px <= 0:
        raise ValueError("SVG output width must be positive.")

    css_px_at_96_dpi = float(font_size_pt) * 96.0 / 72.0
    return css_px_at_96_dpi * view_width / float(output_width_px)


def _apply_lyric_svg_font_size(svg: str, font_size_css_px: float) -> tuple[str, int]:
    """Set an SVG CSS-pixel font size on lyric-only text (Verovio groups it as class=syl)."""
    if font_size_css_px <= 0:
        raise ValueError("SVG lyric font size must be positive.")
    root = etree.fromstring(svg.encode("utf-8"))
    lyric_groups = []
    for node in root.iter():
        classes = set((node.get("class") or "").split())
        if "syl" in classes:
            lyric_groups.append(node)

    styled_text_nodes = []
    value = f"{font_size_css_px:.4f}px"
    for group in lyric_groups:
        candidates = (
            [group]
            if _local(group) in {"text", "tspan"}
            else [
                child for child in group.iter()
                if _local(child) in {"text", "tspan"}
            ]
        )
        for text_node in candidates:
            # The CSS-pixel size is enlarged by the inverse viewBox scale.
            # CairoSVG then maps it to the exact requested physical font size.
            text_node.set("font-size", value)
            style = text_node.get("style")
            if style:
                # Replace any inherited inline font-size without relying on
                # regex escaping in this post-processing stage.
                declarations = [
                    declaration.strip()
                    for declaration in style.split(";")
                    if declaration.strip()
                    and not re.match(r"^font-size\s*:", declaration.strip(), flags=re.IGNORECASE)
                ]
                declarations.append(f"font-size:{value}")
                text_node.set("style", ";".join(declarations))
            styled_text_nodes.append(text_node)

    if not styled_text_nodes:
        raise RuntimeError(
            "Verovio SVG has no text nodes inside class=syl lyric groups; "
            "refusing to export with an unverified lyric point size."
        )
    return etree.tostring(root, encoding="unicode"), len(styled_text_nodes)


def _normalize_lyric_match_text(value: str) -> str:
    return "".join(
        unicodedata.normalize("NFC", value or "").casefold().split()
    )


def _extract_svg_lyric_texts(svg: str) -> list[str]:
    """Read the lyric syllable strings from Verovio's SVG class=syl groups."""
    root = etree.fromstring(svg.encode("utf-8"))
    values: list[str] = []
    seen: set[str] = set()
    for node in root.iter():
        if "syl" not in set((node.get("class") or "").split()):
            continue
        value = "".join(node.itertext()).strip()
        key = _normalize_lyric_match_text(value)
        if key and key not in seen:
            seen.add(key)
            values.append(value)
    return values


def _extract_svg_lyric_occurrences(svg: str) -> list[str]:
    """Return every visible lyric syllable occurrence from one rendered SVG page."""
    root = etree.fromstring(svg.encode("utf-8"))
    values: list[str] = []
    for node in root.iter():
        if "syl" not in set((node.get("class") or "").split()):
            continue
        value = "".join(node.itertext()).strip()
        if value:
            values.extend(token for token in value.split() if token)
    return values


def _extract_svg_text_content(svg: str) -> list[str]:
    """Return rendered text/tspan content from a Verovio SVG page."""
    root = etree.fromstring(svg.encode("utf-8"))
    return [
        value
        for node in root.iter()
        if _local(node) in {"text", "tspan"}
        and (value := "".join(node.itertext()).strip())
    ]


def _convert_svg_page_to_pdf_bytes(
    svg: str,
    *,
    output_width_px: float,
    output_height_px: float,
) -> bytes:
    """Convert one SVG page to a vector PDF on the requested physical canvas."""
    import cairosvg

    buffer = io.BytesIO()
    cairosvg.svg2pdf(
        bytestring=svg.encode("utf-8"),
        write_to=buffer,
        output_width=output_width_px,
        output_height=output_height_px,
    )
    return buffer.getvalue()


def _measure_pdf_lyric_font_sizes(
    pdf_bytes: bytes,
    expected_lyric_texts: list[str],
) -> list[float]:
    """Measure actual PDF text-span sizes for syllables known to be lyrics.

    SVG class information is not retained by PDF, so the known syllable
    strings are matched against extracted PDF text. A missing match is a hard
    verification failure rather than silently claiming the target size passed.
    """
    import pymupdf as fitz

    expected = {
        _normalize_lyric_match_text(value)
        for value in expected_lyric_texts
        if _normalize_lyric_match_text(value)
    }
    if not expected:
        raise RuntimeError("The Verovio SVG contains no extractable lyric syllables.")

    measured: list[float] = []
    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        for page in document:
            for block in page.get_text("dict").get("blocks", []):
                for line in block.get("lines", []):
                    for span in line.get("spans", []):
                        text = _normalize_lyric_match_text(span.get("text", ""))
                        if not text:
                            continue
                        matches = (
                            text in expected
                            or any(
                                lyric in text or (len(text) >= 2 and text in lyric)
                                for lyric in expected
                            )
                        )
                        if matches:
                            size = float(span.get("size", 0.0))
                            if size > 0:
                                measured.append(size)
    if not measured:
        sample = expected_lyric_texts[:8]
        raise RuntimeError(
            "Could not verify lyric text size from the vector PDF. "
            f"Expected lyric samples: {sample!r}"
        )
    return measured


def _calibrate_svg_lyric_size_to_pdf(
    svg: str,
    *,
    target_pdf_pt: float,
    initial_svg_css_px: float,
    output_width_px: float,
    output_height_px: float,
    max_attempts: int = 4,
) -> tuple[str, bytes, int, float, list[dict[str, float]]]:
    """Calibrate against actual text metrics in the vector PDF.

    Verovio may apply nested group transforms that are not represented by the
    root viewBox alone. Measure the PDF text after CairoSVG conversion and
    adjust only lyric SVG font-size until the physical size reaches the target.
    """
    if target_pdf_pt <= 0 or initial_svg_css_px <= 0:
        raise ValueError("Target PDF and initial SVG lyric sizes must be positive.")
    lyric_texts = _extract_svg_lyric_texts(svg)
    if not lyric_texts:
        raise RuntimeError("Verovio SVG contains no text in class=syl lyric groups.")

    current_size = float(initial_svg_css_px)
    styled_count = 0
    attempts: list[dict[str, float]] = []
    tolerance_pt = max(0.25, target_pdf_pt * 0.01)

    for attempt in range(1, max_attempts + 1):
        svg, styled_count = _apply_lyric_svg_font_size(svg, current_size)
        pdf_bytes = _convert_svg_page_to_pdf_bytes(
            svg,
            output_width_px=output_width_px,
            output_height_px=output_height_px,
        )
        measurements = _measure_pdf_lyric_font_sizes(pdf_bytes, lyric_texts)
        ordered = sorted(measurements)
        median_size = (
            ordered[len(ordered) // 2]
            if len(ordered) % 2
            else (ordered[len(ordered) // 2 - 1] + ordered[len(ordered) // 2]) / 2.0
        )
        attempts.append({
            "attempt": float(attempt),
            "svg_font_size_css_px": round(current_size, 4),
            "measured_pdf_font_size_pt": round(median_size, 4),
        })
        if abs(median_size - target_pdf_pt) <= tolerance_pt:
            return svg, pdf_bytes, styled_count, median_size, attempts

        if median_size <= 0:
            raise RuntimeError("PDF reported a non-positive lyric font size.")
        correction = target_pdf_pt / median_size
        if correction < 0.01 or correction > 1000:
            raise RuntimeError(
                "PDF lyric font calibration produced an implausible correction "
                f"factor ({correction:.4f}); measured {median_size:.4f} pt "
                f"against {target_pdf_pt:.4f} pt."
            )
        current_size *= correction
        if current_size > 1_000_000:
            raise RuntimeError("Calibrated SVG lyric font size exceeded the safety limit.")

    last = attempts[-1] if attempts else {}
    raise RuntimeError(
        "Vector PDF lyric font size did not converge to the requested physical size. "
        f"Target={target_pdf_pt:.2f} pt; last measurement={last!r}."
    )




def _apply_mei_lyric_row_offsets(
    mei_root: etree._Element,
    *,
    lyric_font_size_pt: float,
    musicxml_source: str | Path,
    font_path: str | Path | None = None,
    baseline_shift_pt: float | None = None,
) -> dict[str, Any]:
    """Place imported MEI lyrics using font metrics and local verse ordering.

    MusicXML default-y is not honored consistently by Verovio's MEI import,
    so this render-only adapter uses <syl vo>. The baseline clearance and row
    pitch are derived from the selected font's measured line box. Verse rows
    are ranked within their own score/section/staff, rather than assuming that
    lyric numbers are consecutive or begin at 1 (e.g. a chorus numbered 4).
    No lyric content or note linkage is changed.
    """
    from scoreflow_spacing_optimizer import (
        _verovio_default_row_pitch_pt,
        LYRIC_BASELINE_CLEARANCE_LINE_HEIGHT_RATIO,
        LYRIC_ROW_GAP_PT,
        _font_vertical_metrics,
    )

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    music_root = etree.parse(str(musicxml_source), parser).getroot()
    scaling = next((node for node in music_root.iter() if _local(node) == "scaling"), None)
    mm = float(_text(_child(scaling, "millimeters"), "7")) if scaling is not None else 7.0
    tenths = float(_text(_child(scaling, "tenths"), "40")) if scaling is not None else 40.0
    points_per_tenth = 72.0 * (mm / max(tenths, 1e-6)) / 25.4
    points_per_mei_unit = points_per_tenth * 5.0
    if points_per_mei_unit <= 0:
        raise ValueError("MusicXML scaling produced an invalid MEI lyric offset unit.")

    font_metrics = _font_vertical_metrics(str(font_path) if font_path else None, lyric_font_size_pt)
    font_line_height_pt = float(font_metrics["line_height_pt"])
    baseline_shift_pt_scaled = (
        float(baseline_shift_pt)
        if baseline_shift_pt is not None
        else font_line_height_pt * LYRIC_BASELINE_CLEARANCE_LINE_HEIGHT_RATIO
    )
    target_row_pitch_pt = font_line_height_pt + LYRIC_ROW_GAP_PT
    default_row_pitch_pt = _verovio_default_row_pitch_pt(
        lyric_font_size_pt,
        float(font_metrics["line_height_em"]),
    )
    extra_row_pitch_pt = max(0.0, target_row_pitch_pt - default_row_pitch_pt)
    baseline_shift_units = baseline_shift_pt_scaled / points_per_mei_unit
    row_pitch_extra_units = extra_row_pitch_pt / points_per_mei_unit

    syllables = [
        node for node in mei_root.iter()
        if _local(node) == "syl" and "".join(node.itertext()).strip()
    ]

    def _ancestor(node: etree._Element, tag_name: str) -> etree._Element | None:
        return next(
            (parent for parent in node.iterancestors() if _local(parent) == tag_name),
            None,
        )

    def _verse_number(syllable: etree._Element) -> str:
        verse = _ancestor(syllable, "verse")
        return verse.get("n", "1") if verse is not None else "1"

    def _context(
        syllable: etree._Element,
    ) -> tuple[
        tuple[etree._Element | None, etree._Element | None, str],
        etree._Element | None,
        etree._Element | None,
    ]:
        score_node = _ancestor(syllable, "score")
        section_node = _ancestor(syllable, "section")
        staff_node = _ancestor(syllable, "staff")
        staff_number = staff_node.get("n", "1") if staff_node is not None else "1"
        # lxml element proxies can be recreated between independent tree
        # iterations, so id(element) is not a stable grouping key. The element
        # nodes themselves are hashable and retain XML identity/equality.
        return (score_node, section_node, staff_number), section_node, staff_node

    def _verse_sort_key(value: str) -> tuple[int, int | str]:
        try:
            return (0, int(value))
        except (TypeError, ValueError):
            return (1, str(value).casefold())

    group_verses: dict[tuple[etree._Element | None, etree._Element | None, str], set[str]] = {}
    for syllable in syllables:
        group_key, section_node, staff_node = _context(syllable)
        group_verses.setdefault(group_key, set()).add(_verse_number(syllable))

    row_rank_by_group = {
        group_key: {
            verse_number: rank
            for rank, verse_number in enumerate(sorted(numbers, key=_verse_sort_key))
        }
        for group_key, numbers in group_verses.items()
    }

    adjusted = 0
    row_offsets: dict[str, float] = {}
    samples: list[dict[str, Any]] = []
    for syllable in syllables:
        group_key, section_node, staff_node = _context(syllable)
        verse_number = _verse_number(syllable)
        row_index = row_rank_by_group[group_key][verse_number]
        try:
            existing_vo = float(syllable.get("vo", "0"))
        except (TypeError, ValueError):
            existing_vo = 0.0
        # MEI positive vo moves syllables upward; subtracting a positive amount
        # moves each row down. The offset scales with the selected font metrics.
        offset = existing_vo - baseline_shift_units - row_index * row_pitch_extra_units
        syllable.set("vo", f"{offset:.3f}")
        adjusted += 1
        score_node = _ancestor(syllable, "score")
        score_label = (
            score_node.get("{http://www.w3.org/XML/1998/namespace}id")
            or score_node.get("n", "score")
            if score_node is not None else "score"
        )
        section_label = (
            section_node.get("{http://www.w3.org/XML/1998/namespace}id")
            or section_node.get("n", "section")
            if section_node is not None else "section"
        )
        group_label = (
            f"score={score_label};section={section_label};"
            f"staff={staff_node.get('n', '1') if staff_node is not None else '1'}"
        )
        row_offsets[f"{group_label};verse={verse_number}"] = round(
            -baseline_shift_units - row_index * row_pitch_extra_units, 3
        )
        if len(samples) < 24:
            samples.append({
                "text": "".join(syllable.itertext()).strip(),
                "verse_number": verse_number,
                "row_index": row_index,
                "staff": staff_node.get("n", "1") if staff_node is not None else "1",
                "section_id": (
                    section_node.get("{http://www.w3.org/XML/1998/namespace}id")
                    if section_node is not None else None
                ),
                "vo": round(offset, 3),
            })

    return {
        "engine": "ScoreFlow MEI Font-Metric Lyric Row Positioning",
        "version": "2.0.0",
        "status": "PASS" if adjusted else "SKIPPED",
        "syllables_adjusted": adjusted,
        "font_metrics": font_metrics,
        "points_per_mei_unit": round(points_per_mei_unit, 4),
        "baseline_shift_pt": round(baseline_shift_pt_scaled, 2),
        "baseline_shift_mei_units": round(baseline_shift_units, 3),
        "default_row_pitch_pt": round(default_row_pitch_pt, 2),
        "target_row_pitch_pt": round(target_row_pitch_pt, 2),
        "extra_row_pitch_pt": round(extra_row_pitch_pt, 2),
        "extra_row_pitch_mei_units": round(row_pitch_extra_units, 3),
        "verse_groups": len(group_verses),
        "row_offsets_mei_units": row_offsets,
        "samples": samples,
        "musicxml_content_changed": False,
    }

def _apply_mei_system_spacing(
    mei_root: etree._Element,
    musicxml_source: str | Path | None = None,
    *,
    lyric_font_size_pt: float = 32.95,
    font_path: str | Path | None = None,
) -> dict[str, Any]:
    """Transfer MusicXML inter-system geometry into the MEI layout.

    MusicXML system-distance is measured from the previous system's bottom
    staff line to the receiving system's top staff line. The previous system's
    lyric block already occupies part of that vertical envelope, so the
    remaining physical clearance is calculated in millimeters for QA and
    converted to numeric MEI units on the receiving system's scoreDef.
    Verovio 6.5.0 does not consistently reflect local scoreDef spacing in
    final layout; render_musicxml_to_pdf therefore also applies a conservative
    global spacingSystem minimum derived from the largest per-system residual
    gap.
    """
    from scoreflow_spacing_optimizer import (
        _font_vertical_metrics,
        _lyric_vertical_metrics,
        _lowest_note_y_tenths,
    )

    removed = 0
    updated = 0
    inserted = 0
    warnings: list[str] = []
    per_system_spacing: list[dict[str, Any]] = []

    for parent in mei_root.iter():
        for node in list(parent):
            if _local(node) == "scoreDef" and node.get("type") in {
                "scoreflow-layout",
                "scoreflow-system-spacing",
            }:
                parent.remove(node)
                removed += 1

    score_defs = [node for node in mei_root.iter() if _local(node) == "scoreDef"]
    for score_def in score_defs:
        score_def.set("spacing.system", "0")
        updated += 1

    if musicxml_source is None:
        return {
            "engine": "ScoreFlow MEI Per-System Spacing",
            "version": "1.3.0",
            "status": "REVIEW",
            "system_spacing_mode": "source_musicxml_required",
            "spacing_system_maximum_value_mm": 0.0,
            "spacing_unit": "mm",
            "score_defs_updated": updated,
            "score_defs_inserted": 0,
            "stale_scoreflow_layout_defs_removed": removed,
            "warnings": ["MusicXML source is required to map encoded system distances."],
            "per_system_spacing": [],
            "musicxml_content_changed": False,
        }

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    music_root = etree.parse(str(musicxml_source), parser).getroot()
    parts = [node for node in music_root if _local(node) == "part"]
    part_measures = [
        [node for node in part if _local(node) == "measure"]
        for part in parts
    ]
    if not part_measures or not part_measures[0]:
        warnings.append("MusicXML has no part/measure inventory for system-spacing mapping.")
    elif any(len(items) != len(part_measures[0]) for items in part_measures[1:]):
        warnings.append("MusicXML parts have different measure counts; system starts cannot be mapped safely.")

    music_measures = part_measures[0] if part_measures else []
    mei_measures = [node for node in mei_root.iter() if _local(node) == "measure"]
    if music_measures and len(mei_measures) != len(music_measures):
        warnings.append(
            "MusicXML/MEI measure counts differ "
            f"({len(music_measures)} vs {len(mei_measures)}); local spacing was not applied."
        )

    if warnings:
        return {
            "engine": "ScoreFlow MEI Per-System Spacing",
            "version": "1.3.0",
            "status": "REVIEW",
            "system_spacing_mode": "musicxml_system_distance_residual_gap_mm",
            "spacing_system_maximum_value_mm": 0.0,
            "spacing_unit": "mm",
            "score_defs_updated": updated,
            "score_defs_inserted": 0,
            "stale_scoreflow_layout_defs_removed": removed,
            "warnings": warnings,
            "per_system_spacing": [],
            "musicxml_content_changed": False,
        }

    defaults = _child(music_root, "defaults")
    scaling = _child(defaults, "scaling") if defaults is not None else None
    default_system_layout = (
        _child(defaults, "system-layout") if defaults is not None else None
    )
    default_system_distance_node = (
        _child(default_system_layout, "system-distance")
        if default_system_layout is not None else None
    )
    scaling_mm = float(_text(_child(scaling, "millimeters"), "7")) if scaling is not None else 7.0
    scaling_tenths = float(_text(_child(scaling, "tenths"), "40")) if scaling is not None else 40.0
    if (
        not math.isfinite(scaling_mm)
        or not math.isfinite(scaling_tenths)
        or scaling_mm <= 0
        or scaling_tenths <= 0
    ):
        warnings.append("MusicXML scaling is invalid; cannot convert system-distance to MEI units.")
        points_per_tenth = 0.0
        mei_unit_mm = 0.0
    else:
        points_per_tenth = 72.0 * (scaling_mm / scaling_tenths) / 25.4
        # One Verovio MEI unit is half a MusicXML staff-space (five tenths).
        mei_unit_mm = (scaling_mm / scaling_tenths) * 5.0

    if warnings:
        return {
            "engine": "ScoreFlow MEI Per-System Spacing",
            "version": "1.3.0",
            "status": "REVIEW",
            "system_spacing_mode": "musicxml_system_distance_residual_gap_mm",
            "spacing_system_maximum_value_mm": 0.0,
            "spacing_unit": "mm",
            "score_defs_updated": updated,
            "score_defs_inserted": 0,
            "stale_scoreflow_layout_defs_removed": removed,
            "warnings": warnings,
            "per_system_spacing": [],
            "musicxml_content_changed": False,
        }

    font_metrics = _font_vertical_metrics(
        str(font_path) if font_path else None,
        lyric_font_size_pt,
    )
    font_line_height_pt = float(font_metrics["line_height_pt"])
    previous_system_start = 0
    for measure_index, music_measure in enumerate(music_measures):
        print_node = _musicxml_measure_start_print(music_measure)
        if print_node is None:
            continue
        is_page_start = print_node.get("new-page") == "yes"
        is_system_start = print_node.get("new-system") == "yes" or is_page_start
        if not is_system_start:
            continue
        if measure_index >= len(mei_measures):
            warnings.append(f"MEI measure missing at system start {measure_index + 1}.")
            continue

        if is_page_start:
            spacing_system_value = "0"
            distance_mm = None
            terminal_below_staff_mm = 0.0
            gap_after_mm = 0.0
        else:
            system_layout = _child(print_node, "system-layout")
            distance_node = (
                _child(system_layout, "system-distance")
                if system_layout is not None else None
            )
            distance_source = "print_system_layout"
            if distance_node is None or not _text(distance_node):
                distance_node = default_system_distance_node
                distance_source = "defaults_system_layout"
            if distance_node is None or not _text(distance_node):
                warnings.append(
                    f"System start measure {measure_index + 1} has no per-system or default system-distance."
                )
                continue
            try:
                distance_tenths = float(_text(distance_node))
            except (TypeError, ValueError):
                warnings.append(
                    f"System start measure {measure_index + 1} has an invalid system-distance."
                )
                continue
            if not math.isfinite(distance_tenths) or distance_tenths < 0:
                warnings.append(
                    f"System start measure {measure_index + 1} has a non-finite or negative system-distance."
                )
                continue
            distance_mm = distance_tenths * scaling_mm / scaling_tenths
            verse_numbers_by_staff: dict[str, set[str]] = {}
            for measure in music_measures[previous_system_start:measure_index]:
                for note in (node for node in measure if _local(node) == "note"):
                    staff_number = _text(_child(note, "staff"), "1")
                    for lyric in (node for node in note if _local(node) == "lyric"):
                        if _text(_child(lyric, "text")):
                            verse_numbers_by_staff.setdefault(staff_number, set()).add(
                                lyric.get("number", "1")
                            )

            terminal_candidates = []
            for staff_number, verse_numbers in verse_numbers_by_staff.items():
                lowest_note = _lowest_note_y_tenths(
                    music_measures,
                    previous_system_start,
                    measure_index,
                    staff_number=staff_number,
                )
                metrics = _lyric_vertical_metrics(
                    len(verse_numbers),
                    lyric_font_size_pt,
                    lowest_note_y_tenths=lowest_note,
                    points_per_tenth=points_per_tenth,
                    font_line_height_pt=font_line_height_pt,
                )
                terminal_candidates.append(
                    float(metrics["terminal_height_mm"])
                    - float(metrics["staff_height_mm"])
                )
            terminal_below_staff_mm = max(terminal_candidates, default=0.0)
            if not math.isfinite(terminal_below_staff_mm) or not math.isfinite(distance_mm):
                warnings.append(
                    f"System start measure {measure_index + 1} has non-finite spacing geometry."
                )
                continue
            gap_after_mm = distance_mm - terminal_below_staff_mm
            if gap_after_mm < -0.75:
                warnings.append(
                    "Encoded system-distance is smaller than the prior system's "
                    f"measured lyric block at measure {measure_index + 1} "
                    f"({distance_mm:.2f} mm vs {terminal_below_staff_mm:.2f} mm)."
                )
                gap_after_mm = 0.0
            gap_after_mm = max(0.0, gap_after_mm)
            # The remaining physical gap is reported in mm, while MEI
            # scoreDef@spacing.system must use Verovio virtual units here.
            # Keep both values explicit so the MEI parser does not silently
            # reject a real-world unit suffix that this Verovio build cannot
            # consume for this attribute.
            spacing_system_units = max(
                0,
                int(math.ceil(gap_after_mm / mei_unit_mm - 1e-6)),
            )
            spacing_system_value = str(spacing_system_units)

        # Attach the local MEI score definition at the same boundary that
        # carries MusicXML's <print new-system/new-page>. This allows the
        # receiving system's layout to consume the distance metadata directly.
        spacing_owner_start = measure_index
        if not is_page_start:
            spacing_owner_measure = mei_measures[spacing_owner_start]
            parent = spacing_owner_measure.getparent()
            if parent is None:
                warnings.append(
                    f"MEI measure {spacing_owner_start + 1} has no parent for local scoreDef."
                )
            else:
                namespace = etree.QName(mei_root).namespace
                qname = f"{{{namespace}}}scoreDef" if namespace else "scoreDef"
                local_score_def = etree.Element(qname)
                local_score_def.set("type", "scoreflow-system-spacing")
                local_score_def.set("spacing.system", spacing_system_value)
                parent.insert(parent.index(spacing_owner_measure), local_score_def)
                inserted += 1

        per_system_spacing.append({
            "spacing_owner_system_start_measure_1based": spacing_owner_start + 1,
            "receiving_system_start_measure_1based": measure_index + 1,
            "previous_system_start_measure_1based": previous_system_start + 1,
            "page_start": is_page_start,
            "encoded_system_distance_mm": (
                round(distance_mm, 2) if distance_mm is not None else None
            ),
            "system_distance_source": (
                distance_source if distance_mm is not None else "page_break"
            ),
            "previous_lyric_terminal_below_staff_mm": round(terminal_below_staff_mm, 2),
            "required_gap_after_lyrics_mm": round(gap_after_mm, 2),
            "spacing_system_value": spacing_system_value,
            "spacing_system_value_mei_units": int(spacing_system_value),
            "spacing_system_value_mm": round(gap_after_mm, 2),
            "spacing_semantics": (
                "residual_gap_after_previous_system_content_from_musicxml_system_distance"
            ),
            "spacing_owner_semantics": "scoreDef_at_receiving_system_break_controls_gap_from_previous_system",
        })
        previous_system_start = measure_index

    maximum_spacing_mm = max(
        (item["spacing_system_value_mm"] for item in per_system_spacing),
        default=0.0,
    )
    return {
        "engine": "ScoreFlow MEI Per-System Spacing",
        "version": "1.3.0",
        "status": "PASS" if not warnings else "REVIEW",
        "system_spacing_mode": "musicxml_system_distance_residual_gap_mm",
        "spacing_system_maximum_value_mm": round(maximum_spacing_mm, 2),
        "spacing_unit": "mm",
        "mei_unit_mm": round(mei_unit_mm, 4),
        "spacing_staff_default_mei_units": 12,
        "score_defs_updated": updated,
        "score_defs_inserted": inserted,
        "stale_scoreflow_layout_defs_removed": removed,
        "warnings": warnings,
        "per_system_spacing": per_system_spacing,
        "font_metrics": font_metrics,
        "musicxml_content_changed": False,
    }

def _suppress_mei_semantic_harmonies(root: etree._Element) -> dict[str, int]:
    """Suppress only MEI harmonies that already have an explicit chord-text direction.

    MusicXML remains unchanged and retains semantic harmony. Verovio was
    rendering both the imported <harm> and our Unicode-safe <dir>, producing
    doubled labels such as DDm/CC and fallback accidental boxes. Remove only
    the intermediate MEI <harm> when the same measure has a chord-like <dir>;
    unlabelled semantic harmonies remain renderable.
    """
    chord_pattern = re.compile(
        r"^[A-G](?:b|#)?(?:maj7|M7|m7b5|dim7|sus2|sus4|min7|m7|min|m|dim|aug|7|6|maj|M)?"
        r"(?:/[A-G](?:b|#)?)?$"
    )
    removed = 0
    preserved = 0
    harmonies = [node for node in root.iter() if _local(node) == "harm"]
    for harmony in harmonies:
        measure = harmony.getparent()
        while measure is not None and _local(measure) != "measure":
            measure = measure.getparent()
        has_visible_chord_direction = False
        if measure is not None:
            for direction in (node for node in measure.iter() if _local(node) == "dir"):
                label = "".join(direction.itertext()).strip()
                if chord_pattern.fullmatch(label):
                    has_visible_chord_direction = True
                    break
        if has_visible_chord_direction:
            parent = harmony.getparent()
            if parent is not None:
                parent.remove(harmony)
                removed += 1
        else:
            preserved += 1
    return {
        "removed_duplicate_harmonies": removed,
        "preserved_unlabelled_harmonies": preserved,
    }


def _musicxml_title_and_composer(source: str | Path) -> tuple[str | None, str | None]:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.parse(str(source), parser).getroot()
    work = next((node for node in root if _local(node) == "work"), None)
    work_title = _child(work, "work-title") if work is not None else None
    movement_title = next(
        (node for node in root if _local(node) == "movement-title"),
        None,
    )
    placeholder_titles = {
        "interpreted score",
        "untitled",
        "unknown",
        "unknown title",
        "score",
        "musicxml score",
    }
    title = ""
    for candidate in (work_title, movement_title):
        candidate_text = (candidate.text or "").strip() if candidate is not None else ""
        if candidate_text and candidate_text.casefold() not in placeholder_titles:
            title = candidate_text
            break
    identification = next(
        (node for node in root if _local(node) == "identification"),
        None,
    )
    identification_children = (
        list(identification) if identification is not None else []
    )
    composer_node = next(
        (
            node for node in identification_children
            if _local(node) == "creator" and node.get("type") == "composer"
        ),
        None,
    )
    composer = (composer_node.text or "").strip() if composer_node is not None else ""
    return title or None, composer or None


def _pdf_content_verification(
    pdf_path: str | Path,
    expected_lyric_texts: list[str],
    expected_title: str | None,
    rendered_svg_lyric_texts: list[str] | None = None,
    rendered_svg_texts: list[str] | None = None,
) -> dict[str, Any]:
    """Verify lyrics against the rendered SVG; report PDF text extraction separately.

    SVG is the renderer's actual vector drawing source and is authoritative for
    visible lyric content. PDF text extraction is a secondary diagnostic because
    embedded/subset fonts may render correctly while exposing incomplete ToUnicode
    mappings to text extractors.
    """
    import pymupdf as fitz

    def normalize(value: str) -> str:
        return unicodedata.normalize("NFC", value or "").strip().casefold()

    def normalize_token(value: str) -> str:
        return "".join(
            character
            for character in normalize(value)
            if not unicodedata.category(character).startswith("P")
            and character != "\u00ad"
        )

    def token_counter(values: list[str]) -> Counter[str]:
        result: Counter[str] = Counter()
        for value in values:
            for raw_token in re.findall(r"\S+", normalize(value)):
                token = normalize_token(raw_token)
                if token:
                    result[token] += 1
        return result

    expected = token_counter(expected_lyric_texts)
    rendered_svg = token_counter(rendered_svg_lyric_texts or [])
    actual_pdf: Counter[str] = Counter()
    all_text_parts: list[str] = []
    with fitz.open(pdf_path) as document:
        for page in document:
            all_text_parts.append(page.get_text())
            for word in page.get_text("words"):
                token = normalize_token(str(word[4]))
                if token:
                    actual_pdf[token] += 1

    missing_svg = expected - rendered_svg
    missing_pdf = expected - actual_pdf
    title_normalized = normalize(expected_title or "")
    pdf_text_normalized = normalize(" ".join(all_text_parts))
    svg_text_normalized = normalize(" ".join(rendered_svg_texts or []))
    title_expected = bool(title_normalized)
    if title_expected:
        svg_title_present: bool | None = title_normalized in svg_text_normalized
        pdf_title_present: bool | None = title_normalized in pdf_text_normalized
        title_present: bool | None = bool(pdf_title_present or svg_title_present)
    else:
        # Missing source metadata is not evidence that a title was rendered.
        # Keep it distinct from a verified title so reports cannot claim
        # title_present=True merely because no expected title was supplied.
        svg_title_present = None
        pdf_title_present = None
        title_present = None

    missing_svg_rows = [
        {"text": token, "missing_count": count}
        for token, count in sorted(missing_svg.items())
    ]
    if missing_svg_rows:
        raise RuntimeError(
            "Verovio SVG is missing lyric content: "
            f"{sum(missing_svg.values())} token(s); "
            f"missing_sample={missing_svg_rows[:16]!r}."
        )
    if title_expected and not title_present:
        raise RuntimeError(
            f"PDF content verification failed: title {expected_title!r} "
            "is not extractable from the exported PDF."
        )

    return {
        "status": "PASS",
        "expected_lyric_tokens": sum(expected.values()),
        "rendered_svg_lyric_tokens": sum(rendered_svg.values()),
        "svg_lyrics_complete": True,
        "pdf_text_extraction_status": "PASS" if not missing_pdf else "PARTIAL",
        "pdf_text_extraction_missing_count": sum(missing_pdf.values()),
        "pdf_text_extraction_missing_sample": [
            {"text": token, "missing_count": count}
            for token, count in sorted(missing_pdf.items())[:16]
        ],
        "title": expected_title,
        "title_verification_status": "PASS" if title_expected else "NOT_PROVIDED",
        "title_present": title_present,
        "title_verified_from_svg": svg_title_present,
        "title_verified_from_pdf": pdf_title_present,
    }



def render_musicxml_to_pdf(
    input_musicxml: str | Path,
    output_pdf: str | Path,
    *,
    page_width_mm: float = 406.4,
    page_height_mm: float = 228.6,
    margin_mm: float = 6.35,
    systems_per_page: int = 4,
    text_font_family: str = "Noto Sans Condensed",
    text_font_file: str | None = None,
    report_path: str | Path | None = None,
    normalized_musicxml_output: str | Path | None = None,
    lyric_font_size_pt: float = 32.95,
) -> dict[str, Any]:
    source = Path(input_musicxml)
    target = Path(output_pdf)
    if not source.is_file():
        raise FileNotFoundError(source)
    if lyric_font_size_pt <= 0 or lyric_font_size_pt > 72:
        raise ValueError("Lyric font size must be in the range (0, 72] PDF points.")
    target.parent.mkdir(parents=True, exist_ok=True)

    before_counts = _count_musicxml(source)
    unresolved_note_types = _musicxml_unresolved_note_types(source)
    if unresolved_note_types:
        raise RuntimeError(
            "MusicXML note-type preflight failed before Verovio import. "
            "The file still contains missing/unsupported visible <type> values, "
            "so Verovio could convert raw duration numbers into invalid MEI dur values. "
            "Run MusicXML QA and resolve the reported notes; ScoreFlow will not guess or "
            f"change their durations. Affected notes: {unresolved_note_types[:20]!r}"
        )
    expected_lyric_texts = _musicxml_lyric_texts(source)
    music_title, music_composer = _musicxml_title_and_composer(source)
    required_lyric_text = " ".join(expected_lyric_texts)
    resolved_font_path = _discover_text_font_file(
        text_font_family,
        text_font_file,
        required_text=required_lyric_text,
    )
    from scoreflow_spacing_optimizer import _font_vertical_metrics
    selected_font_metrics = _font_vertical_metrics(
        str(resolved_font_path), lyric_font_size_pt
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

    options = build_verovio_options(
        page_width_mm=page_width_mm,
        page_height_mm=page_height_mm,
        margin_mm=margin_mm,
        systems_per_page=systems_per_page,
        text_font_family=text_font_family,
        lyric_font_size_pt=lyric_font_size_pt,
        font_line_height_em=float(selected_font_metrics["line_height_em"]),
    )
    toolkit = verovio.toolkit()
    # Input format is a dedicated Toolkit method, not an Options key.
    if toolkit.setInputFrom("musicxml") is False:
        raise RuntimeError("Verovio rejected MusicXML as the input format.")

    # Register before option parsing and MusicXML import. The optional alias
    # is case-sensitive and is the exact name later written into MEI lyric.fam.
    canonical_font_family, font_registration_method = _register_verovio_text_font(
        toolkit, resolved_font_path, VEROVIO_TEXT_FONT_ALIAS
    )

    # Verovio returns the font's canonical OpenType family (e.g. "Noto Sans").
    # Its optional alias is the exact case-sensitive name that must be used
    # in fontText, MEI lyric.fam and MusicXML text style attributes. Keep this canonical family so CairoSVG/Pango can resolve it.
    registered_font_family = VEROVIO_TEXT_FONT_ALIAS
    options["fontText"] = registered_font_family
    # The Python Toolkit API expects a JSON-serialized options object.
    # _set_verovio_options keeps this consistent before MusicXML and after MEI.
    set_options_result = _set_verovio_options(toolkit, options)
    if set_options_result is False:
        # Probe each setting as a one-key dictionary to identify an unsupported
        # name/value without silently reverting the renderer to default layout.
        individual_results: dict[str, Any] = {}
        for option_name, option_value in options.items():
            try:
                individual_results[option_name] = _set_verovio_options(
                    toolkit, {option_name: option_value}
                )
            except Exception as option_exc:
                individual_results[option_name] = (
                    f"{type(option_exc).__name__}: {option_exc}"
                )
        rejected = {
            name: result
            for name, result in individual_results.items()
            if result is False or isinstance(result, str)
        }
        available_options = toolkit.getAvailableOptions()
        raise RuntimeError(
            "Verovio rejected the combined engraving options. "
            f"Individually rejected options: {rejected!r}; "
            f"available options snapshot: {available_options!r}; "
            f"toolkit log: {toolkit.getLog()!r}"
        )

    persistent_normalized_path = (
        Path(normalized_musicxml_output) if normalized_musicxml_output is not None else None
    )
    if persistent_normalized_path is not None:
        persistent_normalized_path.parent.mkdir(parents=True, exist_ok=True)
        normalized_musicxml_path = persistent_normalized_path
    else:
        handle = tempfile.NamedTemporaryFile(
            prefix="scoreflow_font_alias_",
            suffix=".musicxml",
            dir=str(target.parent),
            delete=False,
        )
        normalized_musicxml_path = Path(handle.name)
        handle.close()

    _apply_musicxml_lyric_font_family(source, normalized_musicxml_path, registered_font_family)
    normalized_counts = _count_musicxml(normalized_musicxml_path)
    if normalized_counts != before_counts:
        if persistent_normalized_path is None:
            normalized_musicxml_path.unlink(missing_ok=True)
        raise RuntimeError("Lyric font alias normalization changed MusicXML event counts.")
    try:
        loaded = toolkit.loadFile(str(normalized_musicxml_path))
    finally:
        if persistent_normalized_path is None:
            normalized_musicxml_path.unlink(missing_ok=True)
    if loaded is False:
        raise RuntimeError("Verovio rejected the optimized MusicXML input.")

    # Verovio 6.5.0's MusicXML importer does not map lyric-font family from
    # MusicXML <defaults> or <lyric><text font-family>. Its lyric drawing
    # family is read from MEI scoreDef @lyric.fam. Convert the already loaded
    # MusicXML to MEI, set that supported attribute, then render the MEI.
    mei_data = toolkit.getMEI()
    if not isinstance(mei_data, str) or "<mei" not in mei_data[:2000]:
        raise RuntimeError("Verovio could not export an MEI intermediate for lyric font normalization.")
    mei_root = etree.fromstring(mei_data.encode("utf-8"))
    mei_lyric_row_report = _apply_mei_lyric_row_offsets(
        mei_root,
        lyric_font_size_pt=lyric_font_size_pt,
        musicxml_source=source,
        font_path=resolved_font_path,
    )
    mei_system_spacing_report = _apply_mei_system_spacing(
        mei_root,
        source,
        lyric_font_size_pt=lyric_font_size_pt,
        font_path=resolved_font_path,
    )
    # Verovio 6.5.0 does not consistently apply local scoreDef@spacing.system
    # values to the final system tree. Keep those local physical-mm values for
    # provenance, but set a conservative toolkit minimum from the largest
    # residual gap required by any in-page system. This is a minimum, not a
    # page-packing instruction; encoded breaks and PDF Visual QA still decide
    # whether the selected page distribution fits safely.
    music_root_for_spacing = etree.parse(
        str(source),
        etree.XMLParser(resolve_entities=False, no_network=True, recover=False),
    ).getroot()
    defaults_node = _child(music_root_for_spacing, "defaults")
    scaling_node = _child(defaults_node, "scaling") if defaults_node is not None else None
    scaling_mm = float(_text(_child(scaling_node, "millimeters"), "7")) if scaling_node is not None else 7.0
    scaling_tenths = float(_text(_child(scaling_node, "tenths"), "40")) if scaling_node is not None else 40.0
    if (
        not math.isfinite(scaling_mm)
        or not math.isfinite(scaling_tenths)
        or scaling_mm <= 0
        or scaling_tenths <= 0
    ):
        raise RuntimeError("MusicXML scaling is invalid; cannot configure physical Verovio spacing.")
    mei_spacing_unit_mm = scaling_mm / scaling_tenths * 5.0
    maximum_residual_gap_mm = float(
        mei_system_spacing_report.get("spacing_system_maximum_value_mm", 0.0)
    )
    required_spacing_units = max(
        12,
        int(math.ceil(maximum_residual_gap_mm / mei_spacing_unit_mm - 1e-6)),
    )
    if required_spacing_units > 48:
        mei_system_spacing_report["status"] = "REVIEW"
        mei_system_spacing_report.setdefault("warnings", []).append(
            "Required physical inter-system clearance exceeds Verovio's supported spacingSystem maximum of 48 units."
        )
    global_spacing_system_units = min(48, required_spacing_units)
    options["spacingSystem"] = global_spacing_system_units
    mei_system_spacing_report["global_spacing_system_minimum_mei_units"] = (
        global_spacing_system_units
    )
    mei_system_spacing_report["global_spacing_system_minimum_mm"] = round(
        global_spacing_system_units * mei_spacing_unit_mm, 2
    )
    mei_system_spacing_report["spacing_system_scope"] = (
        "conservative_global_minimum_from_max_per_system_residual_gap"
    )
    mei_text_syllables = [
        node for node in mei_root.iter()
        if _local(node) == "syl" and "".join(node.itertext()).strip()
    ]
    if expected_lyric_texts and not mei_text_syllables:
        raise RuntimeError(
            "MusicXML contains lyric text, but Verovio's MusicXML-to-MEI conversion "
            "produced zero non-empty <syl> elements. The problem is upstream of SVG "
            "font sizing; inspect the normalized MusicXML lyrics and Verovio import log. "
            f"Expected lyric samples: {expected_lyric_texts[:12]!r}; "
            f"Toolkit log: {toolkit.getLog()!r}"
        )

    mei_layout_marker_report = {
        "system_break_markers": sum(1 for node in mei_root.iter() if _local(node) == "sb"),
        "page_break_markers": sum(1 for node in mei_root.iter() if _local(node) == "pb"),
        "measure_count": sum(1 for node in mei_root.iter() if _local(node) == "measure"),
        "lyric_syllable_count": sum(1 for node in mei_root.iter() if _local(node) == "syl"),
        "lyric_syllable_samples": [
            "".join(node.itertext()).strip()
            for node in mei_root.iter()
            if _local(node) == "syl" and "".join(node.itertext()).strip()
        ][:80],
        "lyric_syllable_context_samples": [
            {
                "text": "".join(node.itertext()).strip(),
                "attributes": dict(node.attrib),
                "ancestors": [
                    {"tag": _local(parent), "attributes": dict(parent.attrib)}
                    for parent in list(node.iterancestors())[:4]
                ],
            }
            for node in mei_root.iter()
            if _local(node) == "syl" and "".join(node.itertext()).strip()
        ][:24],
        "system_marker_context_samples": [
            {
                "marker": _local(node),
                "ancestors": [
                    {"tag": _local(parent), "attributes": dict(parent.attrib)}
                    for parent in list(node.iterancestors())[:4]
                ],
            }
            for node in mei_root.iter()
            if _local(node) in {"sb", "pb"}
        ][:12],
    }
    suppressed_lyric_extenders = _suppress_mei_lyric_extenders(mei_root)
    chord_suppression_report = _suppress_mei_semantic_harmonies(mei_root)
    suppressed_mei_harmonies = chord_suppression_report["removed_duplicate_harmonies"]
    score_defs = [node for node in mei_root.iter() if _local(node) == "scoreDef"]
    if not score_defs:
        raise RuntimeError("Verovio MEI intermediate has no scoreDef to carry Unicode lyric family.")
    for score_def in score_defs:
        score_def.set("lyric.fam", registered_font_family)
    for node in mei_root.iter():
        if "fontname" in node.attrib:
            node.set("fontname", registered_font_family)
        if "font.fam" in node.attrib:
            node.set("font.fam", registered_font_family)

    # Verovio's global lyricSize option is capped at 8 MEI units, which is
    # smaller than the 2027 reference. MEI Syl inherits AttTypography, so set
    # the requested physical size on each syllable. The SVG uses CSS px and
    # CairoSVG maps 96 px to 72 PDF points (4/3 conversion).
    lyric_font_size_svg_px = lyric_font_size_pt * 4.0 / 3.0
    # Verovio's MEI typography stage uses the 96-DPI point-equivalent value
    # for its internal lyric geometry. The final SVG-to-PDF pass below then
    # calibrates the actual physical point size against the page viewBox.
    lyric_font_size_mei_pt = lyric_font_size_svg_px
    lyric_syllables = [node for node in mei_root.iter() if _local(node) == "syl"]
    for syllable in lyric_syllables:
        syllable.set("font.size", f"{lyric_font_size_mei_pt:.2f}pt")

    mei_xml = etree.tostring(
        mei_root, encoding="unicode", xml_declaration=False, pretty_print=False
    )
    # The MusicXML-import toolkit has already parsed the source and generated
    # an MEI intermediate. Render the edited MEI with a fresh toolkit so no
    # MusicXML-import state or cached layout survives into final engraving.
    # The new toolkit receives only page/font options below; per-system
    # scoreDef@spacing.system remains the source of inter-system clearance.
    musicxml_import_toolkit_log = str(toolkit.getLog() or "")
    toolkit = verovio.toolkit()
    # IMPORTANT: set the MEI input format, register the text font, and only
    # then call loadData(). Registration after loadData() is too late because
    # Verovio resolves scoreDef@lyric.fam while importing the MEI document.
    canonical_font_family_after_import, font_registration_after_import_method = (
        _load_mei_with_registered_text_font(
            toolkit,
            mei_xml,
            resolved_font_path,
            expected_canonical_family=canonical_font_family,
            alias=VEROVIO_TEXT_FONT_ALIAS,
            options=options,
        )
    )

    # Re-apply page/font options after MEI import. Keep spacingSystem at the
    # same conservative global minimum configured before loadData(); setting
    # it again after import must not change the page-break tree.
    post_import_options = {
        key: value
        for key, value in options.items()
        if key not in {"spacingStaff"}
    }
    post_import_options_ok = _set_verovio_options(toolkit, post_import_options)
    if post_import_options_ok is False:
        raise RuntimeError(
            "Verovio rejected post-import page/font options. "
            f"Toolkit log: {toolkit.getLog()!r}"
        )

    page_count = int(toolkit.getPageCount())
    if page_count < 1:
        raise RuntimeError("Verovio returned zero pages.")

    writer = PdfWriter()
    if music_title or music_composer:
        writer.add_metadata({
            **({"/Title": music_title} if music_title else {}),
            **({"/Author": music_composer} if music_composer else {}),
        })
    page_reports = []
    svg_sizes = []
    rendered_svg_lyric_texts: list[str] = []
    rendered_svg_texts: list[str] = []
    for page_number in range(1, page_count + 1):
        svg = toolkit.renderToSVG(page_number)
        if not isinstance(svg, str) or "<svg" not in svg[:2000]:
            raise RuntimeError(f"Verovio returned invalid SVG for page {page_number}.")
        page_lyric_occurrences = _extract_svg_lyric_occurrences(svg)
        rendered_svg_lyric_texts.extend(page_lyric_occurrences)
        rendered_svg_texts.extend(_extract_svg_text_content(svg))
        target_lyric_svg_px = lyric_font_size_pt * 96.0 / 72.0
        # CairoSVG receives an explicit physical canvas below. Convert the
        # requested font size into CSS pixels for this page's viewBox before
        # styling; otherwise the viewBox-to-canvas scale shrinks the text.
        target_svg_width_px = page_width_mm * 96.0 / 25.4
        target_svg_height_px = page_height_mm * 96.0 / 25.4
        raw_svg_root = etree.fromstring(svg.encode("utf-8"))
        svg_view_box = raw_svg_root.get("viewBox", "")

        # A multi-page score may contain pages with no lyric syllables (title,
        # credits, instrumental interlude, etc.). Calibrate only pages that
        # actually contain visible syllables; global content QA verifies that
        # every source lyric token appears somewhere in the final SVG.
        if page_lyric_occurrences:
            (
                svg,
                pdf_page_bytes,
                styled_lyric_text_count,
                measured_lyric_font_size_pt,
                lyric_calibration_attempts,
            ) = _calibrate_svg_lyric_size_to_pdf(
                svg,
                target_pdf_pt=lyric_font_size_pt,
                initial_svg_css_px=target_lyric_svg_px,
                output_width_px=target_svg_width_px,
                output_height_px=target_svg_height_px,
            )
            lyric_size_status = "PASS"
        else:
            pdf_page_bytes = _convert_svg_page_to_pdf_bytes(
                svg,
                output_width_px=target_svg_width_px,
                output_height_px=target_svg_height_px,
            )
            styled_lyric_text_count = 0
            measured_lyric_font_size_pt = None
            lyric_calibration_attempts = []
            lyric_size_status = "NOT_APPLICABLE"
        svg_root = etree.fromstring(svg.encode("utf-8"))
        svg_width_attr = svg_root.get("width", "")
        svg_height_attr = svg_root.get("height", "")
        syl_font_samples = [
            node.get("font-size", "")
            for group in svg_root.iter()
            if "syl" in set((group.get("class") or "").split())
            for node in group.iter()
            if _local(node) in {"text", "tspan"}
        ][:8]
        svg_font_families = sorted({
            family.strip().strip('"')
            for node in svg_root.iter()
            for family in (node.get("font-family") or "").split(",")
            if family.strip()
        })
        svg_system_group_samples = [
            {
                "id": node.get("id"),
                "class": node.get("class"),
                "transform": node.get("transform"),
                "child_count": len(node),
            }
            for node in svg_root.iter()
            if _local(node) == "g"
            and (
                "system" in (node.get("class") or "").casefold()
                or "system" in (node.get("id") or "").casefold()
            )
        ][:32]
        expected_font_keys = {
            "".join(char for char in value.casefold() if char.isalnum())
            for value in (registered_font_family, canonical_font_family)
            if value
        }
        svg_font_keys = {
            "".join(char for char in family.casefold() if char.isalnum())
            for family in svg_font_families
        }
        if expected_font_keys and svg_font_families and not (expected_font_keys & svg_font_keys):
            raise RuntimeError(
                "Verovio did not apply the registered Unicode text font. "
                f"Expected alias={registered_font_family!r}, canonical={canonical_font_family!r}; "
                f"SVG reports {svg_font_families!r}."
            )
        svg_buffer = io.BytesIO(pdf_page_bytes)
        reader = PdfReader(svg_buffer)
        if len(reader.pages) != 1:
            raise RuntimeError(
                f"Verovio page {page_number} converted to {len(reader.pages)} PDF pages; expected exactly one."
            )
        page = reader.pages[0]
        actual_width_pt = float(page.mediabox.width)
        actual_height_pt = float(page.mediabox.height)
        expected_width_pt = page_width_mm * 72.0 / 25.4
        expected_height_pt = page_height_mm * 72.0 / 25.4
        actual_width_mm = actual_width_pt * 25.4 / 72.0
        actual_height_mm = actual_height_pt * 25.4 / 72.0
        if (
            abs(actual_width_pt - expected_width_pt) > 1.0
            or abs(actual_height_pt - expected_height_pt) > 1.0
        ):
            raise RuntimeError(
                "Vector PDF page has the wrong physical size: "
                f"{actual_width_mm:.2f} × {actual_height_mm:.2f} mm; "
                f"expected {page_width_mm:.2f} × {page_height_mm:.2f} mm."
            )
        writer.add_page(page)
        svg_sizes.append(len(svg.encode("utf-8")))
        page_reports.append({
            "page": page_number,
            "svg_bytes": svg_sizes[-1],
            "pdf_page_width_pt": round(actual_width_pt, 2),
            "pdf_page_height_pt": round(actual_height_pt, 2),
            "pdf_page_width_mm": round(actual_width_mm, 2),
            "pdf_page_height_mm": round(actual_height_mm, 2),
            "svg_text_font_families": svg_font_families,
            "lyric_font_size_target_pdf_pt": round(lyric_font_size_pt, 2),
            "lyric_font_vertical_metrics": selected_font_metrics,
            "lyric_font_size_svg_px": round(target_lyric_svg_px, 2),
            "lyric_font_size_svg_css_px": (
                round(float(lyric_calibration_attempts[-1]["svg_font_size_css_px"]), 4)
                if lyric_calibration_attempts else None
            ),
            "lyric_font_size_measured_pdf_pt": (
                round(measured_lyric_font_size_pt, 4)
                if measured_lyric_font_size_pt is not None else None
            ),
            "lyric_size_verification_status": lyric_size_status,
            "lyric_font_size_calibration_attempts": lyric_calibration_attempts,
            "lyric_svg_text_nodes_styled": styled_lyric_text_count,
            "svg_view_box": svg_view_box,
            "svg_width_attribute": svg_width_attr,
            "svg_height_attribute": svg_height_attr,
            "svg_lyric_font_size_samples": syl_font_samples,
            "svg_system_group_samples": svg_system_group_samples,
            "matches_target_physical_size": (
                True
                if measured_lyric_font_size_pt is None
                else abs(measured_lyric_font_size_pt - lyric_font_size_pt)
                <= max(0.25, lyric_font_size_pt * 0.01)
            ),
        })

    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("wb") as handle:
        writer.write(handle)
    final_reader = PdfReader(str(target))
    if len(final_reader.pages) != page_count:
        target.unlink(missing_ok=True)
        raise RuntimeError(
            f"PDF contains {len(final_reader.pages)} pages but Verovio reported {page_count}."
        )

    try:
        pdf_content_report = _pdf_content_verification(
            target,
            expected_lyric_texts,
            music_title,
            rendered_svg_lyric_texts,
            rendered_svg_texts,
        )
    except Exception:
        target.unlink(missing_ok=True)
        raise

    toolkit_log = "\n".join(
        item for item in (musicxml_import_toolkit_log, str(toolkit.getLog() or ""))
        if item
    )
    unregistered_font_errors = re.findall(
        r"""Text font ['"]([^'"]+)['"] is not registered""",
        toolkit_log,
    )
    if unregistered_font_errors:
        target.unlink(missing_ok=True)
        raise RuntimeError(
            "Verovio still references unregistered text font(s): "
            + ", ".join(sorted(set(unregistered_font_errors)))
            + ". Registration now occurs before MEI import; check the resolved "
            "font file and exact alias in the render report."
        )

    after_counts = _count_musicxml(source)
    if before_counts != after_counts:
        raise RuntimeError("MusicXML event counts changed during rendering; PDF export was aborted.")

    report = {
        "engine": "ScoreFlow Direct Verovio Renderer",
        "version": "1.0.0",
        "status": (
            "PASS"
            if mei_system_spacing_report.get("status") == "PASS"
            else "REVIEW"
        ),
        "input_file": source.name,
        "output_file": target.name,
        "title": music_title,
        "composer": music_composer,
        "pdf_metadata_title": music_title,
        "pdf_metadata_author": music_composer,
        "pdf_content_verification": pdf_content_report,
        "lyric_text_tokens_expected": pdf_content_report["expected_lyric_tokens"],
        "all_lyric_tokens_present": True,
        "lyric_extender_connectors_suppressed": suppressed_lyric_extenders,
        "title_present": pdf_content_report["title_present"],
        "title_verification_status": pdf_content_report["title_verification_status"],
        "semantic_harmonies_suppressed_in_mei": suppressed_mei_harmonies,
        "unlabelled_semantic_harmonies_preserved_in_mei": chord_suppression_report["preserved_unlabelled_harmonies"],
        "verovio_version": getattr(verovio, "__version__", "unknown"),
        "page_count": page_count,
        "page_size_mm": [page_width_mm, page_height_mm],
        "actual_page_sizes_mm": [
            [page["pdf_page_width_mm"], page["pdf_page_height_mm"]]
            for page in page_reports
        ],
        "all_pages_match_target_size": all(
            page["matches_target_physical_size"] for page in page_reports
        ),
        "margin_mm": margin_mm,
        "systems_per_page_limit": systems_per_page,
        "layout_mode": "encoded",
        "layout_authority": "ScoreFlow Content-Aware Spacing Optimizer MusicXML print directives",
        "breaks_auto_recalculation": False,
        "musicxml_counts_before": before_counts,
        "musicxml_counts_after": after_counts,
        "musicxml_counts_preserved": before_counts == after_counts,
        "normalized_musicxml_counts": normalized_counts,
        "normalized_musicxml_counts_preserved": normalized_counts == before_counts,
        "normalized_musicxml_file": persistent_normalized_path.name if persistent_normalized_path is not None else None,
        "normalized_musicxml_font_family": registered_font_family,
        "verovio_options": options,
        "text_font_family_alias": text_font_family,
        "registered_font_family": registered_font_family,
        "font_canonical_family": canonical_font_family,
        "registered_font_alias": registered_font_family,
        "text_font_file": str(resolved_font_path),
        "font_registration_method": font_registration_method,
        "font_registration_after_import_method": font_registration_after_import_method,
        "font_registration_order": "after_setInputFrom_mei_before_loadData",
        "font_registered_before_final_mei_import": True,
        "font_registered_after_final_mei_import": True,
        "font_options_applied_after_registration": True,
        "mei_lyric_syllables_with_text": len(mei_text_syllables),
        "source_lyric_text_tokens": len(expected_lyric_texts),
        "lyric_size_verification_status": (
            "PASS" if expected_lyric_texts else "NOT_APPLICABLE"
        ),
        "toolkit_log_font_errors": sorted(set(unregistered_font_errors)),
        "rendered_svg_lyric_token_count": len(rendered_svg_lyric_texts),
        "rendered_svg_lyric_text_samples": rendered_svg_lyric_texts[:100],
        "mei_layout_marker_report": mei_layout_marker_report,
        "mei_lyric_row_report": mei_lyric_row_report,
        "mei_system_spacing_report": mei_system_spacing_report,
        "rendered_svg_text_node_count": len(rendered_svg_texts),
        "svg_text_font_embedded": True,
        "lyric_font_applied_via": "MEI scoreDef@lyric.fam",
        "lyric_font_scoredef_count": len(score_defs),
        "lyric_font_size_target_pdf_pt": round(lyric_font_size_pt, 2),
        "lyric_font_vertical_metrics": selected_font_metrics,
        "lyric_font_size_mei_pt": round(lyric_font_size_mei_pt, 2),
        "lyric_font_size_svg_px": round(lyric_font_size_svg_px, 2),
        "lyric_font_size_measured_pdf_pt_by_page": [
            page["lyric_font_size_measured_pdf_pt"] for page in page_reports
        ],
        "all_pages_lyric_size_verified": (
            all(
                page["lyric_size_verification_status"] in {"PASS", "NOT_APPLICABLE"}
                for page in page_reports
            )
            if expected_lyric_texts else None
        ),
        "svg_font_size_conversion": "closed_loop_pdf_text_measurement_and_svg_font_size_calibration",
        "lyric_syllables_styled": len(lyric_syllables),
        "lyric_svg_text_nodes_styled_total": sum(
            page["lyric_svg_text_nodes_styled"] for page in page_reports
        ),
        "svg_text_font_families": sorted({
            family
            for page in page_reports
            for family in page.get("svg_text_font_families", [])
        }),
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
    parser.add_argument("--text-font-family", default="Noto Sans Condensed")
    parser.add_argument("--text-font-file", default=None)
    parser.add_argument("--normalized-musicxml-out", default=None)
    parser.add_argument("--lyric-font-size-pt", type=float, default=32.95)
    args = parser.parse_args()
    try:
        report = render_musicxml_to_pdf(
            args.input_musicxml,
            args.out,
            page_width_mm=args.page_width_mm,
            page_height_mm=args.page_height_mm,
            margin_mm=args.margin_mm,
            systems_per_page=args.systems_per_page,
            text_font_family=args.text_font_family,
            text_font_file=args.text_font_file,
            report_path=args.report,
            normalized_musicxml_output=args.normalized_musicxml_out,
            lyric_font_size_pt=args.lyric_font_size_pt,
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
