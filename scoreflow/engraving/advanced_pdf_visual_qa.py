#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Advanced ScoreFlow PDF raster/text-geometry QA, migrated from the archive branch."""
from __future__ import annotations

from itertools import combinations
from pathlib import Path
from typing import Any
import unicodedata

import cv2
import pymupdf as fitz
import numpy as np
from lxml import etree

MIN_LYRIC_WORD_GAP_MM = 3.0
MIN_LYRIC_WORD_GAP_PT = MIN_LYRIC_WORD_GAP_MM * 72.0 / 25.4
MIN_LYRIC_STAFF_CLEARANCE_PT = 10.0
MIN_LYRIC_CHORD_GAP_PT = 14.0
MIN_PAGE_EDGE_CLEARANCE_MM = 6.35
MIN_PAGE_EDGE_CLEARANCE_PT = MIN_PAGE_EDGE_CLEARANCE_MM * 72.0 / 25.4
TARGET_PAGE_SIZE_MM = (406.4, 228.6)
PAGE_SIZE_TOLERANCE_MM = 0.5
MIN_MULTI_SYSTEM_VERTICAL_OCCUPANCY = 0.28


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
    text_word_boxes = page.get_text('words')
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
            common_left = max(x[0] for x in x_ranges)
            common_right = min(x[1] for x in x_ranges)
            common_overlap_ratio = max(0, common_right - common_left) / max(1, right - left)
            line_widths = np.asarray([x[1] - x[0] for x in x_ranges], dtype=float)
            mean_line_width = float(line_widths.mean()) if len(line_widths) else 0.0
            line_width_cv = (
                float(line_widths.std() / mean_line_width)
                if mean_line_width > 0 else 1.0
            )
        else:
            left, right = 0, binary.shape[1] - 1
            common_overlap_ratio, line_width_cv = 0.0, 1.0
        width_ratio = (right - left) / max(1, binary.shape[1])

        # A narrow band can still be a genuine short staff, so horizontal
        # alignment alone must not decide it. Lyric glyphs can also create
        # several aligned horizontal strokes; unlike staff rules, those
        # strokes sit inside extractable PDF text-word boxes. Cross-check the
        # candidate line positions against text geometry before accepting a
        # narrow candidate as notation.
        line_text_overlap_ratio = 0.0
        text_band_overlap_ratio = 0.0
        if x_ranges and group:
            left_pt = left / scale
            right_pt = right / scale
            top_pt = group[0] / scale
            bottom_pt = group[-1] / scale
            band_height_pt = max(1.0, bottom_pt - top_pt)
            required_text_overlap_pt = max(
                1.0, min(4.0, (right_pt - left_pt) * 0.02)
            )
            covered_lines = 0
            for y_px in group:
                y_pt = y_px / scale
                covered = any(
                    max(0.0, min(right_pt, float(word[2])) - max(left_pt, float(word[0])))
                    >= required_text_overlap_pt
                    and float(word[1]) - 0.75 <= y_pt <= float(word[3]) + 0.75
                    for word in text_word_boxes
                )
                covered_lines += int(covered)
            line_text_overlap_ratio = covered_lines / len(group)

            # A single large lyric word can generate several aligned bands
            # even though its PDF word box covers only 2-3 of the five line
            # peaks. Measure overlap with the complete candidate envelope so
            # the test remains stable across font sizes and page geometries.
            for word in text_word_boxes:
                horizontal_overlap = max(
                    0.0,
                    min(right_pt, float(word[2])) - max(left_pt, float(word[0])),
                )
                vertical_overlap = max(
                    0.0,
                    min(bottom_pt, float(word[3])) - max(top_pt, float(word[1])),
                )
                if horizontal_overlap >= required_text_overlap_pt:
                    text_band_overlap_ratio = max(
                        text_band_overlap_ratio,
                        vertical_overlap / band_height_pt,
                    )

        # Keep genuine short final systems: reject a narrow candidate only
        # when a substantial part of its five-line envelope is occupied by
        # extractable text. A real short staff with lyrics below its bottom
        # line remains detectable because those word boxes do not overlap it.
        if width_ratio < 0.45 and (
            text_band_overlap_ratio >= 0.35 or line_text_overlap_ratio >= 0.80
        ):
            continue

        # True staff lines normally share almost the same horizontal extent.
        # Lyric glyph strokes can form five short horizontal bands whose
        # left/right edges vary from row to row.
        if width_ratio < 0.45 and (
            common_overlap_ratio < 0.55 or line_width_cv > 0.40
        ):
            continue
        systems.append({
            "top_px": group[0],
            "bottom_px": group[-1],
            "detected_staff_lines": len(group),
            "top_ratio": round(group[0] / binary.shape[0], 4),
            "bottom_ratio": round(group[-1] / binary.shape[0], 4),
            "left_ratio": round(left / binary.shape[1], 4),
            "right_ratio": round(right / binary.shape[1], 4),
            "width_ratio": round(width_ratio, 4),
            "line_extent_overlap_ratio": round(common_overlap_ratio, 4),
            "line_extent_width_cv": round(line_width_cv, 4),
            "line_text_overlap_ratio": round(line_text_overlap_ratio, 4),
            "text_band_overlap_ratio": round(text_band_overlap_ratio, 4),
        })
    return len(systems), systems



def _normalize_token(value: str) -> str:
    value = unicodedata.normalize("NFC", str(value or "")).casefold().strip()
    return "".join(
        character for character in value
        if not unicodedata.category(character).startswith("P")
        and character != "\u00ad"
    )


def _lyric_token_inventory(values: list[str] | None) -> set[str] | None:
    if values is None:
        return None
    tokens: set[str] = set()
    for value in values:
        for raw_token in str(value or "").split():
            token = _normalize_token(raw_token)
            if token:
                tokens.add(token)
    return tokens


def musicxml_lyric_word_sequences(musicxml_path: str | Path | None) -> list[list[str]]:
    """Return complete lyric words in source order, separated by part/staff/voice/verse.

    MusicXML syllabic begin/middle/end fragments are joined into one word.
    This prevents a valid multisyllabic word split across notes from being
    misreported as two adjacent words fused together in the PDF.
    """
    if not musicxml_path:
        return []
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.parse(str(musicxml_path), parser).getroot()
    sequences: dict[tuple[str, str, str, str], list[tuple[str, str]]] = {}
    for part in (node for node in root if etree.QName(node).localname == "part"):
        part_id = part.get("id", "")
        for measure in (node for node in part if etree.QName(node).localname == "measure"):
            for note in (node for node in measure if etree.QName(node).localname == "note"):
                voice_node = next((node for node in note if etree.QName(node).localname == "voice"), None)
                staff_node = next((node for node in note if etree.QName(node).localname == "staff"), None)
                voice = (voice_node.text or "").strip() if voice_node is not None else "1"
                staff = (staff_node.text or "").strip() if staff_node is not None else "1"
                for lyric in (node for node in note if etree.QName(node).localname == "lyric"):
                    text_node = next((node for node in lyric if etree.QName(node).localname == "text"), None)
                    text_value = (text_node.text or "").strip() if text_node is not None else ""
                    if not text_value:
                        continue
                    syllabic_node = next((node for node in lyric if etree.QName(node).localname == "syllabic"), None)
                    syllabic = (syllabic_node.text or "").strip().casefold() if syllabic_node is not None else "single"
                    key = (part_id, staff, voice, lyric.get("number", "1"))
                    sequences.setdefault(key, []).append((syllabic, text_value))

    result: list[list[str]] = []
    for sequence in sequences.values():
        words: list[str] = []
        pending: list[str] = []
        for syllabic, text_value in sequence:
            if syllabic == "begin":
                if pending:
                    pending = []
                pending = [text_value]
            elif syllabic == "middle":
                if pending:
                    pending.append(text_value)
                else:
                    pending = [text_value]
            elif syllabic == "end":
                if pending:
                    pending.append(text_value)
                    words.append("".join(pending))
                    pending = []
                else:
                    words.append(text_value)
            else:
                if pending:
                    # An incomplete source word is not a verified word boundary.
                    pending = []
                words.append(text_value)
        # Do not treat an unfinished begin/middle fragment as a complete word.
        if words:
            result.append(words)
    return result


def _fused_lyric_segments(token: str, lyric_sequence: list[str]) -> list[str] | None:
    """Find an exact contiguous lyric-token sequence fused into one PDF text box."""
    target = str(token or "")
    if not target or len(lyric_sequence) < 2:
        return None
    maximum = min(5, len(lyric_sequence))
    for size in range(2, maximum + 1):
        for start in range(0, len(lyric_sequence) - size + 1):
            candidate = lyric_sequence[start:start + size]
            if "".join(candidate) == target:
                return candidate
    return None


def _extract_visual_word_boxes(page: fitz.Page) -> list[tuple[float, float, float, float, str]]:
    """Extract words from character boxes without merging tight neighbours."""
    result: list[tuple[float, float, float, float, str]] = []
    raw = page.get_text("rawdict")
    for block in raw.get("blocks", []):
        if block.get("type", 0) != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                chars = span.get("chars", [])
                current_text: list[str] = []
                current_boxes: list[tuple[float, float, float, float]] = []

                def flush() -> None:
                    if not current_text or not current_boxes:
                        current_text.clear()
                        current_boxes.clear()
                        return
                    result.append((
                        min(box[0] for box in current_boxes),
                        min(box[1] for box in current_boxes),
                        max(box[2] for box in current_boxes),
                        max(box[3] for box in current_boxes),
                        "".join(current_text),
                    ))
                    current_text.clear()
                    current_boxes.clear()

                for char in chars:
                    value = str(char.get("c", ""))
                    if not value:
                        continue
                    if value.isspace():
                        flush()
                        continue
                    bbox = char.get("bbox")
                    if bbox and len(bbox) == 4:
                        box = tuple(float(item) for item in bbox)
                        if current_boxes:
                            previous = current_boxes[-1]
                            horizontal_gap = box[0] - previous[2]
                            glyph_height = max(
                                box[3] - box[1], previous[3] - previous[1], 1.0
                            )
                            # Split visually separate words even when the PDF
                            # extractor omitted whitespace between positioned runs.
                            if horizontal_gap > max(1.0, glyph_height * 0.08):
                                flush()
                        current_text.append(value)
                        current_boxes.append(box)
                flush()

                if not chars and span.get("text"):
                    bbox = span.get("bbox")
                    if bbox and len(bbox) == 4:
                        result.append((*[float(item) for item in bbox], str(span["text"])))
    return result


def _text_geometry(
    page: fitz.Page, *, staff_systems: list[dict[str, Any]] | None = None,
    dpi: int = 144, minimum_staff_clearance_pt: float = MIN_LYRIC_STAFF_CLEARANCE_PT,
    lyric_tokens: list[str] | None = None,
    chord_tokens: list[str] | None = None,
    lyric_word_sequences: list[list[str]] | None = None,
    minimum_page_edge_clearance_pt: float = MIN_PAGE_EDGE_CLEARANCE_PT,
) -> dict[str, Any]:
    lyric_inventory = _lyric_token_inventory(lyric_tokens)
    chord_inventory = _lyric_token_inventory(chord_tokens)
    lyric_sequences = [
        [
            _normalize_token(word)
            for word in sequence
            if _normalize_token(word)
        ]
        for sequence in (lyric_word_sequences or [])
    ]
    # Add complete words reconstructed from MusicXML syllabic boundaries to
    # the geometry classifier only. Keep caller-supplied lyric token counts
    # unchanged for report comparability.
    if lyric_inventory is not None:
        complete_word_tokens = {
            token
            for sequence in lyric_sequences
            for word in sequence
            if (token := _normalize_token(word))
        }
        lyric_inventory.update(complete_word_tokens)
    words = _extract_visual_word_boxes(page)
    page_rect = page.rect
    scale = float(dpi) / 72.0
    normalized: list[dict[str, Any]] = []
    out_of_page = []
    for item in words:
        x0, y0, x1, y1, text = item[:5]
        text = str(text).strip()
        if not text:
            continue
        token = _normalize_token(text)
        record = {
            "text": text,
            "token": token,
            "is_lyric": lyric_inventory is None or token in lyric_inventory,
            "is_chord": chord_inventory is not None and token in chord_inventory,
            "bbox": [float(x0), float(y0), float(x1), float(y1)],
            "cy": (y0 + y1) / 2,
            "height": max(0.1, y1 - y0),
        }
        normalized.append(record)
        if x0 < 1.0 or y0 < 1.0 or x1 > page_rect.width - 1.0 or y1 > page_rect.height - 1.0:
            out_of_page.append({"text": text, "bbox": record["bbox"]})

    # A missing inter-word gap may cause adjacent lyric tokens to be extracted
    # as one PDF word box. Detect only exact concatenations of consecutive
    # source lyric tokens; do not rewrite the PDF text or MusicXML.
    fused_lyric_words = []
    if lyric_inventory is not None and lyric_sequences:
        for word in normalized:
            if word["is_lyric"] or word["is_chord"] or not word["token"]:
                continue
            segments = next((
                match
                for sequence in lyric_sequences
                if (match := _fused_lyric_segments(word["token"], sequence))
            ), None)
            if segments:
                # Reclassify a proven concatenation as lyric geometry too, so
                # staff/chord/page-edge checks do not silently skip fused words.
                word["is_lyric"] = True
                fused_lyric_words.append({
                    "text": word["text"],
                    "segments": segments,
                    "bbox": word["bbox"],
                })

    lyric_inventory_match_mode = "exact" if lyric_inventory is not None else "not_supplied"
    if lyric_inventory is not None and not any(word["is_lyric"] for word in normalized):
        # Legacy/subset PDF fonts sometimes expose unusable ToUnicode glyphs.
        # When no source token matches, recover the lyric lane spatially.
        ordered_staff = sorted(staff_systems or [], key=lambda item: float(item.get("top_px", 0)))
        for staff_index, staff in enumerate(ordered_staff):
            staff_bottom_pt = float(staff.get("bottom_px", 0)) / scale
            next_top_pt = (
                float(ordered_staff[staff_index + 1].get("top_px", 0)) / scale
                if staff_index + 1 < len(ordered_staff)
                else page_rect.height - 24.0
            )
            staff_left_pt = float(staff.get("left_ratio", 0.0)) * page_rect.width
            staff_right_pt = float(staff.get("right_ratio", 1.0)) * page_rect.width
            for word in normalized:
                x0, y0, x1, y1 = word["bbox"]
                if word["is_chord"] or not word["token"]:
                    continue
                if (
                    x1 > staff_left_pt and x0 < staff_right_pt
                    and y0 >= staff_bottom_pt
                    and y0 < next_top_pt
                ):
                    word["is_lyric"] = True
        lyric_inventory_match_mode = "spatial_fallback_no_text_layer_matches"

    # Keep lyric and chord glyphs inside the same physical safe margin
    # used by the 16:9 page contract. Being technically inside the PDF page is
    # not enough: text within this keep-out band can be clipped by TV overscan,
    # print trimming, or a viewer's fit-to-screen crop.
    page_edge_clearance_issues = []
    for word in normalized:
        if not (word["is_lyric"] or word["is_chord"]):
            continue
        x0, y0, x1, y1 = word["bbox"]
        clearances = {
            "left": x0,
            "right": page_rect.width - x1,
            "top": y0,
            "bottom": page_rect.height - y1,
        }
        unsafe_edges = {
            edge: round(float(clearance), 2)
            for edge, clearance in clearances.items()
            if clearance < minimum_page_edge_clearance_pt
        }
        if unsafe_edges:
            page_edge_clearance_issues.append({
                "text": word["text"],
                "unsafe_edges_pt": unsafe_edges,
                "minimum_clearance_pt": round(minimum_page_edge_clearance_pt, 2),
                "bbox": word["bbox"],
            })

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

    # Word-gap checks should describe lyric readability, not chord labels or
    # unrelated metadata when the MusicXML lyric inventory is available.
    gap_candidates = [
        word for word in normalized
        if lyric_inventory is None or word["is_lyric"]
    ]
    rows: list[list[dict[str, Any]]] = []
    for word in sorted(gap_candidates, key=lambda item: (item["cy"], item["bbox"][0])):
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
            # Physical minimum: 3 mm between adjacent lyric word bounding boxes.
            min_gap = MIN_LYRIC_WORD_GAP_PT
            if gap < min_gap:
                tight_gaps.append({
                    "left_word": first["text"], "right_word": second["text"],
                    "gap_pt": round(gap, 3), "minimum_pt": round(min_gap, 3),
                })

    staff_clearance_issues = []
    scale = float(dpi) / 72.0
    non_lyric_dynamics = {"f", "p", "mf", "mp", "ff", "pp", "sf", "sfz", "fp"}
    for staff_index, staff in enumerate(staff_systems or [], 1):
        staff_top_pt = float(staff.get("top_px", 0)) / scale
        staff_bottom_pt = float(staff.get("bottom_px", 0)) / scale
        staff_left_pt = float(staff.get("left_ratio", 0.0)) * page_rect.width
        staff_right_pt = float(staff.get("right_ratio", 1.0)) * page_rect.width
        for word in normalized:
            token = word["token"]
            if lyric_inventory is not None and not word["is_lyric"]:
                continue
            if token in non_lyric_dynamics:
                continue
            x0, y0, x1, y1 = word["bbox"]
            # Exclude labels entirely above the staff, but retain glyphs whose
            # bounding boxes cross into the staff envelope (e.g. accent marks).
            if x1 <= staff_left_pt or x0 >= staff_right_pt or y1 < staff_top_pt:
                continue
            if y0 > staff_bottom_pt + 18.0:
                continue
            clearance = y0 - staff_bottom_pt
            if clearance < minimum_staff_clearance_pt:
                staff_clearance_issues.append({
                    "staff_system": staff_index, "text": word["text"],
                    "clearance_pt": round(clearance, 2),
                    "minimum_pt": round(minimum_staff_clearance_pt, 2),
                    "bbox": word["bbox"], "staff_bottom_pt": round(staff_bottom_pt, 2),
                })

    lyric_chord_clearance_issues = []
    if chord_inventory:
        # Compare every lyric/chord pair on the page, not only text between
        # adjacent systems. Chord labels can collide with lyrics in the same
        # system when note spacing is insufficient, as well as across a
        # system boundary. Bounding-box overlap is represented as a negative
        # vertical gap; separate boxes must retain the physical 14 pt gap.
        lyric_words = [word for word in normalized if word["is_lyric"]]
        chord_words = [word for word in normalized if word["is_chord"]]
        for lyric in lyric_words:
            for chord in chord_words:
                if lyric is chord or lyric["bbox"] == chord["bbox"]:
                    continue
                overlap_x = min(lyric["bbox"][2], chord["bbox"][2]) - max(lyric["bbox"][0], chord["bbox"][0])
                if overlap_x <= 0.8:
                    continue
                lyric_top, lyric_bottom = lyric["bbox"][1], lyric["bbox"][3]
                chord_top, chord_bottom = chord["bbox"][1], chord["bbox"][3]
                overlap_y = min(lyric_bottom, chord_bottom) - max(lyric_top, chord_top)
                if overlap_y > 0.0:
                    vertical_gap = -overlap_y
                elif lyric_bottom <= chord_top:
                    vertical_gap = chord_top - lyric_bottom
                else:
                    vertical_gap = lyric_top - chord_bottom
                if vertical_gap < MIN_LYRIC_CHORD_GAP_PT:
                    lyric_chord_clearance_issues.append({
                        "scope": "same_page",
                        "lyric": lyric["text"],
                        "chord": chord["text"],
                        "vertical_gap_pt": round(vertical_gap, 2),
                        "required_gap_pt": MIN_LYRIC_CHORD_GAP_PT,
                        "overlap_x_pt": round(overlap_x, 2),
                        "overlap_y_pt": round(max(0.0, overlap_y), 2),
                        "lyric_bbox": lyric["bbox"],
                        "chord_bbox": chord["bbox"],
                    })

    return {
        "text_word_count": len(normalized),
        "text_collision_count": len(collisions),
        "text_collisions": collisions[:40],
        "fused_lyric_word_count": len(fused_lyric_words),
        "fused_lyric_words": fused_lyric_words[:40],
        "lyric_chord_clearance_issue_count": len(lyric_chord_clearance_issues),
        "lyric_chord_clearance_issues": lyric_chord_clearance_issues[:40],
        "tight_word_gap_count": len(tight_gaps),
        "tight_word_gaps": tight_gaps[:40],
        "out_of_page_text_count": len(out_of_page),
        "out_of_page_text": out_of_page[:20],
        "page_edge_clearance_issue_count": len(page_edge_clearance_issues),
        "page_edge_clearance_issues": page_edge_clearance_issues[:40],
        "minimum_page_edge_clearance_pt": round(minimum_page_edge_clearance_pt, 2),
        "staff_lyric_clearance_issue_count": len(staff_clearance_issues),
        "staff_lyric_clearance_issues": staff_clearance_issues[:40],
        "minimum_staff_clearance_pt": minimum_staff_clearance_pt,
        "lyric_inventory_supplied": lyric_inventory is not None,
        "lyric_inventory_match_mode": lyric_inventory_match_mode,
        "lyric_tokens_checked": sum(1 for word in normalized if word["is_lyric"]),
    }



