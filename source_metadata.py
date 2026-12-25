#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Extract non-lyric source information without confusing it with score lyrics.

The extractor reads selectable PDF text first. For scanned pages it OCRs only
metadata zones: pages without staves, the header above the first staff, and the
footer below the last staff/lyric lane. The full raw text is retained for review.
"""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Iterable

import pymupdf as fitz
from lxml import etree
from PIL import Image

from source_preprocessor import detect_staff_bands


_URL_RE = re.compile(r"https?://[^\s<>\])}]+", re.I)
_EMAIL_RE = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", re.I)
_AUTHOR_RE = re.compile(r"^\s*[-*]?\s*(?:author\s*/\s*composer|composer|author|nhạc\s*sĩ|tác\s*giả)\s*[:：-]\s*(.+)$", re.I)
_NAME_RE = re.compile(r"^\s*[-*]?\s*(?:name|title|tên\s*bài|tựa\s*đề)\s*[:：-]\s*(.+)$", re.I)
_LINK_RE = re.compile(r"^\s*[-*]?\s*(?:link|source|nguồn|website|url)\s*[:：-]\s*(.*)$", re.I)
_CHANNEL_RE = re.compile(r"^\s*[-*]?\s*(.*?(?:channel|chanel|kênh|youtube|on\s+x|personal).*?)\s*[:：-]\s*(.*)$", re.I)
_COPYRIGHT_RE = re.compile(r"copyright|disclaimer|license|licence|bản\s*quyền|miễn\s*trừ", re.I)
_PLACEHOLDER_TITLES = {
    "interpreted score",
    "untitled",
    "unknown",
    "unknown title",
    "score",
    "musicxml score",
}


def _is_placeholder_title(value: str | None) -> bool:
    return re.sub(r"\s+", " ", (value or "").strip()).casefold() in _PLACEHOLDER_TITLES




_LEGACY_VIETNAMESE_FONT_MARKERS = ("TCVN3", "ABC-", ".VN", "VNTIME", "VN-TIME")
_CUSTOM_VIETNAMESE_SUBSET_FONT_RE = re.compile(r"^(?:[A-Z0-9]{6}\\+)?TTE[0-9A-F]{6,}", re.I)
_VNI_WINDOWS_FONT_RE = re.compile(r"(?:^|[^A-Z0-9])VNI(?:$|[^A-Z0-9])", re.I)


def _legacy_vietnamese_font_encoding(font_name: str) -> str | None:
    """Classify legacy Vietnamese font families without guessing text conversion.

    VNI Windows fonts are a family, not a single VNI-Times face. Match the
    VNI family token (including names such as 'VNI Times', 'VNI-Helve' and
    'VNI-Book') while keeping TCVN3/ABC detection separate.
    """
    raw = str(font_name or "").strip()
    value = re.sub(r"[^A-Z0-9.-]", "", raw.upper())
    spaced = re.sub(r"[^A-Z0-9]+", " ", raw.upper()).strip()
    if _VNI_WINDOWS_FONT_RE.search(spaced):
        return "VNI_WINDOWS"
    # Embedded TTE subset fonts may render Vietnamese correctly while their
    # PDF ToUnicode map exposes legacy-looking text such as "Ngaøi".
    if _CUSTOM_VIETNAMESE_SUBSET_FONT_RE.search(raw):
        return "CUSTOM_EMBEDDED_VIETNAMESE_MAP"
    if any(marker in value for marker in _LEGACY_VIETNAMESE_FONT_MARKERS):
        return "TCVN3_OR_ABC"
    return None


def _is_legacy_vietnamese_font_name(font_name: str) -> bool:
    """Detect common legacy Vietnamese font families in PDF text spans."""
    return _legacy_vietnamese_font_encoding(font_name) is not None


def _legacy_vietnamese_fonts_on_page(page: fitz.Page) -> list[str]:
    """Return distinct legacy Vietnamese font families used by PDF text spans."""
    found: set[str] = set()
    try:
        blocks = page.get_text("dict").get("blocks", [])
    except Exception:
        return []
    for block in blocks:
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                family = str(span.get("font", "")).strip()
                if family and _is_legacy_vietnamese_font_name(family):
                    found.add(family)
    return sorted(found)

def _normalise_lines(value: str) -> list[str]:
    return [
        re.sub(r"\s+", " ", line).strip()
        for line in (value or "").replace("\x00", "").splitlines()
        if line.strip()
    ]


def _clean_title(value: str) -> str:
    result = (value or "").strip().strip(" .:-–—")
    # Credit pages often append the first lyric sentence after the song name.
    if ". " in result:
        result = result.split(". ", 1)[0].strip()
    return result


def _metadata_from_lines(lines: list[dict[str, Any]], document_metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    title = None
    composer = None
    source_url = None
    email = None
    channels = []
    links = []
    credits = []
    copyright_lines = []
    other_lines = []
    in_copyright = False

    for record in lines:
        raw = str(record.get("text", "")).strip()
        if not raw:
            continue
        author_match = _AUTHOR_RE.match(raw)
        name_match = _NAME_RE.match(raw)
        link_match = _LINK_RE.match(raw)
        channel_match = _CHANNEL_RE.match(raw)

        if name_match and not title:
            title = _clean_title(name_match.group(1))
            credits.append({**record, "field": "title"})
            continue
        if author_match and not composer:
            composer = author_match.group(1).strip()
            credits.append({**record, "field": "composer"})
            continue
        if link_match:
            urls = _URL_RE.findall(link_match.group(1) or raw)
            if urls and not source_url:
                source_url = urls[0].rstrip(".,;)")
            credits.append({**record, "field": "source_url"})
            continue
        if channel_match:
            urls = _URL_RE.findall(raw)
            channels.append({
                "label": channel_match.group(1).strip(" -*:"),
                "url": urls[0].rstrip(".,;)") if urls else None,
                "raw": raw,
                "page": record.get("page"),
            })
            credits.append({**record, "field": "channel"})
            continue

        url_match = _URL_RE.search(raw)
        if url_match:
            label = raw[:url_match.start()].strip(" -*:•") or "Source link"
            links.append({
                "label": label,
                "url": url_match.group(0).rstrip(".,;)"),
                "raw": raw,
                "page": record.get("page"),
            })
            credits.append({**record, "field": "extra_link"})
            continue

        emails = _EMAIL_RE.findall(raw)
        if emails and not email:
            email = emails[0].rstrip(".,;)")
            credits.append({**record, "field": "email"})
            continue

        if _COPYRIGHT_RE.search(raw):
            in_copyright = True
            copyright_lines.append(raw)
            continue
        if in_copyright:
            # Stop accumulating when a new credit heading or page footer begins.
            if raw.startswith(("*", "Powered by")):
                in_copyright = False
            else:
                copyright_lines.append(raw)
                continue
        other_lines.append(raw)

    metadata = document_metadata or {}
    if not title:
        raw_title = (metadata.get("title") or "").strip()
        title = re.split(r"\s+-\s+", raw_title, maxsplit=1)[0].strip(" .-") if raw_title else None
        if title and title.lower().endswith(".pdf"):
            title = title[:-4].strip(" .-")
    if not composer:
        composer = (metadata.get("author") or "").strip() or None
    if _is_placeholder_title(title):
        title = None

    return {
        "title": title or None,
        "composer": composer or None,
        "source_url": source_url,
        "email": email,
        "channels": channels,
        "links": links,
        "copyright_disclaimer": " ".join(copyright_lines).strip() or None,
        "credits": credits,
        "other_text": other_lines,
    }


def _run_ocr(image: Image.Image, language: str) -> str:
    with tempfile.TemporaryDirectory(prefix="scoreflow_metadata_") as temp_dir:
        image_path = Path(temp_dir) / "metadata.png"
        image.convert("RGB").save(image_path, format="PNG")
        result = subprocess.run(
            ["tesseract", str(image_path), "stdout", "-l", language, "--psm", "6"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90,
        )
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Metadata OCR failed.")
    return result.stdout


def _render_pdf_page(page: fitz.Page, dpi: int) -> Image.Image:
    pixmap = page.get_pixmap(
        matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0),
        alpha=False,
        colorspace=fitz.csRGB,
    )
    return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)


def extract_source_metadata(
    source_paths: Iterable[str | Path],
    output_path: str | Path | None = None,
    *,
    selected_pdf_pages: list[int] | None = None,
    language: str = "vie+eng",
    dpi: int = 300,
) -> dict[str, Any]:
    """Read title/credits/links/copyright from all selected source pages.

    Pages without music staves are still processed. PDF text layers are
    preferred; Tesseract is a fallback for scanned metadata zones.
    """
    paths = [Path(value) for value in source_paths]
    page_records: list[dict[str, Any]] = []
    all_lines: list[dict[str, Any]] = []
    warnings: list[str] = []
    selected = set(selected_pdf_pages or [])

    for source in paths:
        if source.suffix.lower() == ".pdf":
            try:
                document = fitz.open(source)
            except Exception as exc:
                warnings.append(f"{source.name}: {type(exc).__name__}: {exc}")
                continue
            with document:
                doc_metadata = document.metadata or {}
                for page_number, page in enumerate(document, 1):
                    if selected and page_number not in selected:
                        continue
                    text = page.get_text("text") or ""
                    legacy_fonts = _legacy_vietnamese_fonts_on_page(page)
                    legacy_font_encodings = sorted({
                        encoding
                        for font_name in legacy_fonts
                        if (encoding := _legacy_vietnamese_font_encoding(font_name))
                    })
                    legacy_encoding_suspected = bool(legacy_fonts)
                    method = "pdf_text_layer"
                    bands_info = []
                    if len(re.sub(r"\s+", "", text)) < 12 or legacy_encoding_suspected:
                        image = _render_pdf_page(page, dpi)
                        bands = detect_staff_bands(image)
                        if not bands:
                            zones = [("full_page", image)]
                        else:
                            first = bands[0]
                            last = bands[-1]
                            header_bottom = max(0, int(first.top - 2.0 * first.spacing))
                            footer_top = min(
                                image.height,
                                int(last.bottom + 8.0 * last.spacing),
                            )
                            zones = []
                            if header_bottom > 30:
                                zones.append(("header", image.crop((0, 0, image.width, header_bottom))))
                            # Legacy score footers often contain the final lyric row.
                            if not legacy_encoding_suspected and image.height - footer_top > 30:
                                zones.append(("footer", image.crop((0, footer_top, image.width, image.height))))
                            if not zones:
                                zones = [("page_margins", image)]
                            bands_info = [
                                {
                                    "top": band.top,
                                    "bottom": band.bottom,
                                    "spacing": round(float(band.spacing), 2),
                                }
                                for band in bands
                            ]
                        ocr_texts = []
                        for zone_name, zone_image in zones:
                            try:
                                zone_text = _run_ocr(zone_image, language)
                                ocr_texts.append(zone_text)
                                for line in _normalise_lines(zone_text):
                                    record = {
                                        "page": page_number,
                                        "source": "tesseract",
                                        "zone": zone_name,
                                        "text": line,
                                    }
                                    all_lines.append(record)
                            except Exception as exc:
                                warnings.append(
                                    f"{source.name} page {page_number} {zone_name}: "
                                    f"{type(exc).__name__}: {exc}"
                                )
                        text = "\n".join(ocr_texts)
                        method = ("tesseract_metadata_zones_legacy_font" if legacy_encoding_suspected else "tesseract_metadata_zones")
                    else:
                        for line in _normalise_lines(text):
                            all_lines.append({
                                "page": page_number,
                                "source": "pdf_text_layer",
                                "zone": "outside_staff_or_full_page",
                                "text": line,
                            })
                    page_records.append({
                        "source_file": source.name,
                        "page": page_number,
                        "has_staff": bool(bands_info) if bands_info else None,
                        "method": method,
                        "legacy_vietnamese_fonts": legacy_fonts,
                        "text_encoding": (
                            "VNI_WINDOWS_SUSPECTED"
                            if "VNI_WINDOWS" in legacy_font_encodings
                            else (
                                "TCVN3_OR_ABC_SUSPECTED"
                                if "TCVN3_OR_ABC" in legacy_font_encodings
                                else (
                                    "CUSTOM_EMBEDDED_VIETNAMESE_MAP_SUSPECTED"
                                    if "CUSTOM_EMBEDDED_VIETNAMESE_MAP" in legacy_font_encodings
                                    else (
                                        "LEGACY_FONT_SUSPECTED"
                                        if legacy_encoding_suspected
                                        else "PDF_TEXT_LAYER_UNVERIFIED"
                                    )
                                )
                            )
                        ),
                        "legacy_font_encodings": legacy_font_encodings,
                        "staff_bands": bands_info,
                        "text_preview": _normalise_lines(text)[:30],
                    })
        else:
            try:
                with Image.open(source) as opened:
                    image = opened.convert("RGB")
                bands = detect_staff_bands(image)
                if not bands:
                    zones = [("full_page", image)]
                else:
                    first = bands[0]
                    last = bands[-1]
                    zones = [
                        ("header", image.crop((0, 0, image.width, max(0, int(first.top - 2.0 * first.spacing))))),
                        ("footer", image.crop((0, min(image.height, int(last.bottom + 8.0 * last.spacing)), image.width, image.height))),
                    ]
                zone_previews = []
                for zone_name, zone_image in zones:
                    if zone_image.width < 10 or zone_image.height < 10:
                        continue
                    text = _run_ocr(zone_image, language)
                    for line in _normalise_lines(text):
                        all_lines.append({
                            "page": 1,
                            "source": "tesseract",
                            "zone": zone_name,
                            "text": line,
                        })
                    zone_previews.extend(_normalise_lines(text))
                page_records.append({
                    "source_file": source.name,
                    "page": 1,
                    "has_staff": bool(bands),
                    "method": "tesseract_metadata_zones",
                    "staff_bands": [
                        {"top": band.top, "bottom": band.bottom, "spacing": round(float(band.spacing), 2)}
                        for band in bands
                    ],
                    "text_preview": zone_previews[:30],
                })
            except Exception as exc:
                warnings.append(f"{source.name}: {type(exc).__name__}: {exc}")

    document_metadata = {}
    for source in paths:
        if source.suffix.lower() == ".pdf":
            try:
                with fitz.open(source) as document:
                    document_metadata = document.metadata or {}
                break
            except Exception:
                pass

    fields = _metadata_from_lines(all_lines, document_metadata)
    report = {
        "engine": "ScoreFlow Source Metadata OCR",
        "version": "1.0.0",
        "status": "PASS" if fields.get("title") or fields.get("composer") or fields.get("credits") else "REVIEW",
        **fields,
        "pages_processed": page_records,
        "raw_lines": all_lines,
        "warnings": warnings,
        "principle": (
            "Metadata/credits are read from all selected pages, including staffless pages. "
            "They are stored separately from lyric rows and never inserted as lyric syllables."
        ),
    }
    if output_path:
        target = Path(output_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def apply_source_metadata_to_musicxml(
    input_musicxml: str | Path,
    output_musicxml: str | Path,
    metadata_report: dict[str, Any],
) -> dict[str, Any]:
    """Store metadata in standard MusicXML identification fields, not lyrics."""
    source = Path(input_musicxml)
    target = Path(output_musicxml)
    tree = etree.parse(
        str(source),
        etree.XMLParser(resolve_entities=False, no_network=True),
    )
    root = tree.getroot()
    namespace = etree.QName(root).namespace

    def tag(name: str) -> str:
        return f"{{{namespace}}}{name}" if namespace else name

    inserted: list[str] = []
    title = metadata_report.get("title")
    composer = metadata_report.get("composer")

    updated: list[str] = []
    if title and not _is_placeholder_title(str(title)):
        work = next((node for node in root if _local(node) == "work"), None)
        work_children = list(work) if work is not None else []
        work_title = next(
            (_node for _node in work_children if _local(_node) == "work-title"),
            None,
        )
        movement_title = next(
            (node for node in root if _local(node) == "movement-title"),
            None,
        )
        # Score Reader can emit the generic "Interpreted score" title before
        # source metadata is attached. Replace that placeholder with the
        # title OCR found on the source page; preserve meaningful MusicXML titles.
        title_written = False
        if work_title is not None:
            current_title = (work_title.text or "").strip()
            if _is_placeholder_title(current_title):
                work_title.text = str(title)
                updated.append("title")
                title_written = True

        if movement_title is not None and _is_placeholder_title(movement_title.text or ""):
            movement_title.text = str(title)
            if "title" not in updated:
                updated.append("title")
            title_written = True

        if not title_written and work_title is None:
            if work is None:
                work = etree.Element(tag("work"))
                insert_at = next(
                    (
                        index for index, node in enumerate(root)
                        if _local(node) in {"movement-number", "movement-title", "identification", "defaults", "credit", "part-list", "part"}
                    ),
                    len(root),
                )
                root.insert(insert_at, work)
            etree.SubElement(work, tag("work-title")).text = str(title)
            inserted.append("title")

    identification = next(
        (node for node in root if _local(node) == "identification"),
        None,
    )
    if identification is None:
        identification = etree.Element(tag("identification"))
        insert_at = next(
            (
                index for index, node in enumerate(root)
                if _local(node) in {"defaults", "credit", "part-list", "part"}
            ),
            len(root),
        )
        root.insert(insert_at, identification)

    if composer and not any(
        _local(node) == "creator" and node.get("type") == "composer"
        for node in identification
    ):
        creator = etree.Element(tag("creator"), type="composer")
        creator.text = str(composer)
        identification.insert(0, creator)
        inserted.append("composer")

    # MusicXML identification sequence requires all <creator> elements before
    # <rights>, <encoding>, <source>, <relation> and <miscellaneous>. Older
    # ScoreFlow versions appended the composer after an existing <encoding>,
    # producing an XSD-invalid score. Normalize creator ordering idempotently.
    creators = [node for node in identification if _local(node) == "creator"]
    for creator in creators:
        identification.remove(creator)
    for index, creator in enumerate(creators):
        identification.insert(index, creator)

    miscellaneous = next(
        (node for node in identification if _local(node) == "miscellaneous"),
        None,
    )
    if miscellaneous is None:
        miscellaneous = etree.SubElement(identification, tag("miscellaneous"))

    misc_fields = []
    if metadata_report.get("source_url"):
        misc_fields.append(("source_url", metadata_report["source_url"]))
    if metadata_report.get("email"):
        misc_fields.append(("contact_email", metadata_report["email"]))
    for index, channel in enumerate(metadata_report.get("channels", []), 1):
        label = re.sub(r"[^a-z0-9]+", "_", str(channel.get("label", "")).lower()).strip("_")
        if channel.get("url"):
            misc_fields.append((f"channel_{label or index}", channel["url"]))
    for index, link in enumerate(metadata_report.get("links", []), 1):
        label = re.sub(r"[^a-z0-9]+", "_", str(link.get("label", "")).lower()).strip("_")
        if link.get("url"):
            misc_fields.append((f"source_link_{label or index}", link["url"]))
    for index, note in enumerate(metadata_report.get("other_text", []), 1):
        value = re.sub(r"\s+", " ", str(note)).strip()
        if value:
            misc_fields.append((f"source_note_{index}", value))
    if metadata_report.get("copyright_disclaimer"):
        misc_fields.append(("copyright_disclaimer", metadata_report["copyright_disclaimer"]))

    existing_names = {
        node.get("name")
        for node in miscellaneous
        if _local(node) == "miscellaneous-field"
    }
    for name, value in misc_fields:
        if name in existing_names:
            continue
        field = etree.SubElement(miscellaneous, tag("miscellaneous-field"), name=name)
        field.text = str(value)
        inserted.append(name)

    target.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    return {
        "status": "PASS",
        "inserted_fields": inserted,
        "updated_fields": updated,
        "title": title,
        "composer": composer,
        "metadata_is_separate_from_lyrics": True,
        "output": target.name,
    }


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname
