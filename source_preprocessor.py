#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Source-preserving sheet preparation for Score Reader.

The original PDF/images are never modified. OCR text boxes that look like
lyrics/chord labels are removed from same-sized OMR copies, while the original
source is retained for lyric OCR and visual evidence.
"""
from __future__ import annotations

import subprocess
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Iterable

import cv2
import fitz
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
            ["tesseract", str(path), "stdout", "-l", language, "--psm", "11", "tsv"],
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


def clean_page_for_omr(
    image: Image.Image,
    *,
    language: str = "vie+eng",
    padding_px: int = 2,
) -> tuple[Image.Image, dict[str, Any]]:
    """Keep notation/key/time signature; mask title, chord labels and lyrics."""
    bands = detect_staff_bands(image)
    if not bands:
        return image.convert("RGB"), {
            "status": "SKIPPED", "reason": "no_staff_system_detected",
            "staff_systems": 0, "words_removed": 0,
        }
    boxes = _tesseract_boxes(image, language)
    cleaned = image.convert("RGB").copy()
    draw = ImageDraw.Draw(cleaned)
    removed, preserved = [], []
    # The left signature gutter contains clef, key and time signature.
    signature_gutter = image.width * 0.19
    for box in boxes:
        cx, cy = box["x_center"], box["y_center"]
        in_staff_core = any(
            band.top - 0.10 * band.spacing <= cy <= band.bottom + 0.10 * band.spacing
            for band in bands
        )
        in_signature_gutter = cx <= signature_gutter and any(
            band.top - 0.65 * band.spacing <= cy <= band.bottom + 0.35 * band.spacing
            for band in bands
        )
        record = {k: box[k] for k in ("text", "confidence", "left", "top", "width", "height")}
        if in_staff_core or in_signature_gutter:
            preserved.append(record)
            continue
        left = max(0, box["left"] - padding_px)
        top = max(0, box["top"] - padding_px)
        right = min(image.width - 1, box["left"] + box["width"] + padding_px)
        bottom = min(image.height - 1, box["top"] + box["height"] + padding_px)
        draw.rectangle((left, top, right, bottom), fill="white")
        removed.append(record)

    return cleaned, {
        "status": "PASS" if removed else "REVIEW",
        "staff_systems": len(bands),
        "staff_bands": [asdict(band) for band in bands],
        "ocr_language": language,
        "ocr_boxes": len(boxes),
        "words_removed": len(removed),
        "removed_text_preview": [item["text"] for item in removed[:120]],
        "words_preserved_near_staff": len(preserved),
        "note": "Chord/lyric/title text is masked only on OMR copies. Original page remains unchanged for lyric OCR.",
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