def musicxml_chord_tokens(musicxml_path: str | Path | None) -> list[str]:
    """Return visible chord symbols from MusicXML for PDF geometry classification."""
    if not musicxml_path:
        return []
    try:
        from lxml import etree
        from chord_ocr import _visible_harmony_symbol, parse_chord_symbol
        root = etree.parse(
            str(musicxml_path),
            etree.XMLParser(resolve_entities=False, no_network=True, recover=False),
        ).getroot()
    except Exception:
        return []
    values: list[str] = []
    for harmony in (node for node in root.iter() if etree.QName(node).localname == "harmony"):
        symbol = _visible_harmony_symbol(harmony)
        if symbol:
            values.append(symbol)
    for words in (node for node in root.iter() if etree.QName(node).localname == "words"):
        value = (words.text or "").strip()
        parsed = parse_chord_symbol(value) if value else None
        if parsed and parsed["symbol"] not in values:
            values.append(parsed["symbol"])
    return values


def inspect_pdf_layout(
    pdf_path: str | Path,
    *,
    expected_system_count: int | None = None,
    expected_systems_per_page: list[int] | None = None,
    lyric_tokens: list[str] | None = None,
    chord_tokens: list[str] | None = None,
    lyric_word_sequences: list[list[str]] | None = None,
    expected_page_size_mm: tuple[float, float] | None = None,
    page_size_tolerance_mm: float = PAGE_SIZE_TOLERANCE_MM,
    min_multi_system_vertical_occupancy: float = MIN_MULTI_SYSTEM_VERTICAL_OCCUPANCY,
    minimum_page_edge_clearance_pt: float = MIN_PAGE_EDGE_CLEARANCE_PT,
    dpi: int = 144,
) -> dict[str, Any]:
    path = Path(pdf_path)
    pages = []
    total_text_words = 0
    collision_total = 0
    tight_gap_total = 0
    out_of_page_total = 0
    staff_clearance_total = 0
    lyric_chord_clearance_total = 0
    page_edge_clearance_total = 0
    with fitz.open(path) as document:
        for page_index, page in enumerate(document, 1):
            count, systems = _staff_system_count(page, dpi=dpi)
            geometry = _text_geometry(
                page, staff_systems=systems, dpi=dpi, lyric_tokens=lyric_tokens,
                chord_tokens=chord_tokens,
                lyric_word_sequences=lyric_word_sequences,
                minimum_page_edge_clearance_pt=minimum_page_edge_clearance_pt,
            )
            total_text_words += geometry["text_word_count"]
            collision_total += geometry["text_collision_count"]
            tight_gap_total += geometry["tight_word_gap_count"]
            out_of_page_total += geometry["out_of_page_text_count"]
            staff_clearance_total += geometry["staff_lyric_clearance_issue_count"]
            lyric_chord_clearance_total += geometry["lyric_chord_clearance_issue_count"]
            page_edge_clearance_total += geometry["page_edge_clearance_issue_count"]
            pages.append({
                "page": page_index,
                "systems_detected": count,
                "systems": systems,
                "page_size_pt": [round(page.rect.width, 2), round(page.rect.height, 2)],
                "page_size_mm": [
                    round(page.rect.width * 25.4 / 72, 2),
                    round(page.rect.height * 25.4 / 72, 2),
                ],
                "vertical_occupancy_ratio": (
                    round(
                        max(item["bottom_ratio"] for item in systems)
                        - min(item["top_ratio"] for item in systems), 4
                    ) if systems else 0.0
                ),
                "text_geometry": geometry,
            })

    actual_counts = [page["systems_detected"] for page in pages]
    actual_total = sum(actual_counts)
    staffless_pages = [index for index, count in enumerate(actual_counts, 1) if count == 0]
    warnings = []
    page_size_mismatches = []
    underfilled_pages = []
    for item in pages:
        actual_size = item["page_size_mm"]
        if expected_page_size_mm is not None and (
            abs(actual_size[0] - float(expected_page_size_mm[0])) > page_size_tolerance_mm
            or abs(actual_size[1] - float(expected_page_size_mm[1])) > page_size_tolerance_mm
        ):
            page_size_mismatches.append({
                "page": item["page"], "expected_mm": list(expected_page_size_mm),
                "actual_mm": actual_size,
            })
        occupancy = item["vertical_occupancy_ratio"]
        if (
            item["systems_detected"] >= 2
            and occupancy < min_multi_system_vertical_occupancy
        ):
            underfilled_pages.append({
                "page": item["page"], "systems_detected": item["systems_detected"],
                "vertical_occupancy_ratio": occupancy,
                "minimum_ratio": min_multi_system_vertical_occupancy,
            })
    if page_size_mismatches:
        warnings.append({
            "code": "pdf_page_size_mismatch",
            "pages": page_size_mismatches,
            "message": "Kích thước trang PDF không khớp khổ trình chiếu 16:9 đã chọn.",
        })
    if underfilled_pages:
        warnings.append({
            "code": "pdf_page_underfilled",
            "pages": underfilled_pages,
            "message": "Các hệ khuông chiếm quá ít chiều cao trang; có thể đang để thừa khoảng trắng lớn.",
        })
    if staffless_pages:
        warnings.append({
            "code": "pdf_page_without_staff",
            "pages": staffless_pages,
            "message": "Có trang PDF không phát hiện được hệ khuông; kiểm tra trang trắng hoặc nội dung nhạc bị mất.",
        })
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
    fused_lyric_total = sum(
        page["text_geometry"]["fused_lyric_word_count"] for page in pages
    )
    if fused_lyric_total:
        warnings.append({
            "code": "pdf_fused_lyric_words",
            "count": fused_lyric_total,
            "message": "Một hộp chữ PDF chứa nhiều từ lời ca liền nhau mà không có khoảng cách đọc được.",
        })
    if out_of_page_total:
        warnings.append({
            "code": "pdf_text_out_of_page",
            "count": out_of_page_total,
            "message": "Có text vượt ra ngoài vùng trang PDF.",
        })
    if page_edge_clearance_total:
        warnings.append({
            "code": "pdf_text_inside_unsafe_page_edge_margin",
            "count": page_edge_clearance_total,
            "minimum_clearance_pt": round(minimum_page_edge_clearance_pt, 2),
            "message": "Lời ca/hợp âm nằm trong vùng lề an toàn; có nguy cơ bị cắt khi trình chiếu hoặc in.",
        })
    if lyric_chord_clearance_total:
        warnings.append({
            "code": "pdf_lyric_chord_cross_system_collision",
            "count": lyric_chord_clearance_total,
            "message": "Lời ca và hợp âm trên cùng trang quá sát hoặc chồng lấn trong cùng hệ hoặc giữa các hệ.",
        })
    if staff_clearance_total:
        warnings.append({
            "code": "pdf_lyric_staff_clearance",
            "count": staff_clearance_total,
            "message": "Một số lời ca nằm quá sát hoặc chồng lên khuông nhạc.",
        })
    if tight_gap_total:
        warnings.append({
            "code": "pdf_tight_word_gaps",
            "count": tight_gap_total,
            "message": "Có khoảng cách giữa các từ quá hẹp; kiểm tra các dòng lời ca.",
        })

    geometry_status = "PASS" if not (
        collision_total or out_of_page_total or tight_gap_total or staff_clearance_total
        or lyric_chord_clearance_total or page_edge_clearance_total or fused_lyric_total
    ) else "REVIEW"
    return {
        "engine": "ScoreFlow PDF Visual QA",
        "version": "1.8.0",
        "pdf_file": path.name,
        "pages": len(pages),
        "actual_systems_per_page": actual_counts,
        "actual_system_count": actual_total,
        "expected_system_count": expected_system_count,
        "expected_systems_per_page": expected_systems_per_page,
        "expected_page_size_mm": list(expected_page_size_mm) if expected_page_size_mm else None,
        "page_size_tolerance_mm": page_size_tolerance_mm,
        "page_size_mismatches": page_size_mismatches,
        "underfilled_pages": underfilled_pages,
        "text_geometry_status": geometry_status,
        "text_word_count": total_text_words,
        "text_collision_count": collision_total,
        "fused_lyric_word_count": fused_lyric_total,
        "tight_word_gap_count": tight_gap_total,
        "out_of_page_text_count": out_of_page_total,
        "page_edge_clearance_issue_count": page_edge_clearance_total,
        "minimum_page_edge_clearance_pt": round(minimum_page_edge_clearance_pt, 2),
        "staff_lyric_clearance_issue_count": staff_clearance_total,
        "lyric_chord_clearance_issue_count": lyric_chord_clearance_total,
        "status": "PASS" if not warnings else "REVIEW",
        "warnings": warnings,
        "staffless_pages": staffless_pages,
        "page_details": pages,
        "lyric_inventory_supplied": lyric_tokens is not None,
        "method": f"Actual PDF rasterized at {dpi} DPI for staff-system detection; page size checked against expected physical dimensions; multi-system vertical occupancy measured; PyMuPDF text boxes checked for lyric-only staff clearance and lyric word gaps, all-text overlap, page overflow, lyric/chord safe-edge margins, and fused lyric-word detection using MusicXML syllabic boundaries at {dpi} DPI.",
    }
