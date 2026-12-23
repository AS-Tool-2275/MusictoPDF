#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Raster-based QA for the actual engraved PDF, independent of SVG reports."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import fitz
import numpy as np


def _staff_system_count(page: fitz.Page, dpi: int = 108) -> tuple[int, list[dict[str, Any]]]:
    scale = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, colorspace=fitz.csGRAY)
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    binary = cv2.threshold(image, 180, 255, cv2.THRESH_BINARY_INV)[1]
    kernel_width = max(48, int(binary.shape[1] * 0.15))
    horizontal = cv2.morphologyEx(
        binary,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_width, 1)),
    )
    row_counts = (horizontal > 0).sum(axis=1)
    row_threshold = binary.shape[1] * 0.12
    candidate_y = np.where(row_counts >= row_threshold)[0].tolist()

    clusters: list[list[int]] = []
    for y in candidate_y:
        if not clusters or y - clusters[-1][-1] > 2:
            clusters.append([int(y)])
        else:
            clusters[-1].append(int(y))
    peaks = [round(sum(cluster) / len(cluster)) for cluster in clusters]

    line_groups: list[list[int]] = []
    for y in peaks:
        if not line_groups or y - line_groups[-1][-1] > 18:
            line_groups.append([y])
        else:
            line_groups[-1].append(y)

    systems = []
    for group in line_groups:
        if len(group) < 4:
            continue
        systems.append({
            "top_px": group[0],
            "bottom_px": group[-1],
            "detected_staff_lines": len(group),
            "top_ratio": round(group[0] / binary.shape[0], 4),
            "bottom_ratio": round(group[-1] / binary.shape[0], 4),
        })
    return len(systems), systems


def inspect_pdf_layout(
    pdf_path: str | Path,
    *,
    expected_system_count: int | None = None,
    expected_systems_per_page: list[int] | None = None,
    dpi: int = 108,
) -> dict[str, Any]:
    path = Path(pdf_path)
    pages = []
    with fitz.open(path) as document:
        for page_index, page in enumerate(document, 1):
            count, systems = _staff_system_count(page, dpi=dpi)
            pages.append({
                "page": page_index,
                "systems_detected": count,
                "systems": systems,
                "page_size_pt": [round(page.rect.width, 2), round(page.rect.height, 2)],
                "page_size_mm": [
                    round(page.rect.width * 25.4 / 72, 2),
                    round(page.rect.height * 25.4 / 72, 2),
                ],
            })

    actual_counts = [page["systems_detected"] for page in pages]
    actual_total = sum(actual_counts)
    warnings = []
    if expected_system_count is not None and actual_total != expected_system_count:
        warnings.append({
            "code": "pdf_source_system_count_mismatch",
            "expected": expected_system_count,
            "actual": actual_total,
            "message": "The PDF raster scan detects a different number of staff systems than the source page analysis.",
        })
    if expected_systems_per_page and actual_counts != expected_systems_per_page:
        warnings.append({
            "code": "pdf_systems_per_page_mismatch",
            "expected": expected_systems_per_page,
            "actual": actual_counts,
            "message": "The actual PDF page distribution differs from the expected source-based layout.",
        })
    if len(actual_counts) > 1 and actual_counts[-1] == 1 and max(actual_counts[:-1], default=0) >= 3:
        warnings.append({
            "code": "orphan_last_system",
            "page": len(actual_counts),
            "message": "The last page contains only one staff system while previous pages contain at least three; review page breaks before release.",
        })
    staffless_pages = [index for index, count in enumerate(actual_counts, 1) if count == 0]
    return {
        "engine": "ScoreFlow PDF Visual QA",
        "version": "1.1.0",
        "pdf_file": path.name,
        "pages": len(pages),
        "actual_systems_per_page": actual_counts,
        "actual_system_count": actual_total,
        "expected_system_count": expected_system_count,
        "expected_systems_per_page": expected_systems_per_page,
        "status": "PASS" if not warnings else "REVIEW",
        "warnings": warnings,
        "staffless_pages": staffless_pages,
        "page_details": pages,
        "method": f"Rasterized at {dpi} DPI; OpenCV horizontal staff-line grouping. Independent of the engraving report.",
    }
