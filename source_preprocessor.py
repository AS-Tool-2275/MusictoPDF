#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Source-preserving sheet preparation for Score Reader.

The original PDF/images are never modified. OCR text boxes that look like
lyrics/chord labels are removed from same-sized OMR copies, while the original
source is retained for lyric OCR and visual evidence.
"""
from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

import cv2
import pymupdf as fitz
import numpy as np
from PIL import Image, ImageDraw, ImageOps


@dataclass(frozen=True)
class StaffBand:
    top: int
    bottom: int
    spacing: float
    lines: int


def detect_staff_bands(image: Image.Image) -> list[StaffBand]:
    gray = np.asarray(ImageOps.grayscale(image))
    binary = cv2.threshold(gray, 180, 255, cv2.THRESH_BINARY_INV)[1]
    width = binary.shape[1]
    horizontal = cv2.morphologyEx(
        binary,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (max(48, int(width * 0.15)), 1)),
    )
    row_counts = (horizontal > 0).sum(axis=1)
    ys = np.where(row_counts >= width * 0.10)[0].tolist()
    clusters: list[list[int]] = []
    for y in ys:
        if not clusters or y - clusters[-1][-1] > 2:
            clusters.append([int(y)])
        else:
            clusters[-1].append(int(y))
    peaks = [int(round(sum(group) / len(group))) for group in clusters]
    gaps = [b - a for a, b in zip(peaks, peaks[1:]) if 3 <= b - a <= 40]
    if len(gaps) < 3:
        return []
    nominal = float(np.median(gaps))
    split_gap = max(48.0, nominal * 2.6)
    groups: list[list[int]] = []
    for y in peaks:
        if not groups or y - groups[-1][-1] > split_gap:
            groups.append([y])
        else:
            groups[-1].append(y)

    bands: list[StaffBand] = []
    for group in groups:
        if len(group) < 4:
            continue
        if len(group) > 5:
            candidates = []
            for start in range(len(group) - 4):
                subset = group[start:start + 5]
                spacing_values = np.diff(subset)
                score = float(np.std(spacing_values)) + abs(float(np.mean(spacing_values)) - nominal)
                candidates.append((score, subset))
            line_group = min(candidates, key=lambda item: item[0])[1]
        else:
            line_group = group
        spacing = (
            (line_group[-1] - line_group[0]) / 4.0
            if len(line_group) >= 5
            else float(np.median(np.diff(line_group)))
        )
        if spacing > 0:
            bands.append(StaffBand(int(line_group[0]), int(line_group[-1]), spacing, len(line_group)))
    return bands


def _tesseract_boxes(image: Image.Image, language: str = "vie+eng") -> list[dict[str, Any]]:
    with tempfile.TemporaryDirectory(prefix="scoreflow_source_ocr_") as td:
        path = Path(td) / "page.png"
        image.convert("RGB").save(path, format="PNG")
        proc = subprocess.run(
            ["tesseract", str(path), "stdout", "-l", language, "--psm", "6", "tsv"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
        )
    if proc.returncode:
        raise RuntimeError(proc.stderr.strip() or "Tesseract text-box detection failed.")
    lines = proc.stdout.splitlines()
    if not lines:
        return []
    header = lines[0].split("\t")
    pos = {name: i for i, name in enumerate(header)}
    required = {"level", "left", "top", "width", "height", "conf", "text"}
    if not required.issubset(pos):
        raise RuntimeError("Unexpected Tesseract TSV output.")
    boxes = []
    for raw in lines[1:]:
        cells = raw.split("\t")
        if len(cells) < len(header):
            continue
        try:
            if int(cells[pos["level"]]) != 5:
                continue
            text = cells[pos["text"]].strip()
            conf = float(cells[pos["conf"]])
            left, top = int(cells[pos["left"]]), int(cells[pos["top"]])
            width, height = int(cells[pos["width"]]), int(cells[pos["height"]])
        except (ValueError, IndexError):
            continue
        if text and conf >= 12 and width > 0 and height > 0:
            boxes.append({
                "text": text, "confidence": round(conf, 1),
                "left": left, "top": top, "width": width, "height": height,
                "x_center": left + width / 2, "y_center": top + height / 2,
            })
    return boxes


def _is_lyric_token(text: str, confidence: float) -> bool:
    """Conservative Vietnamese word filter; never treat music symbols as text."""
    import unicodedata

    value = unicodedata.normalize("NFC", (text or "").strip())
    if re.fullmatch(r"\d{1,2}[.)]?", value):
        # Verse markers (1., 2., 3.) belong to the lyric layer, not notation.
        return confidence >= 55.0
    letters = [char for char in value if char.isalpha()]
    if len(letters) >= 2:
        return confidence >= 42.0
    if len(letters) == 1:
        # One-letter Vietnamese syllables such as "ơ", "à" are possible.
        # Plain ASCII A-G can be a chord label or a mistaken note symbol.
        accented = any(ord(char) > 127 for char in letters)
        return accented and confidence >= 72.0
    return False


_CHORD_LABEL = re.compile(
    r"^[A-G](?:[#b♭♯])?(?:maj7|M7|m7b5|ø7|dim7|dim|°|aug|sus2|sus4|min7|m7|min|m|7|6|maj|M|\+)?"
    r"(?:/[A-G](?:[#b♭♯])?)?$",
    re.IGNORECASE,
)


def _normalize_chord_ocr_token(text: str) -> str:
    value = (text or "").strip()
    value = value.replace("♭", "b").replace("♯", "#")
    # Tesseract often doubles a single capital chord root, e.g. "Cc" for C.
    if re.fullmatch(r"([A-Ga-g])\1", value):
        return value[0].upper()
    if value and value[0].lower() in "abcdefg":
        return value[0].upper() + value[1:]
    return value


def _is_chord_label(text: str, confidence: float) -> bool:
    if confidence < 42.0:
        return False
    return bool(_CHORD_LABEL.fullmatch(_normalize_chord_ocr_token(text)))


def _chord_lanes(bands: list[StaffBand]) -> list[dict[str, float]]:
    """Narrow OCR-only label zones above each staff, away from lyric rows."""
    lanes = []
    for index, band in enumerate(bands):
        top = band.top - 3.0 * band.spacing
        bottom = band.top - 0.65 * band.spacing
        if bottom > top:
            lanes.append(
                {
                    "system": index + 1,
                    "top": round(top, 2),
                    "bottom": round(bottom, 2),
                    "staff_top": band.top,
                    "staff_bottom": band.bottom,
                    "spacing": round(band.spacing, 2),
                }
            )
    return lanes


def _lyric_lanes(
    bands: list[StaffBand],
    image_height: int,
    *,
    staff_clearance: float = 1.5,
) -> list[dict[str, float]]:
    """Create lyric-only zones below each staff, stopping before next system."""
    lanes = []
    for index, band in enumerate(bands):
        top = band.bottom + staff_clearance * band.spacing
        if index + 1 < len(bands):
            # Keep the next system's chord-label lane outside this system's
            # lyric mask. Chord symbols sit above the next staff.
            next_top = bands[index + 1].top
            bottom = next_top - 4.0 * band.spacing
        else:
            # The final lyric lane ends a bounded distance below the staff;
            # page credits/URLs/footer text are not lyrics.
            bottom = min(float(image_height), band.bottom + 8.0 * band.spacing)
        if bottom > top:
            lanes.append(
                {
                    "system": index + 1,
                    "top": round(top, 2),
                    "bottom": round(bottom, 2),
                    "staff_top": band.top,
                    "staff_bottom": band.bottom,
                    "spacing": round(band.spacing, 2),
                }
            )
    return lanes


def clean_page_for_omr(
    image: Image.Image,
    *,
    language: str = "vie+eng",
    padding_px: int = 1,
) -> tuple[Image.Image, dict[str, Any]]:
    """Mask only confident lyric words in lyric lanes; preserve notation/chords.

    The OMR copy has exactly the same dimensions as the original. No OCR box
    above/on the staff is erased: this preserves chord symbols, key/time
    signatures, noteheads, ledger lines, stems, accidentals and articulations.
    The original page remains untouched and is separately used for lyric OCR.
    """
    bands = detect_staff_bands(image)
    if not bands:
        return image.convert("RGB"), {
            "status": "SKIPPED",
            "reason": "no_staff_system_detected",
            "staff_systems": 0,
            "words_removed": 0,
        }

    boxes = _tesseract_boxes(image, language)
    lanes = _lyric_lanes(bands, image.height)
    chord_lanes = _chord_lanes(bands)
    cleaned = image.convert("RGB").copy()
    draw = ImageDraw.Draw(cleaned)
    removed: list[dict[str, Any]] = []
    removed_chords: list[dict[str, Any]] = []
    preserved: list[dict[str, Any]] = []
    lane_hits: list[dict[str, Any]] = []
    chord_lane_hits: list[dict[str, Any]] = []

    for box in boxes:
        record = {
            key: box[key]
            for key in ("text", "confidence", "left", "top", "width", "height")
        }
        center_y = float(box["y_center"])
        chord_lane = next(
            (
                candidate for candidate in chord_lanes
                if candidate["top"] <= center_y <= candidate["bottom"]
            ),
            None,
        )
        lyric_lane = next(
            (
                candidate for candidate in lanes
                if candidate["top"] <= center_y <= candidate["bottom"]
            ),
            None,
        )
        is_chord = (
            chord_lane is not None
            and _is_chord_label(str(box["text"]), float(box["confidence"]))
        )
        is_lyric = (
            lyric_lane is not None
            and _is_lyric_token(str(box["text"]), float(box["confidence"]))
        )
        if not is_chord and not is_lyric:
            preserved.append(record)
            continue

        left = max(0, int(box["left"]) - padding_px)
        top = max(0, int(box["top"]) - padding_px)
        right = min(
            image.width - 1,
            int(box["left"]) + int(box["width"]) + padding_px,
        )
        bottom = min(
            image.height - 1,
            int(box["top"]) + int(box["height"]) + padding_px,
        )
        draw.rectangle((left, top, right, bottom), fill="white")
        if is_chord:
            removed_chords.append(record)
            chord_lane_hits.append(
                {
                    "system": chord_lane["system"],
                    "text": record["text"],
                    "normalized": _normalize_chord_ocr_token(record["text"]),
                    "confidence": record["confidence"],
                    "box": [left, top, right, bottom],
                }
            )
        else:
            removed.append(record)
            lane_hits.append(
                {
                    "system": lyric_lane["system"],
                    "text": record["text"],
                    "confidence": record["confidence"],
                    "box": [left, top, right, bottom],
                }
            )

    status = "PASS" if removed or removed_chords else "REVIEW"
    return cleaned, {
        "status": status,
        "staff_systems": len(bands),
        "staff_bands": [asdict(band) for band in bands],
        "lyric_lanes": lanes,
        "ocr_language": language,
        "ocr_boxes": len(boxes),
        "words_removed": len(removed),
        "removed_text_preview": [item["text"] for item in removed[:120]],
        "chord_labels_removed": len(removed_chords),
        "chord_text_preview": [item["text"] for item in removed_chords[:120]],
        "words_preserved": len(preserved),
        "chord_labels_masked_for_omr": True,
        "title_key_time_and_staff_notation_preserved": True,
        "notation_regions_modified": False,
        "masked_lyric_boxes": lane_hits,
        "masked_chord_boxes": chord_lane_hits,
        "note": (
            "Only confident Vietnamese/English lyric words inside lyric lanes and recognized chord symbols "
            "inside narrow chord lanes above each staff are masked on the OMR copy. "
            "The untouched original is used separately by Lyrics OCR and Chord OCR. "
            "Title, clef, key/time signatures, staff lines, noteheads, ledger lines and accidentals are preserved."
        ),
    }


def _render_pages(
    source_paths: list[Path],
    selected_pdf_pages: list[int] | None,
    dpi: int,
) -> list[tuple[Image.Image, Path, int | None]]:
    output = []
    selected = set(selected_pdf_pages or [])
    for path in source_paths:
        if path.suffix.lower() == ".pdf":
            with fitz.open(path) as document:
                for page_no, page in enumerate(document, 1):
                    if selected and page_no not in selected:
                        continue
                    pix = page.get_pixmap(
                        matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0),
                        alpha=False, colorspace=fitz.csRGB,
                    )
                    image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                    output.append((image, path, page_no))
        else:
            with Image.open(path) as source:
                frames = getattr(source, "n_frames", 1)
                if frames > 1:
                    for frame in range(frames):
                        source.seek(frame)
                        output.append((source.convert("RGB"), path, None))
                else:
                    output.append((source.convert("RGB"), path, None))
    return output


def preprocess_inputs_for_omr(
    source_paths: Iterable[str | Path],
    workdir: str | Path,
    *,
    selected_pdf_pages: list[int] | None = None,
    dpi: int = 300,
    language: str = "vie+eng",
) -> dict[str, Any]:
    """Return clean image copies and exact original-page references for OCR."""
    paths = [Path(path) for path in source_paths]
    if not paths:
        raise ValueError("No source files supplied.")
    pages = _render_pages(paths, selected_pdf_pages, dpi)
    output_dir = Path(workdir)
    output_dir.mkdir(parents=True, exist_ok=True)
    omr_paths: list[str] = []
    retained_pdf_pages: list[int] = []
    retained_images: list[str] = []
    page_reports: list[dict[str, Any]] = []
    total_systems = 0

    for page_index, (image, source, source_page) in enumerate(pages, 1):
        clean, report = clean_page_for_omr(image, language=language)
        report.update({
            "processed_page": page_index,
            "source_file": source.name,
            "source_page": source_page,
            "source_dimensions": [image.width, image.height],
            "omr_dimensions": [clean.width, clean.height],
        })
        page_reports.append(report)
        if report["status"] == "SKIPPED":
            continue
        target = output_dir / f"source_clean_{len(omr_paths) + 1:03d}.png"
        clean.save(target, format="PNG", optimize=True)
        omr_paths.append(str(target))
        total_systems += int(report["staff_systems"])
        if source_page is None:
            retained_images.append(str(source))
        else:
            retained_pdf_pages.append(source_page)

    if not omr_paths:
        raise ValueError("No musical staff was detected in the selected source pages.")
    if retained_pdf_pages:
        lyric_sources = [str(paths[0])]
        lyric_pdf_pages: list[int] | None = retained_pdf_pages
    else:
        lyric_sources = retained_images
        lyric_pdf_pages = None
    return {
        "status": "PASS" if all(x["status"] == "PASS" for x in page_reports if x["status"] != "SKIPPED") else "REVIEW",
        "omr_input_paths": omr_paths,
        "lyric_source_paths": lyric_sources,
        "lyric_source_pdf_pages": lyric_pdf_pages,
        "source_staff_systems": total_systems,
        "source_pages_considered": len(pages),
        "pages_sent_to_omr": len(omr_paths),
        "pages_skipped_without_staff": len(pages) - len(omr_paths),
        "pages": page_reports,
        "principle": "Original source is preserved. Chord labels and lyrics are masked only on the OMR copy; no pixels are cropped or rescaled.",
    }
