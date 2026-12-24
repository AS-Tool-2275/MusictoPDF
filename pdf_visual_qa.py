#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Independent raster + text-geometry QA for the actual rendered PDF."""
from __future__ import annotations

from itertools import combinations
from pathlib import Path
from typing import Any

import cv2
import pymupdf as fitz
import numpy as np


def _staff_system_count(page: fitz.Page, dpi: int = 144) -> tuple[int, list[dict[str, Any]]]:
    scale = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, colorspace=fitz.csGRAY)
    image = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width)
    binary = cv2.threshold(image, 185, 255, cv2.THRESH_BINARY_INV)[1]
    kernel_width = max(60, int(binary.shape[1] * 0.16))
    horizontal = cv2.morphologyEx(
        binary,
        cv2.MORPH_OPEN,
        cv2.getStructuringElement(cv2.MORPH_RECT, (kernel_width, 1)),
    )
    row_counts = (horizontal > 0).sum(axis=1)
    candidate_y = np.where(row_counts >= binary.shape[1] * 0.14)[0].tolist()
    clusters: list[list[int]] = []
    for y in candidate_y:
        if not clusters or y - clusters[-1][-1] > 2:
            clusters.append([int(y)])
        else:
            clusters[-1].append(int(y))
    peaks = [round(sum(cluster) / len(cluster)) for cluster in clusters]

    line_groups: list[list[int]] = []
    separation = max(24, round(dpi * 0.18))
    for y in peaks:
        if not line_groups or y - line_groups[-1][-1] > separation:
            line_groups.append([y])
        else:
            line_groups[-1].append(y)

    systems = []
    for group in line_groups:
        if len(group) < 4:
            continue
        x_ranges = []
        for y in group:
            row = horizontal[max(0, y - 1):min(horizontal.shape[0], y + 2), :]
            xs = np.where(row.max(axis=0) > 0)[0]
            if len(xs):
                x_ranges.append((int(xs.min()), int(xs.max())))
        if x_ranges:
            left = min(x[0] for x in x_ranges)
            right = max(x[1] for x in x_ranges)
        else:
            left, right = 0, binary.shape[1] - 1
        systems.append({
            "top_px": group[0],
            "bottom_px": group[-1],
            "detected_staff_lines": len(group),
            "top_ratio": round(group[0] / binary.shape[0], 4),
            "bottom_ratio": round(group[-1] / binary.shape[0], 4),
            "left_ratio": round(left / binary.shape[1], 4),
            "right_ratio": round(right / binary.shape[1], 4),
            "width_ratio": round((right - left) / max(1, binary.shape[1]), 4),
        })
    return len(systems), systems


def _text_geometry(page: fitz.Page) -> dict[str, Any]:
    words = page.get_text("words")
    page_rect = page.rect
    normalized: list[dict[str, Any]] = []
    out_of_page = []
    for item in words:
        x0, y0, x1, y1, text = item[:5]
        text = str(text).strip()
        if not text:
            continue
        record = {
            "text": text,
            "bbox": [float(x0), float(y0), float(x1), float(y1)],
            "cy": (y0 + y1) / 2,
            "height": max(0.1, y1 - y0),
        }
        normalized.append(record)
        if x0 < 1.0 or y0 < 1.0 or x1 > page_rect.width - 1.0 or y1 > page_rect.height - 1.0:
            out_of_page.append({"text": text, "bbox": record["bbox"]})

    # Measure true 2D overlap. Stacked verses are allowed to be close, but
    # they must not occupy the same vertical glyph area. The previous
    # same-baseline pre-filter hid large collisions when 33 pt lyric rows
    # overlapped by 40% while their baselines remained distinct.
    collisions = []
    for first, second in combinations(normalized, 2):
        a, b = first["bbox"], second["bbox"]
        overlap_x = min(a[2], b[2]) - max(a[0], b[0])
        overlap_y = min(a[3], b[3]) - max(a[1], b[1])
        area = max(0.0, overlap_x) * max(0.0, overlap_y)
        min_height = max(0.1, min(a[3] - a[1], b[3] - b[1]))
        min_area = min(
            (a[2] - a[0]) * (a[3] - a[1]),
            (b[2] - b[0]) * (b[3] - b[1]),
        )
        overlap_y_ratio = max(0.0, overlap_y) / min_height
        if (
            overlap_x > 0.8
            and overlap_y_ratio > 0.28
            and area > max(0.8, min_area * 0.10)
        ):
            collisions.append({
                "first": first["text"], "second": second["text"],
                "overlap_area_pt2": round(area, 3),
                "first_bbox": a, "second_bbox": b,
            })

    rows: list[list[dict[str, Any]]] = []
    for word in sorted(normalized, key=lambda item: (item["cy"], item["bbox"][0])):
        row = next((
            row for row in rows
            if abs(row[0]["cy"] - word["cy"]) <= max(row[0]["height"], word["height"]) * 0.28
        ), None)
        if row is None:
            rows.append([word])
        else:
            row.append(word)

    tight_gaps = []
    for row in rows:
        row.sort(key=lambda item: item["bbox"][0])
        for first, second in zip(row, row[1:]):
            gap = second["bbox"][0] - first["bbox"][2]
            min_gap = max(1.0, min(first["height"], second["height"]) * 0.09)
            if gap < min_gap:
                tight_gaps.append({
                    "left_word": first["text"], "right_word": second["text"],
                    "gap_pt": round(gap, 3), "minimum_pt": round(min_gap, 3),
                })

    return {
        "text_word_count": len(normalized),
        "text_collision_count": len(collisions),
        "text_collisions": collisions[:40],
        "tight_word_gap_count": len(tight_gaps),
        "tight_word_gaps": tight_gaps[:40],
        "out_of_page_text_count": len(out_of_page),
        "out_of_page_text": out_of_page[:20],
    }


def inspect_pdf_layout(
    pdf_path: str | Path,
    *,
    expected_system_count: int | None = None,
    expected_systems_per_page: list[int] | None = None,
    dpi: int = 144,
) -> dict[str, Any]:
    path = Path(pdf_path)
    pages = []
    total_text_words = 0
    collision_total = 0
    tight_gap_total = 0
    out_of_page_total = 0
    with fitz.open(path) as document:
        for page_index, page in enumerate(document, 1):
            count, systems = _staff_system_count(page, dpi=dpi)
            geometry = _text_geometry(page)
            total_text_words += geometry["text_word_count"]
            collision_total += geometry["text_collision_count"]
            tight_gap_total += geometry["tight_word_gap_count"]
            out_of_page_total += geometry["out_of_page_text_count"]
            pages.append({
                "page": page_index,
                "systems_detected": count,
                "systems": systems,
                "page_size_pt": [round(page.rect.width, 2), round(page.rect.height, 2)],
                "page_size_mm": [
                    round(page.rect.width * 25.4 / 72, 2),
                    round(page.rect.height * 25.4 / 72, 2),
                ],
                "text_geometry": geometry,
            })

    actual_counts = [page["systems_detected"] for page in pages]
    actual_total = sum(actual_counts)
    warnings = []
    if expected_system_count is not None and actual_total != expected_system_count:
        warnings.append({
            "code": "pdf_source_system_count_mismatch",
            "expected": expected_system_count,
            "actual": actual_total,
            "message": "Số hệ khuông trong PDF thật khác số hệ dự kiến từ layout plan.",
        })
    if expected_systems_per_page and actual_counts != expected_systems_per_page:
        warnings.append({
            "code": "pdf_systems_per_page_mismatch",
            "expected": expected_systems_per_page,
            "actual": actual_counts,
            "message": "Phân bổ hệ khuông giữa các trang khác layout plan.",
        })
    if len(actual_counts) > 1 and actual_counts[-1] == 1 and max(actual_counts[:-1], default=0) >= 3:
        warnings.append({
            "code": "orphan_last_system",
            "page": len(actual_counts),
            "message": "Trang cuối chỉ có một hệ khuông; kiểm tra ngắt trang.",
        })
    if collision_total:
        warnings.append({
            "code": "pdf_text_collisions",
            "count": collision_total,
            "message": "Có các hộp chữ giao nhau trong PDF; cần kiểm tra lyric/chord labels.",
        })
    if out_of_page_total:
        warnings.append({
            "code": "pdf_text_out_of_page",
            "count": out_of_page_total,
            "message": "Có text vượt ra ngoài vùng trang PDF.",
        })
    if tight_gap_total:
        warnings.append({
            "code": "pdf_tight_word_gaps",
            "count": tight_gap_total,
            "message": "Có khoảng cách giữa các từ quá hẹp; kiểm tra các dòng lời ca.",
        })

    geometry_status = "PASS" if not (collision_total or out_of_page_total or tight_gap_total) else "REVIEW"
    return {
        "engine": "ScoreFlow PDF Visual QA",
        "version": "1.2.0",
        "pdf_file": path.name,
        "pages": len(pages),
        "actual_systems_per_page": actual_counts,
        "actual_system_count": actual_total,
        "expected_system_count": expected_system_count,
        "expected_systems_per_page": expected_systems_per_page,
        "text_geometry_status": geometry_status,
        "text_word_count": total_text_words,
        "text_collision_count": collision_total,
        "tight_word_gap_count": tight_gap_total,
        "out_of_page_text_count": out_of_page_total,
        "status": "PASS" if not warnings else "REVIEW",
        "warnings": warnings,
        "staffless_pages": [index for index, count in enumerate(actual_counts, 1) if count == 0],
        "page_details": pages,
        "method": f"Actual PDF rasterized at {dpi} DPI for staff-system detection; PyMuPDF text boxes independently checked for overlap, tight word gaps and page overflow.",
    }
