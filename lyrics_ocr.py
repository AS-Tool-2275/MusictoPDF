#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Vietnamese lyric OCR with conservative notehead alignment.

OCR reads only lyric bands from the untouched source. Chord-symbol rows are
filtered out. Words are attached only when source and OMR geometry match and
the OMR note sequence can be aligned to MusicXML pitches in order.
"""
from __future__ import annotations

import json
import math
import re
import subprocess
import tempfile
import unicodedata
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

import pymupdf as fitz
from lxml import etree
from PIL import Image

from source_preprocessor import detect_staff_bands

_STEP = {"C": 0, "D": 1, "E": 2, "F": 3, "G": 4, "A": 5, "B": 6}
_CHORD = re.compile(r"^[A-G](?:#|b|♯|♭)?(?:maj|min|m|M|dim|aug|sus|add|\d|\+|-)*(?:/[A-G](?:#|b)?)?$", re.I)
_SECTION_MARKER = re.compile(r"^\s*(?:ĐK|D\.?K\.?|ĐIỆP\s*KHÚC)\s*[:.)-]?\s*", re.I)
_VERSE_MARKER = re.compile(r"^\s*(\d{1,2})[.)]\s*")


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _child(node: etree._Element, name: str) -> etree._Element | None:
    return next((item for item in node if _local(item) == name), None)


def _text(node: etree._Element | None) -> str:
    return (node.text or "").strip() if node is not None else ""


def _pitch_index(
    note: etree._Element,
    typed_note: Any | None = None,
) -> int | None:
    """Return the diatonic pitch index, preferring the typed Music Model value."""
    if typed_note is not None:
        pitch_data = getattr(typed_note, "pitch", None)
        if pitch_data is None:
            return None
        step = str(pitch_data.step).upper()
        octave = pitch_data.octave
    else:
        pitch = _child(note, "pitch")
        if pitch is None:
            return None
        step = _text(_child(pitch, "step")).upper()
        octave = _text(_child(pitch, "octave"))
    if step not in _STEP:
        return None
    try:
        return int(octave) * 7 + _STEP[step]
    except (TypeError, ValueError):
        return None


def _render_pages(
    sources: list[Path],
    selected_pdf_pages: list[int] | None,
    dpi: int,
) -> list[Image.Image]:
    pages: list[Image.Image] = []
    selected = set(selected_pdf_pages or [])
    for source in sources:
        if source.suffix.lower() == ".pdf":
            with fitz.open(source) as document:
                for number, page in enumerate(document, 1):
                    if selected and number not in selected:
                        continue
                    pix = page.get_pixmap(
                        matrix=fitz.Matrix(dpi / 72.0, dpi / 72.0),
                        alpha=False,
                        colorspace=fitz.csRGB,
                    )
                    pages.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
        else:
            with Image.open(source) as image:
                pages.append(image.convert("RGB"))
    return pages


def _ocr_lines(image: Image.Image, language: str = "vie") -> list[dict[str, Any]]:
    """Recognize a full page twice so isolated/accented lyric tokens are not lost.

    PSM 6 provides the main reading order. PSM 11 is a conservative recovery
    pass for sparse or detached glyph groups. Both passes inspect the complete
    page, never a crop that could clip Vietnamese tone/shape marks.
    """
    with tempfile.TemporaryDirectory(prefix="scoreflow_lyrics_") as td:
        path = Path(td) / "source-page.png"
        image.convert("RGB").save(path, format="PNG")

        def run_pass(psm: int):
            return subprocess.run(
                ["tesseract", str(path), "stdout", "-l", language, "--psm", str(psm), "tsv"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )

        def parse_tsv(raw_text: str) -> list[dict[str, Any]]:
            raw_lines = raw_text.splitlines()
            if not raw_lines:
                return []
            header = raw_lines[0].split("\t")
            positions = {name: index for index, name in enumerate(header)}
            required = {
                "level", "block_num", "par_num", "line_num",
                "left", "top", "width", "height", "conf", "text",
            }
            if not required.issubset(positions):
                raise RuntimeError("Unexpected Tesseract TSV format.")
            grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
            for raw in raw_lines[1:]:
                cells = raw.split("\t")
                if len(cells) < len(header):
                    continue
                try:
                    if int(cells[positions["level"]]) != 5:
                        continue
                    word = unicodedata.normalize("NFC", cells[positions["text"]].strip())
                    confidence = float(cells[positions["conf"]])
                    left = int(cells[positions["left"]])
                    top = int(cells[positions["top"]])
                    width = int(cells[positions["width"]])
                    height = int(cells[positions["height"]])
                except (ValueError, TypeError, IndexError):
                    continue
                if not word or confidence < 18 or width <= 0 or height <= 0:
                    continue
                key = tuple(
                    cells[positions[name]]
                    for name in ("block_num", "par_num", "line_num")
                )
                grouped[key].append({
                    "text": word,
                    "confidence": confidence,
                    "x": (left + width / 2) / image.width,
                    "y": (top + height / 2) / image.height,
                    "x_left": left / image.width,
                    "x_right": (left + width) / image.width,
                    "left": left,
                    "top": top,
                    "width": width,
                    "height": height,
                })
            parsed = []
            for words in grouped.values():
                words.sort(key=lambda item: item["left"])
                line_text = " ".join(item["text"] for item in words).strip()
                if line_text:
                    parsed.append({
                        "text": line_text,
                        "words": words,
                        "confidence": sum(item["confidence"] for item in words) / len(words),
                        "y": sum(item["y"] for item in words) / len(words),
                        "top": min(item["top"] for item in words),
                        "bottom": max(item["top"] + item["height"] for item in words),
                    })
            return sorted(
                parsed,
                key=lambda item: (
                    item["y"],
                    item["words"][0]["left"] if item["words"] else 0,
                ),
            )

        primary_proc = run_pass(6)
        if primary_proc.returncode:
            raise RuntimeError(primary_proc.stderr.strip() or "Tesseract Vietnamese OCR failed.")
        primary = parse_tsv(primary_proc.stdout)

        # PSM 11 is a recovery pass only. A failure here must not invalidate
        # the full-page PSM 6 recognition.
        alternate_proc = run_pass(11)
        if alternate_proc.returncode:
            return primary
        alternate = parse_tsv(alternate_proc.stdout)

    return _merge_ocr_candidate_lines(primary, alternate, image_height=image.height)


_VIETNAMESE_ONSETS = (
    "ngh", "ng", "gh", "gi", "kh", "ph", "th", "tr", "ch", "nh", "qu",
    "b", "c", "d", "đ", "g", "h", "k", "l", "m", "n", "p", "q", "r", "s", "t", "v", "x",
)
_VIETNAMESE_CODAS = ("ng", "nh", "ch", "c", "m", "n", "p", "t", "")
_VIETNAMESE_NUCLEI = {
    "a", "ai", "ao", "au", "ay", "e", "eo", "eu", "i", "ia", "ie", "ieu", "iu",
    "o", "oa", "oai", "oao", "oay", "oe", "oeo", "oi", "oo",
    "u", "ua", "ue", "ui", "uo", "uoi", "uou", "uy", "uye",
    "uya", "uyu", "uay", "y", "ye", "yeu",
}
_VIETNAMESE_VOWELS = set("aeiouy")


def _strip_vietnamese_marks(value: str) -> str:
    normalized = unicodedata.normalize("NFD", (value or "").casefold().replace("đ", "d"))
    return "".join(char for char in normalized if unicodedata.category(char) != "Mn")


def _is_plausible_vietnamese_syllable(value: str) -> bool:
    """Reject OCR garbage using Vietnamese syllable structure, not confidence alone."""
    token = unicodedata.normalize("NFC", (value or "").strip())
    # Tesseract often attaches source punctuation to the last syllable in a
    # lyric row. Validate the alphabetic core, but keep the original token so
    # commas/full stops remain in the MusicXML lyric text.
    core = token.strip(".,;:!?…'’\"“”()[]{}")
    if not core or not core.isalpha():
        return False
    base = _strip_vietnamese_marks(core)
    if len(base) == 1:
        return base in _VIETNAMESE_VOWELS
    onsets = ("",) + tuple(sorted(_VIETNAMESE_ONSETS, key=len, reverse=True))
    for onset in onsets:
        if onset and not base.startswith(onset):
            continue
        body = base[len(onset):]
        if not body:
            continue
        for coda in _VIETNAMESE_CODAS:
            if coda and not body.endswith(coda):
                continue
            nucleus = body[:-len(coda)] if coda else body
            if nucleus in _VIETNAMESE_NUCLEI:
                return True
    return False


def _vietnamese_diacritic_count(value: str) -> int:
    return sum(
        1 for character in unicodedata.normalize("NFD", value or "")
        if unicodedata.category(character) == "Mn"
    )


def _merge_ocr_candidate_lines(
    primary_lines: list[dict[str, Any]],
    alternate_lines: list[dict[str, Any]],
    *,
    image_height: int,
) -> list[dict[str, Any]]:
    """Merge second-pass words only when geometry and Vietnamese text support them."""
    merged = [
        {
            **line,
            "words": [dict(word) for word in line.get("words", [])],
        }
        for line in primary_lines
    ]

    for alternate_line in alternate_lines:
        for candidate in alternate_line.get("words", []):
            token = unicodedata.normalize("NFC", str(candidate.get("text", "")).strip())
            confidence = float(candidate.get("confidence", 0.0))
            if confidence < 40.0 or not _is_plausible_vietnamese_syllable(token):
                continue

            candidate_top = float(candidate.get("top", 0))
            candidate_bottom = candidate_top + float(candidate.get("height", 0))
            candidate_left = float(candidate.get("left", 0))
            candidate_right = candidate_left + float(candidate.get("width", 0))
            candidate_y = float(candidate.get("y", 0.0))
            best_overlap: tuple[dict[str, Any], dict[str, Any], float] | None = None

            for line in merged:
                for existing in line["words"]:
                    left = float(existing.get("left", 0))
                    right = left + float(existing.get("width", 0))
                    top = float(existing.get("top", 0))
                    bottom = top + float(existing.get("height", 0))
                    overlap_x = min(right, candidate_right) - max(left, candidate_left)
                    overlap_y = min(bottom, candidate_bottom) - max(top, candidate_top)
                    min_width = max(1.0, min(right - left, candidate_right - candidate_left))
                    min_height = max(1.0, min(bottom - top, candidate_bottom - candidate_top))
                    score = min(
                        max(0.0, overlap_x) / min_width,
                        max(0.0, overlap_y) / min_height,
                    )
                    if score >= 0.42 and (best_overlap is None or score > best_overlap[2]):
                        best_overlap = (line, existing, score)

            if best_overlap is not None:
                line, existing, _ = best_overlap
                existing_text = unicodedata.normalize("NFC", existing["text"])
                same_base = _strip_vietnamese_marks(existing_text) == _strip_vietnamese_marks(token)
                if (
                    same_base
                    and _vietnamese_diacritic_count(token) > _vietnamese_diacritic_count(existing_text)
                    and confidence >= float(existing.get("confidence", 0.0)) - 30.0
                ):
                    # Keep the primary bounding box: the alternate pass supplies
                    # better Vietnamese glyphs, not a different note alignment.
                    existing["text"] = token
                    existing["confidence"] = max(
                        float(existing.get("confidence", 0.0)), confidence
                    )
                continue

            # A PSM 11 token can recover a word wholly missed by PSM 6. Attach it
            # only to a nearby existing line and only if its x-range is empty.
            nearest_line = min(
                merged,
                key=lambda line: abs(float(line.get("y", 0.0)) - candidate_y),
                default=None,
            )
            if nearest_line is None:
                continue
            line_height_ratio = max(
                0.01,
                (float(nearest_line.get("bottom", 0)) - float(nearest_line.get("top", 0)))
                / max(1.0, float(image_height)),
            )
            if abs(float(nearest_line.get("y", 0.0)) - candidate_y) > max(
                0.012, line_height_ratio * 0.75
            ):
                continue
            overlaps_existing = any(
                min(
                    float(word.get("left", 0)) + float(word.get("width", 0)),
                    candidate_right,
                ) - max(float(word.get("left", 0)), candidate_left)
                > min(float(word.get("width", 0)), candidate_right - candidate_left) * 0.30
                for word in nearest_line["words"]
            )
            if overlaps_existing:
                continue
            existing_left = min(float(word.get("left", 0)) for word in nearest_line["words"])
            existing_right = max(
                float(word.get("left", 0)) + float(word.get("width", 0))
                for word in nearest_line["words"]
            )
            # Recover a missed word inside an existing text line, not isolated
            # chord letters or marks outside the lyric phrase.
            if candidate_left < existing_left - 6.0 or candidate_right > existing_right + 6.0:
                continue
            same_word_present = any(
                _strip_vietnamese_marks(word["text"]) == _strip_vietnamese_marks(token)
                for word in nearest_line["words"]
            )
            if not same_word_present:
                nearest_line["words"].append(dict(candidate))

    for line in merged:
        line["words"].sort(key=lambda word: float(word.get("left", 0)))
        words = line["words"]
        line["text"] = " ".join(word["text"] for word in words).strip()
        if words:
            line["confidence"] = sum(float(word["confidence"]) for word in words) / len(words)
            line["y"] = sum(float(word["y"]) for word in words) / len(words)
            line["top"] = min(float(word["top"]) for word in words)
            line["bottom"] = max(
                float(word["top"]) + float(word["height"]) for word in words
            )
    return sorted(merged, key=lambda line: (line["y"], line["words"][0]["left"] if line["words"] else 0))


def _expand_vietnamese_ocr_word(word: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep valid syllables; split a fused pair only when Vietnamese phonotactics support it."""
    token = unicodedata.normalize("NFC", str(word.get("text", "")).strip())
    if _is_plausible_vietnamese_syllable(token):
        return [word]
    if len(token) < 4 or not token.isalpha():
        return []

    candidates: list[tuple[int, str, str, bool]] = []
    for split_at in range(2, len(token) - 1):
        first, second = token[:split_at], token[split_at:]
        if _is_plausible_vietnamese_syllable(first) and _is_plausible_vietnamese_syllable(second):
            second_base = _strip_vietnamese_marks(second)
            starts_with_vowel = bool(second_base) and second_base[0] in _VIETNAMESE_VOWELS
            candidates.append((split_at, first, second, starts_with_vowel))
    if not candidates:
        return []
    vowel_start = [item for item in candidates if item[3]]
    if vowel_start:
        candidates = vowel_start
    if len(candidates) != 1:
        return []

    split_at, first, second, _ = candidates[0]
    left_edge = float(word.get("x_left", float(word.get("x", 0.0))))
    right_edge = float(word.get("x_right", float(word.get("x", 0.0))))
    if right_edge <= left_edge:
        return []
    ratio = split_at / len(token)
    split_x = left_edge + (right_edge - left_edge) * ratio
    confidence = float(word.get("confidence", 0.0))
    return [
        {
            **word,
            "text": first,
            "x": (left_edge + split_x) / 2,
            "x_left": left_edge,
            "x_right": split_x,
            "confidence": confidence * 0.98,
        },
        {
            **word,
            "text": second,
            "x": (split_x + right_edge) / 2,
            "x_left": split_x,
            "x_right": right_edge,
            "confidence": confidence * 0.98,
        },
    ]


def _has_unmatched_lyric_between(left_x: float, right_x: float, unmatched_x: Iterable[float]) -> bool:
    """A missing OCR syllable is not evidence of a melisma extender."""
    left, right = sorted((float(left_x), float(right_x)))
    return any(left < float(value) < right for value in unmatched_x)

def _is_chord_line(line: dict[str, Any]) -> bool:
    tokens = [re.sub(r"[^A-Za-z0-9#b♭♯/+\-]", "", word["text"]) for word in line["words"]]
    tokens = [value for value in tokens if value]
    if len(tokens) < 3:
        return False
    return sum(1 for value in tokens if _CHORD.fullmatch(value)) / len(tokens) >= 0.6


def _is_lyric_line(line: dict[str, Any]) -> bool:
    text = line["text"].lower()
    words = line["words"]
    if len(words) < 4 or _is_chord_line(line):
        return False
    if any(value in text for value in ("http://", "https://", "midi", ".pdf")):
        return False
    alpha = sum(any(char.isalpha() for char in word["text"]) for word in words)
    return alpha >= max(3, math.ceil(len(words) * 0.65))


def _systems(measures: list[dict[str, Any]], tolerance: float = 0.012) -> list[dict[str, Any]]:
    indexed = sorted(enumerate(measures), key=lambda item: (float(item[1].get("top", 0)), float(item[1].get("left", 0))))
    groups: list[list[tuple[int, dict[str, Any]]]] = []
    for item in indexed:
        top = float(item[1].get("top", 0))
        average = sum(float(entry[1].get("top", 0)) for entry in groups[-1]) / len(groups[-1]) if groups else 0
        if not groups or abs(top - average) > tolerance:
            groups.append([item])
        else:
            groups[-1].append(item)
    return [
        {
            "measure_indices": [index for index, _ in group],
            "top": min(float(m.get("top", 0)) for _, m in group),
            "bottom": max(float(m.get("bottom", 0)) for _, m in group),
            "left": min(float(m.get("left", 0)) for _, m in group),
            "right": max(float(m.get("right", 1)) for _, m in group),
        }
        for group in groups
    ]


def _lyric_lanes_for_systems(
    image: Image.Image,
    systems: list[dict[str, Any]],
) -> list[dict[str, float]]:
    """Find only the lyric band below each source staff system.

    The previous crop extended almost to the next staff top, so it included
    chord symbols above that next staff. Those symbols were then misread as
    extra lyric rows. Staff bands are detected on the untouched source page;
    grand-staff bands are grouped with their nearest OMR system.
    """
    bands = detect_staff_bands(image)
    if not bands or not systems:
        return []

    grouped: dict[int, list[Any]] = {index: [] for index in range(len(systems))}
    centers = [
        (float(system.get("top", 0)) + float(system.get("bottom", 1))) / 2
        for system in systems
    ]
    for band in bands:
        center = ((band.top + band.bottom) / 2) / max(1, image.height)
        target = min(range(len(systems)), key=lambda index: abs(center - centers[index]))
        grouped[target].append(band)

    lanes: list[dict[str, float]] = []
    for index in range(len(systems)):
        current = grouped[index]
        if not current:
            lanes.append({})
            continue
        staff_bottom = max(float(band.bottom) for band in current)
        spacing = float(sorted(band.spacing for band in current)[len(current) // 2])
        next_bands = [
            band.top
            for next_index in range(index + 1, len(systems))
            for band in grouped[next_index]
        ]
        crop_top = int(round(staff_bottom + 1.5 * spacing))
        if next_bands:
            next_staff_top = min(next_bands)
            crop_bottom = int(round(next_staff_top - 4.0 * spacing))
        else:
            crop_bottom = int(round(staff_bottom + 8.0 * spacing))
        crop_top = max(0, min(image.height, crop_top))
        crop_bottom = max(0, min(image.height, crop_bottom))
        lanes.append({
            "top": float(crop_top),
            "bottom": float(crop_bottom),
            "staff_bottom": staff_bottom,
            "spacing": spacing,
        })
    return lanes




def _validate_typed_note_matches_xml(
    note: etree._Element,
    typed_note: Any,
    *,
    part_id: str,
    measure_index: int,
    note_index: int,
) -> None:
    """Fail closed if typed note fields are stale or differ from the XML node."""
    pitch_node = _child(note, "pitch")
    typed_pitch = getattr(typed_note, "pitch", None)
    raw_pitch = None if pitch_node is None else (
        _text(_child(pitch_node, "step")).upper(),
        _text(_child(pitch_node, "alter")) or "0",
        _text(_child(pitch_node, "octave")),
    )
    model_pitch = None if typed_pitch is None else (
        str(typed_pitch.step).upper(),
        str(typed_pitch.alter) if typed_pitch.alter is not None else "0",
        str(typed_pitch.octave),
    )
    raw_duration = _text(_child(note, "duration"))
    model_duration = str(getattr(typed_note, "duration", None) or "")
    raw_track = _note_track_key(note)
    model_track = _note_track_key(note, typed_note)
    raw_is_rest = _child(note, "rest") is not None
    model_is_rest = bool(getattr(typed_note, "is_rest", False))
    if (
        raw_pitch != model_pitch
        or raw_duration != model_duration
        or raw_track != model_track
        or raw_is_rest != model_is_rest
    ):
        raise ValueError(
            "Typed Music Model/XML note mismatch at "
            f"{part_id}/{measure_index}/{note_index}: "
            f"pitch={raw_pitch!r}/{model_pitch!r}, "
            f"duration={raw_duration!r}/{model_duration!r}, "
            f"track={raw_track!r}/{model_track!r}, "
            f"rest={raw_is_rest!r}/{model_is_rest!r}."
        )

def _note_track_key(
    note: etree._Element,
    typed_note: Any | None = None,
) -> tuple[str, str]:
    """Return the staff/voice lane, preferring typed Music Model note fields."""
    if typed_note is not None:
        return (
            str(getattr(typed_note, "staff", None) or "1"),
            str(getattr(typed_note, "voice", None) or "1"),
        )
    staff = _text(_child(note, "staff")) or "1"
    voice = _text(_child(note, "voice")) or "1"
    return staff, voice




def _build_typed_note_index(root: etree._Element) -> dict[tuple[str, int, int], Any]:
    """Index typed Music Model notes by part/measure/note order for OCR matching."""
    from scoreflow_music_model import parse_musicxml

    source = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
    score = parse_musicxml(source)
    index: dict[tuple[str, int, int], Any] = {}
    for part in score.parts:
        for measure_index, measure in enumerate(part.measures):
            note_index = 0
            for event in measure.events:
                if event.kind != "note":
                    continue
                note_index += 1
                if event.note is None:
                    raise ValueError(
                        f"Typed Music Model note missing at {part.part_id}/"
                        f"{measure.number}/{note_index}."
                    )
                key = (part.part_id, measure_index, note_index)
                if key in index:
                    raise ValueError(f"Duplicate typed Music Model note address: {key}")
                index[key] = event.note
    return index


def _ensure_lyric_anchor_address(
    anchor: dict[str, Any],
    *,
    part: etree._Element | None,
    eligible_part_index: int | None,
) -> dict[str, Any]:
    """Complete a note anchor with the stable MusicXML note address."""
    note = anchor.get("note")
    if note is None:
        raise ValueError("A lyric anchor is missing its MusicXML note element.")
    measure_node = note.getparent()
    if measure_node is None or _local(measure_node) != "measure":
        raise ValueError("A lyric anchor note is not a direct child of a measure.")

    measure_number = str(measure_node.get("number", anchor.get("measure", "")))
    measure_index = anchor.get("measure_index")
    if measure_index is None and part is not None:
        measure_index = next(
            (
                index for index, candidate in enumerate(
                    node for node in part if _local(node) == "measure"
                )
                if candidate is measure_node
            ),
            None,
        )
    note_index = anchor.get("note_index")
    if note_index is None:
        note_index = next(
            (
                index for index, node in enumerate(
                    (child for child in measure_node if _local(child) == "note"), 1
                )
                if node is note
            ),
            None,
        )
    staff, voice = _note_track_key(note)
    pitch_node = _child(note, "pitch")
    pitch = None if pitch_node is None else {
        "step": _text(_child(pitch_node, "step")),
        "alter": _text(_child(pitch_node, "alter")) or "0",
        "octave": _text(_child(pitch_node, "octave")),
    }
    anchor.setdefault("part_id", part.get("id") if part is not None else None)
    anchor.setdefault("eligible_part_index", eligible_part_index)
    anchor.setdefault("measure_index", measure_index)
    anchor.setdefault("measure_number", measure_number)
    anchor.setdefault("note_index", note_index)
    anchor.setdefault("voice", voice)
    anchor.setdefault("staff", staff)
    anchor.setdefault("pitch", pitch)
    anchor.setdefault("duration", _text(_child(note, "duration")))
    return anchor


def _match_notes(
    score: dict[str, Any],
    offset: int,
    measures: list[etree._Element],
    *,
    track_key: tuple[str, str] | None = None,
    staff_index: int | None = None,
    part_id: str | None = None,
    typed_note_index: dict[tuple[str, int, int], Any] | None = None,
) -> tuple[dict[int, list[dict[str, Any]]], list[dict[str, Any]]]:
    """Match one MusicXML staff/voice lane to the OMR note sequence.

    MusicXML voices are serialized in document order, not necessarily in
    sounding-time order: backup/forward can interleave voices. Filter to one
    staff/voice before sequence matching, and allow a sparse track to match a
    subset of OMR notes instead of rejecting every measure with a count delta.
    """
    by_measure: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for item in score.get("notes", []):
        try:
            item_staff = int(item.get("staffIndex", 0))
            if staff_index is not None and item_staff != staff_index:
                continue
            by_measure[int(item["measureIndex"])].append(item)
        except (KeyError, TypeError, ValueError):
            continue

    anchors: dict[int, list[dict[str, Any]]] = {}
    issues: list[dict[str, Any]] = []
    for local_index, region in enumerate(score.get("measures", [])):
        global_index = offset + local_index
        if global_index >= len(measures):
            continue
        all_measure_notes = [
            node for node in measures[global_index] if _local(node) == "note"
        ]
        note_indices = {node: index for index, node in enumerate(all_measure_notes, 1)}
        typed_by_note: dict[etree._Element, Any] = {}
        xml_notes = []
        for node in all_measure_notes:
            if _child(node, "pitch") is None:
                continue
            typed_note = None
            if typed_note_index is not None:
                if not part_id:
                    raise ValueError("A part ID is required when typed note indexing is enabled.")
                typed_note = typed_note_index.get((part_id, global_index, note_indices[node]))
                if typed_note is None:
                    raise ValueError(
                        "Typed Music Model note missing during OMR alignment: "
                        f"{part_id}/{global_index}/{note_indices[node]}."
                    )
                typed_by_note[node] = typed_note
            note_track = _note_track_key(node, typed_note)
            if track_key is None or note_track == track_key:
                xml_notes.append(node)
        omr_notes = sorted(
            by_measure.get(local_index, []),
            key=lambda item: float(item.get("positionInMeasure", 0)),
        )
        if not xml_notes or not omr_notes:
            anchors[global_index] = []
            continue

        n, m = len(omr_notes), len(xml_notes)

        def pitch_delta(omr_note: dict[str, Any], xml_note: etree._Element) -> int | None:
            expected = int(omr_note.get("clefBottomDiatonic", 0)) + int(omr_note.get("staffStep", 0))
            actual = _pitch_index(xml_note, typed_by_note.get(xml_note))
            return abs(expected - actual) if actual is not None else None

        # Preserve the OMR's source order when every paired pitch agrees.
        direct_pairs = [(index, index) for index in range(min(n, m))]
        if n == m and all(pitch_delta(omr_notes[i], xml_notes[j]) is not None and pitch_delta(omr_notes[i], xml_notes[j]) <= 1 for i, j in direct_pairs):
            pairs = direct_pairs
        else:
            # Monotonic subsequence matching supports extra OMR events, extra
            # MusicXML events, and voice-specific note streams. A pitch match
            # is permitted only within one diatonic staff step; larger
            # disagreements are skipped rather than coerced into false anchors.
            infinity = float("inf")
            dp = [[infinity] * (m + 1) for _ in range(n + 1)]
            back: list[list[tuple[int, int, str] | None]] = [
                [None] * (m + 1) for _ in range(n + 1)
            ]
            dp[0][0] = 0.0
            skip_cost = 1.0
            for i in range(n + 1):
                for j in range(m + 1):
                    base = dp[i][j]
                    if base == infinity:
                        continue
                    if i < n and base + skip_cost < dp[i + 1][j]:
                        dp[i + 1][j], back[i + 1][j] = base + skip_cost, (i, j, "skip_omr")
                    if j < m and base + skip_cost < dp[i][j + 1]:
                        dp[i][j + 1], back[i][j + 1] = base + skip_cost, (i, j, "skip_xml")
                    if i < n and j < m:
                        delta = pitch_delta(omr_notes[i], xml_notes[j])
                        if delta is not None and delta <= 1:
                            candidate = base + 0.10 * delta
                            if candidate < dp[i + 1][j + 1]:
                                dp[i + 1][j + 1], back[i + 1][j + 1] = candidate, (i, j, "match")
            pairs = []
            i, j = n, m
            while i or j:
                step = back[i][j]
                if step is None:
                    break
                pi, pj, operation = step
                if operation == "match":
                    pairs.append((pi, pj))
                i, j = pi, pj
            pairs.reverse()

        region_left = float(region.get("left", 0))
        region_width = float(region.get("right", 1)) - region_left
        mapped = []
        for oi, xi in pairs:
            omr_note, xml_note = omr_notes[oi], xml_notes[xi]
            delta = pitch_delta(omr_note, xml_note)
            if delta is None or delta > 1:
                continue
            x = region_left + max(0.0, min(1.0, float(omr_note.get("positionInMeasure", 0)))) * region_width
            tie = any(
                _local(child) == "tie" and child.get("type") == "stop"
                for child in xml_note
            )
            pitch_node = _child(xml_note, "pitch")
            pitch_address = {
                "step": _text(_child(pitch_node, "step")),
                "alter": _text(_child(pitch_node, "alter")) or "0",
                "octave": _text(_child(pitch_node, "octave")),
            } if pitch_node is not None else None
            mapped.append({
                "x": x,
                "note": xml_note,
                "measure": global_index + 1,
                "note_index": note_indices.get(xml_note),
                "voice": _text(_child(xml_note, "voice")) or "1",
                "staff": _text(_child(xml_note, "staff")) or "1",
                "pitch": pitch_address,
                "duration": _text(_child(xml_note, "duration")),
                "tie_continuation": tie,
                "pitch_error_steps": delta,
            })
        anchors[global_index] = sorted(mapped, key=lambda item: item["x"])
        if not mapped:
            issues.append({
                "code": "no_pitch_consistent_anchors",
                "measure": global_index + 1,
                "omr_notes": n,
                "musicxml_track_notes": m,
                "track": list(track_key) if track_key else None,
            })
    return anchors, issues


def _resolve_lyric_track_for_system(
    parts: list[etree._Element],
    score: dict[str, Any],
    offset: int,
    total_measure_count: int,
    system: dict[str, Any],
    *,
    typed_note_index: dict[tuple[str, int, int], Any] | None = None,
) -> dict[str, Any]:
    """Select the source melody lane using OMR pitch sequence evidence.

    Candidate lanes are (part, staff, voice). Each candidate is aligned
    independently to the OMR notes on the corresponding staff. Selection is
    automatic only when one candidate has strong coverage and a clear margin;
    ambiguous polyphony remains REVIEW rather than receiving guessed lyrics.
    """
    system_measure_indices = set(int(value) for value in system.get("measure_indices", []))
    page_measure_indices = set(range(len(score.get("measures", []))))
    omr_notes = score.get("notes", [])

    candidate_tracks: list[tuple[int, etree._Element, list[etree._Element], tuple[str, str]]] = []
    for part_index, candidate_part in enumerate(parts):
        candidate_measures = [
            node for node in candidate_part if _local(node) == "measure"
        ]
        if len(candidate_measures) != total_measure_count:
            continue
        tracks = set()
        for measure_index, candidate_measure in enumerate(candidate_measures):
            note_index = 0
            for note in candidate_measure:
                if _local(note) != "note":
                    continue
                note_index += 1
                if _child(note, "pitch") is None:
                    continue
                typed_note = (
                    typed_note_index.get((candidate_part.get("id"), measure_index, note_index))
                    if typed_note_index is not None else None
                )
                if typed_note_index is not None and typed_note is None:
                    raise ValueError(
                        "Typed Music Model note missing while selecting melody track: "
                        f"{candidate_part.get('id')}/{measure_index}/{note_index}."
                    )
                if typed_note is not None:
                    _validate_typed_note_matches_xml(
                        note, typed_note,
                        part_id=str(candidate_part.get("id")),
                        measure_index=measure_index,
                        note_index=note_index,
                    )
                tracks.add(_note_track_key(note, typed_note))
        for track_key in sorted(tracks):
            candidate_tracks.append((part_index, candidate_part, candidate_measures, track_key))

    if not candidate_tracks:
        return {
            "status": "REVIEW",
            "error": "no_part_with_matching_measure_count",
            "anchors_by_measure": {},
            "candidate_scores": [],
        }

    # Prefer system-local evidence. Very short systems fall back to all notes
    # on the page so a single isolated note cannot decide between two voices.
    system_omr_count = sum(
        1 for item in omr_notes
        if int(item.get("measureIndex", -1)) in system_measure_indices
    )
    scope = system_measure_indices if system_omr_count >= 3 else page_measure_indices

    ranked: list[dict[str, Any]] = []
    for part_index, candidate_part, candidate_measures, track_key in candidate_tracks:
        staff_number = int(track_key[0]) if str(track_key[0]).isdigit() else 1
        target_staff_index = max(0, staff_number - 1)
        expected_by_measure: dict[int, int] = defaultdict(int)
        for item in omr_notes:
            try:
                if int(item.get("staffIndex", 0)) == target_staff_index and int(item.get("measureIndex", -1)) in scope:
                    expected_by_measure[int(item["measureIndex"])] += 1
            except (TypeError, ValueError):
                continue
        expected_count = sum(expected_by_measure.values())
        if expected_count == 0:
            continue

        candidate_anchors, candidate_issues = _match_notes(
            score,
            offset,
            candidate_measures,
            track_key=track_key,
            staff_index=target_staff_index,
            part_id=candidate_part.get("id"),
            typed_note_index=typed_note_index,
        )
        scoped_measures = {
            offset + local_index for local_index in scope
            if offset + local_index < total_measure_count
        }
        matched_by_measure = {
            measure_index: len(candidate_anchors.get(measure_index, []))
            for measure_index in scoped_measures
        }
        matched_count = sum(matched_by_measure.values())
        measures_with_notes = sum(1 for count in expected_by_measure.values() if count > 0)
        measures_covered = sum(
            1 for local_index, expected in expected_by_measure.items()
            if expected > 0 and matched_by_measure.get(offset + local_index, 0) > 0
        )
        match_ratio = matched_count / max(1, expected_count)
        coverage_ratio = measures_covered / max(1, measures_with_notes)
        confidence_score = 0.85 * match_ratio + 0.15 * coverage_ratio
        ranked.append({
            "part_index": part_index,
            "part": candidate_part,
            "measures": candidate_measures,
            "track_key": track_key,
            "staff_index": target_staff_index,
            "expected_omr_notes": expected_count,
            "matched_notes": matched_count,
            "match_ratio": match_ratio,
            "measure_coverage": coverage_ratio,
            "confidence_score": confidence_score,
            "anchors_by_measure": candidate_anchors,
            "issues": candidate_issues,
        })

    ranked.sort(
        key=lambda item: (
            item["confidence_score"],
            item["matched_notes"],
            item["measure_coverage"],
        ),
        reverse=True,
    )
    if not ranked:
        return {
            "status": "REVIEW",
            "error": "no_omr_staff_track_candidate",
            "anchors_by_measure": {},
            "candidate_scores": [],
        }

    best = ranked[0]
    runner_up = ranked[1] if len(ranked) > 1 else None
    margin = (
        best["confidence_score"] - runner_up["confidence_score"]
        if runner_up else 1.0
    )
    enough_evidence = best["expected_omr_notes"] >= (3 if runner_up else 1)
    strong_match = best["match_ratio"] >= (0.68 if runner_up else 0.60)
    decisive = runner_up is None or margin >= 0.15
    selected = enough_evidence and strong_match and decisive

    candidate_scores = [
        {
            "part_index": item["part_index"],
            "part_id": item["part"].get("id"),
            "staff": item["track_key"][0],
            "voice": item["track_key"][1],
            "expected_omr_notes": item["expected_omr_notes"],
            "matched_notes": item["matched_notes"],
            "match_ratio": round(item["match_ratio"], 4),
            "measure_coverage": round(item["measure_coverage"], 4),
            "confidence_score": round(item["confidence_score"], 4),
        }
        for item in ranked[:8]
    ]
    if not selected:
        return {
            "status": "REVIEW",
            "error": "ambiguous_or_weak_lyric_track_match",
            "margin": round(margin, 4),
            "anchors_by_measure": {},
            "candidate_scores": candidate_scores,
            "scope": "system" if scope == system_measure_indices else "page_fallback",
        }

    selected_anchors: dict[int, list[dict[str, Any]]] = {}
    for local_index in system_measure_indices:
        global_index = offset + local_index
        anchors = best["anchors_by_measure"].get(global_index, [])
        for anchor in anchors:
            anchor["part"] = best["part"]
            anchor["part_id"] = best["part"].get("id")
            anchor["eligible_part_index"] = best["part_index"]
            anchor["measure_index"] = global_index
            anchor["measure_number"] = str(
                best["measures"][global_index].get("number", global_index + 1)
            )
            anchor["track_key"] = list(best["track_key"])
        selected_anchors[global_index] = anchors

    return {
        "status": "PASS",
        "selected_part_index": best["part_index"],
        "selected_part_id": best["part"].get("id"),
        "selected_staff": best["track_key"][0],
        "selected_voice": best["track_key"][1],
        "match_ratio": round(best["match_ratio"], 4),
        "measure_coverage": round(best["measure_coverage"], 4),
        "margin": round(margin, 4),
        "anchors_by_measure": selected_anchors,
        "candidate_scores": candidate_scores,
        "issues": best["issues"],
        "scope": "system" if scope == system_measure_indices else "page_fallback",
    }

def _align_words_to_anchors(
    words: list[dict[str, Any]],
    anchors: list[dict[str, Any]],
    max_distance: float,
) -> tuple[list[tuple[int, int]], list[int]]:
    """Monotonic sequence alignment using both reading order and x-position.

    Each OCR word and each note anchor can be skipped. A match is allowed only
    inside the spatial gate. This avoids greedy nearest-note jumps and keeps
    syllables in the same left-to-right order as the noteheads.
    """
    n, m = len(words), len(anchors)
    if not n or not m:
        return [], list(range(n))

    infinity = float("inf")
    cost = [[infinity] * (m + 1) for _ in range(n + 1)]
    back: list[list[tuple[int, int, str] | None]] = [
        [None] * (m + 1) for _ in range(n + 1)
    ]
    cost[0][0] = 0.0

    def update(ni: int, nj: int, value: float, previous: tuple[int, int, str]) -> None:
        if value < cost[ni][nj]:
            cost[ni][nj] = value
            back[ni][nj] = previous

    for i in range(n + 1):
        for j in range(m + 1):
            base = cost[i][j]
            if base == infinity:
                continue
            if i < n:
                confidence = float(words[i].get("confidence", 50.0))
                skip_word = 0.38 + 0.002 * max(0.0, confidence - 50.0)
                update(i + 1, j, base + skip_word, (i, j, "skip_word"))
            if j < m:
                update(i, j + 1, base + 0.20, (i, j, "skip_anchor"))
            if i < n and j < m:
                distance = abs(float(words[i]["x"]) - float(anchors[j]["x"]))
                if distance <= max_distance:
                    confidence = max(0.0, min(100.0, float(words[i].get("confidence", 50.0))))
                    match_cost = (
                        0.55 * distance / max(max_distance, 1e-6)
                        + 0.20 * (100.0 - confidence) / 100.0
                    )
                    update(i + 1, j + 1, base + match_cost, (i, j, "match"))

    pairs: list[tuple[int, int]] = []
    i, j = n, m
    while i or j:
        previous = back[i][j]
        if previous is None:
            break
        pi, pj, operation = previous
        if operation == "match":
            pairs.append((pi, pj))
        i, j = pi, pj
    pairs.reverse()
    matched_words = {word_index for word_index, _ in pairs}
    skipped_words = [index for index in range(n) if index not in matched_words]
    return pairs, skipped_words




def _advance_chorus_state_before_row(
    row_y: float,
    section_marker_ys: list[float],
    marker_index: int,
    chorus_active: bool,
) -> tuple[int, bool]:
    """Apply standalone section markers in vertical reading order."""
    while marker_index < len(section_marker_ys) and section_marker_ys[marker_index] <= row_y:
        chorus_active = True
        marker_index += 1
    return marker_index, chorus_active

def _resolve_lyric_verse(
    raw: str,
    row_offset: float,
    verse_row_offsets: dict[int, float],
    chorus_active: bool,
    line_index: int,
    lyric_line_count: int,
) -> tuple[int, bool]:
    """Resolve the verse for one lyric row and update section state.

    A numbered verse marker explicitly leaves chorus mode. Unmarked rows
    after that marker are assigned by their staff-relative row geometry.
    """
    if _SECTION_MARKER.match(raw):
        chorus_active = True
    verse_match = _VERSE_MARKER.match(raw)
    if verse_match:
        verse = int(verse_match.group(1))
        if verse <= 3:
            chorus_active = False
            verse_row_offsets[verse] = row_offset
    elif chorus_active:
        verse = 4
    elif verse_row_offsets:
        nearest_verse, nearest_distance = min(
            (
                (candidate, abs(row_offset - expected_offset))
                for candidate, expected_offset in verse_row_offsets.items()
            ),
            key=lambda value: value[1],
        )
        if nearest_distance <= 1.75:
            verse = nearest_verse
        else:
            verse = min(3, line_index + 1)
            verse_row_offsets.setdefault(verse, row_offset)
    elif lyric_line_count >= 2:
        verse = min(3, line_index + 1)
        verse_row_offsets[verse] = row_offset
    else:
        verse = 1
        verse_row_offsets.setdefault(verse, row_offset)
    return verse, chorus_active

def _source_metadata(source_paths: list[Path]) -> tuple[str | None, str | None]:
    """Read title/composer only from embedded PDF metadata; do not infer from OCR."""
    for source in source_paths:
        if source.suffix.lower() != ".pdf":
            continue
        try:
            with fitz.open(source) as document:
                metadata = document.metadata or {}
            raw_title = (metadata.get("title") or "").strip()
            raw_composer = (metadata.get("author") or "").strip()
            title = re.split(r"\s+-\s+", raw_title, maxsplit=1)[0].strip(" .-") if raw_title else None
            if title and title.lower().endswith(".pdf"):
                title = title[:-4].strip(" .-")
            composer = raw_composer or None
            return title or None, composer
        except Exception:
            return None, None
    return None, None


def _add_identification(root: etree._Element, title: str | None, composer: str | None) -> None:
    """Populate MusicXML title/composer from trusted embedded PDF metadata."""
    namespace = etree.QName(root).namespace
    tag = lambda name: f"{{{namespace}}}{name}" if namespace else name
    if title:
        work = next((node for node in root if _local(node) == "work"), None)
        if work is None:
            work = etree.Element(tag("work"))
            insert_at = next(
                (
                    index for index, node in enumerate(root)
                    if _local(node) in {
                        "movement-number", "movement-title", "identification",
                        "defaults", "credit", "part-list", "part",
                    }
                ),
                len(root),
            )
            root.insert(insert_at, work)
        if _child(work, "work-title") is None:
            etree.SubElement(work, tag("work-title")).text = title

    if composer:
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
        if not any(
            _local(node) == "creator" and node.get("type") == "composer"
            for node in identification
        ):
            etree.SubElement(
                identification,
                tag("creator"),
                type="composer",
            ).text = composer


def _append_lyric(note: etree._Element, text: str, number: int) -> bool:
    if any(_local(node) == "lyric" and (node.get("number") or "1") == str(number) for node in note):
        return False
    namespace = etree.QName(note).namespace
    tag = lambda name: f"{{{namespace}}}{name}" if namespace else name
    lyric = etree.Element(tag("lyric"), number=str(number), placement="below")
    etree.SubElement(lyric, tag("syllabic")).text = "single"
    etree.SubElement(lyric, tag("text")).text = unicodedata.normalize("NFC", text)
    insert = next((i for i, child in enumerate(note) if _local(child) in {"play", "listen"}), len(note))
    note.insert(insert, lyric)
    return True


def _has_rest_between(
    part: etree._Element,
    start_note: etree._Element,
    end_note: etree._Element,
) -> bool:
    """Return True when a rest in the same voice lies between two note events."""
    sequence = [node for node in part.iter() if _local(node) == "note"]
    try:
        start_index = next(i for i, node in enumerate(sequence) if node is start_note)
        end_index = next(i for i, node in enumerate(sequence) if node is end_note)
    except StopIteration:
        return True
    if end_index <= start_index:
        return True
    track_key = _note_track_key(start_note)
    for node in sequence[start_index + 1:end_index]:
        # Other voices may be serialized between two events of the selected
        # melody lane. They do not interrupt a melisma on this lane.
        if _note_track_key(node) != track_key:
            continue
        if _child(node, "rest") is not None:
            return True
    return False


def _add_spatial_lyric_extenders(
    start_note: etree._Element,
    continuation_notes: list[etree._Element],
    number: int,
) -> int:
    """Extend one OCR syllable over intervening pitched notes in the same system."""
    if not continuation_notes:
        return 0
    lyrics = [
        node for node in start_note
        if _local(node) == "lyric"
        and (node.get("number") or "1") == str(number)
        and _text(_child(node, "text"))
    ]
    if not lyrics:
        return 0
    start_lyric = lyrics[-1]

    eligible = []
    for note in continuation_notes:
        if _child(note, "rest") is not None:
            break
        if any(
            _local(node) == "lyric" and (node.get("number") or "1") == str(number)
            for node in note
        ):
            # A different lyric already occupies this note; do not extend
            # through it, as that would overlap two syllables.
            break
        eligible.append(note)
    if not eligible:
        return 0
    if not any(_local(child) == "extend" for child in start_lyric):
        namespace = etree.QName(start_lyric).namespace
        tag = f"{{{namespace}}}extend" if namespace else "extend"
        start_lyric.append(etree.Element(tag, type="start"))
    added = 0
    for index, note in enumerate(eligible):
        namespace = etree.QName(note).namespace
        tag = lambda name: f"{{{namespace}}}{name}" if namespace else name
        lyric = etree.Element(tag("lyric"), number=str(number), placement="below")
        etree.SubElement(lyric, tag("extend"), type="stop" if index == len(eligible) - 1 else "continue")
        note.insert(len(note), lyric)
        added += 1
    return added


def _tie_types(note: etree._Element) -> set[str]:
    result = {child.get("type", "") for child in note if _local(child) == "tie"}
    for item in [child for child in note if _local(child) == "notations"]:
        result.update(child.get("type", "") for child in item if _local(child) == "tied")
    return result


def _tie_pitch_key(note: etree._Element) -> tuple[str, Decimal, str] | None:
    """Return exact written MusicXML pitch, including chromatic alteration."""
    pitch = _child(note, "pitch")
    if pitch is None:
        return None
    step = _text(_child(pitch, "step")).upper()
    octave = _text(_child(pitch, "octave"))
    if step not in _STEP or not octave:
        return None
    try:
        alter = Decimal(_text(_child(pitch, "alter")) or "0")
    except InvalidOperation:
        return None
    if not alter.is_finite():
        return None
    return step, alter.normalize(), octave


def _add_tie_extenders(part: etree._Element, note: etree._Element, number: int) -> int:
    """Extend a lyric only across the same staff/voice and exact-pitch tie chain.

    A continuation note carrying a new lyric in this verse terminates the
    extender. Empty continuation lyric elements are reused, so a chained tie
    does not receive a second start marker.
    """
    if "start" not in _tie_types(note):
        return 0
    track_key = _note_track_key(note)
    pitch_key = _tie_pitch_key(note)
    if pitch_key is None:
        return 0

    start_lyrics = [
        node for node in note
        if _local(node) == "lyric"
        and (node.get("number") or "1") == str(number)
        and _text(_child(node, "text"))
    ]
    if not start_lyrics:
        # Extender-only continuation notes must not become new lyric sources.
        return 0

    notes = [node for node in part.iter() if _local(node) == "note"]
    try:
        start = next(i for i, item in enumerate(notes) if item is note)
    except StopIteration:
        return 0

    chain: list[etree._Element] = []
    for candidate in notes[start + 1:]:
        # Ignore serialized events from another staff/voice in this part.
        if _note_track_key(candidate) != track_key:
            continue
        candidate_ties = _tie_types(candidate)
        if (
            _child(candidate, "rest") is not None
            or _tie_pitch_key(candidate) != pitch_key
            or "stop" not in candidate_ties
        ):
            break
        candidate_lyrics = [
            node for node in candidate
            if _local(node) == "lyric"
            and (node.get("number") or "1") == str(number)
        ]
        if any(_text(_child(lyric, "text")) for lyric in candidate_lyrics):
            # Never draw a melisma through a newly assigned syllable.
            break
        chain.append(candidate)
        if "start" not in candidate_ties:
            break

    if not chain:
        return 0

    namespace = etree.QName(note).namespace
    tag = lambda name: f"{{{namespace}}}{name}" if namespace else name
    start_lyric = start_lyrics[-1]
    start_extend = next(
        (child for child in start_lyric if _local(child) == "extend"),
        None,
    )
    if start_extend is None:
        etree.SubElement(start_lyric, tag("extend"), type="start")
    else:
        start_extend.set("type", "start")

    added = 0
    for index, continuation in enumerate(chain):
        expected_type = "stop" if index == len(chain) - 1 else "continue"
        existing_lyrics = [
            node for node in continuation
            if _local(node) == "lyric"
            and (node.get("number") or "1") == str(number)
        ]
        if existing_lyrics:
            lyric = existing_lyrics[-1]
        else:
            lyric = etree.Element(tag("lyric"), number=str(number), placement="below")
            continuation.insert(len(continuation), lyric)
        extend = next(
            (child for child in lyric if _local(child) == "extend"),
            None,
        )
        if extend is None:
            etree.SubElement(lyric, tag("extend"), type=expected_type)
            added += 1
        else:
            extend.set("type", expected_type)
    return added



def _add_tie_extenders_for_selected_tracks(
    selected_tracks: Iterable[tuple[etree._Element, tuple[str, str], set[int]]],
    verses: Iterable[int],
) -> int:
    """Add tie extenders only to selected part/staff/voice/measure lanes.

    A tie that starts in a selected measure may continue into the following
    measure (including across a system break), but unrelated tie starts in
    unselected measures are not processed.
    """
    added = 0
    tracks = list(selected_tracks)
    for verse in sorted({int(value) for value in verses}):
        for part, track_key, selected_measure_indices in tracks:
            measures = [node for node in part if _local(node) == "measure"]
            for measure_index in sorted(selected_measure_indices):
                if measure_index < 0 or measure_index >= len(measures):
                    continue
                for note in measures[measure_index].iter():
                    if _local(note) != "note" or _note_track_key(note) != track_key:
                        continue
                    if any(
                        _local(child) == "lyric"
                        and (child.get("number") or "1") == str(verse)
                        for child in note
                    ):
                        added += _add_tie_extenders(part, note, verse)
    return added


def recover_lyrics_from_source(
    source_paths: Iterable[str | Path],
    omr_json_path: str | Path,
    musicxml_path: str | Path,
    output_path: str | Path,
    *,
    selected_pdf_pages: list[int] | None = None,
    language: str = "vie",
    dpi: int = 300,
    min_confidence: float = 42.0,
    max_alignment_distance: float = 0.040,
) -> dict[str, Any]:
    sources = [Path(value) for value in source_paths]
    omr = json.loads(Path(omr_json_path).read_text(encoding="utf-8"))
    images = _render_pages(sources, selected_pdf_pages, dpi)
    pages = omr.get("pages", [])
    if len(images) != len(pages):
        return {"engine": "ScoreFlow Lyrics OCR", "status": "REVIEW", "error": "source_omr_page_count_mismatch", "lyrics_inserted": 0}
    tree = etree.parse(str(musicxml_path), etree.XMLParser(resolve_entities=False, no_network=True))
    root = tree.getroot()
    try:
        typed_note_index = _build_typed_note_index(root)
    except Exception as exc:
        return {
            "engine": "ScoreFlow Vietnamese Lyrics OCR",
            "status": "REVIEW",
            "error": "typed_music_model_index_unavailable",
            "detail": f"{type(exc).__name__}: {exc}",
            "lyrics_inserted": 0,
        }
    title, composer = _source_metadata(sources)
    _add_identification(root, title, composer)
    parts = [node for node in root if _local(node) == "part"]
    if not parts:
        return {"engine": "ScoreFlow Lyrics OCR", "status": "REVIEW", "error": "musicxml_has_no_parts", "lyrics_inserted": 0}
    total_regions = sum(len(page.get("score", {}).get("measures", [])) for page in pages)
    eligible_parts = [
        part for part in parts
        if sum(1 for node in part if _local(node) == "measure") == total_regions
    ]
    if not eligible_parts:
        return {
            "engine": "ScoreFlow Lyrics OCR",
            "status": "REVIEW",
            "error": "omr_musicxml_measure_count_mismatch",
            "omr_regions": total_regions,
            "musicxml_part_measure_counts": [
                {"part_id": part.get("id"), "measures": sum(1 for node in part if _local(node) == "measure")}
                for part in parts
            ],
            "lyrics_inserted": 0,
        }

    selected_tracks: list[tuple[etree._Element, tuple[str, str], set[int]]] = []
    insertions, unresolved, page_reports = [], [], []
    mapping_records: list[dict[str, Any]] = []
    section_measures: dict[int, set[int]] = defaultdict(set)
    extenders = 0
    offset = 0
    chorus_active = False
    # Keep the lyric row-to-verse geometry across page breaks for the same score.
    verse_row_offsets: dict[int, float] = {}
    total_detected = total_inserted = 0
    for page_number, (image, page) in enumerate(zip(images, pages), 1):
        width, height = int(page.get("width", 0)), int(page.get("height", 0))
        score = page.get("score", {})
        regions = score.get("measures", [])
        if not regions:
            page_reports.append({"page": page_number, "status": "SKIPPED", "reason": "no_measure_regions"})
            continue
        if not width or not height or abs(image.width / image.height - width / height) > 0.025:
            page_reports.append({"page": page_number, "status": "REVIEW", "reason": "source_omr_geometry_mismatch"})
            offset += len(regions)
            continue
        systems = _systems(regions)
        lyric_lanes = _lyric_lanes_for_systems(image, systems)
        # Run OCR once on the untouched full page; each system then filters
        # these page-coordinate boxes into its own lyric lane. Never OCR a
        # short crop that can cut Vietnamese accents or letter tops.
        page_ocr_lines = _ocr_lines(image, language)
        page_systems = []
        page_unresolved = 0
        page_alignment_issues: list[dict[str, Any]] = []
        for system_index, system in enumerate(systems):
            track_resolution = _resolve_lyric_track_for_system(
                eligible_parts,
                score,
                offset,
                total_regions,
                system,
                typed_note_index=typed_note_index,
            )
            page_alignment_issues.extend(track_resolution.get("issues", []))
            lane = lyric_lanes[system_index] if system_index < len(lyric_lanes) else {}
            if not lane or lane.get("bottom", 0) <= lane.get("top", 0) + 10:
                page_systems.append({
                    "system": system_index + 1,
                    "status": "REVIEW",
                    "reason": "lyric_lane_not_detected",
                    "measures": [offset + index + 1 for index in system["measure_indices"]],
                    "lines": [],
                })
                continue
            crop_top = int(lane["top"])
            crop_bottom = int(lane["bottom"])
            lines = [
                line for line in page_ocr_lines
                if crop_top <= float(line.get("y", 0.0)) * image.height <= crop_bottom
            ]
            # Keep standalone section markers in vertical reading order;
            # don't activate chorus mode for lyric rows printed above the marker.
            section_marker_ys = sorted(
                float(line.get("y", 0.0))
                for line in lines
                if _SECTION_MARKER.match(line["text"].strip())
            )
            section_marker_index = 0
            lyric_lines = sorted(
                (line for line in lines if _is_lyric_line(line)),
                key=lambda line: line.get("y", 0.0),
            )
            # Convert OCR y-centres to source-page coordinates. The y-offset
            # from the staff baseline lets the same lyric row keep its verse
            # number in later systems even when the printed 1./2./3. marker
            # appears only at the beginning of the stanza.
            for line in lyric_lines:
                line["y_page"] = float(line.get("y", 0.0))
                line["row_offset_spaces"] = (
                    line["y_page"] * image.height - lane["staff_bottom"]
                ) / max(1.0, lane["spacing"])
                # Word x/y coordinates are already normalized to the complete
                # source page by _ocr_lines().
            measure_numbers = [offset + index + 1 for index in system["measure_indices"]]
            if track_resolution.get("status") != "PASS":
                # Preserve section transitions even when this system's melody
                # track is ambiguous and its lyrics cannot be aligned.
                for source_line in sorted(lines, key=lambda item: item.get("y", 0.0)):
                    source_text = source_line["text"].strip()
                    if _SECTION_MARKER.match(source_text):
                        chorus_active = True
                    source_verse = _VERSE_MARKER.match(source_text)
                    if source_verse and int(source_verse.group(1)) <= 3:
                        chorus_active = False
                unresolved_line_count = sum(
                    max(1, len(line.get("words", []))) for line in lyric_lines
                )
                page_unresolved += unresolved_line_count
                page_systems.append({
                    "system": system_index + 1,
                    "status": "REVIEW",
                    "reason": track_resolution.get("error", "lyric_track_not_resolved"),
                    "measures": measure_numbers,
                    "voice_selection": {
                        key: value for key, value in track_resolution.items()
                        if key not in {"anchors_by_measure", "issues"}
                    },
                    "lines": [],
                })
                continue
            selected_part_index = track_resolution.get("selected_part_index")
            selected_part = (
                eligible_parts[selected_part_index]
                if isinstance(selected_part_index, int)
                and 0 <= selected_part_index < len(eligible_parts)
                else None
            )
            selected_track_key = (
                str(track_resolution.get("selected_staff", "1")),
                str(track_resolution.get("selected_voice", "1")),
            )
            if selected_part is not None:
                selected_measure_indices = {
                    offset + int(index) for index in system["measure_indices"]
                }
                selected_track = next(
                    (
                        item for item in selected_tracks
                        if item[0] is selected_part and item[1] == selected_track_key
                    ),
                    None,
                )
                if selected_track is None:
                    selected_tracks.append((
                        selected_part,
                        selected_track_key,
                        selected_measure_indices,
                    ))
                else:
                    selected_track[2].update(selected_measure_indices)
            anchors = []
            for local_index in system["measure_indices"]:
                anchors.extend(
                    item for item in track_resolution.get("anchors_by_measure", {}).get(offset + local_index, [])
                    if not item["tie_continuation"]
                )
            for anchor in anchors:
                _ensure_lyric_anchor_address(
                    anchor,
                    part=selected_part,
                    eligible_part_index=selected_part_index,
                )
            anchors.sort(key=lambda item: item["x"])
            system_result = {
                "system": system_index + 1,
                "measures": measure_numbers,
                "voice_selection": {
                    key: value for key, value in track_resolution.items()
                    if key not in {"anchors_by_measure", "issues"}
                },
                "lines": [],
            }
            for line_index, line in enumerate(lyric_lines):
                row_y = float(line.get("y", 0.0))
                section_marker_index, chorus_active = _advance_chorus_state_before_row(
                    row_y,
                    section_marker_ys,
                    section_marker_index,
                    chorus_active,
                )
                raw = line["text"].strip()
                chorus_marker = bool(_SECTION_MARKER.match(raw))
                row_offset = float(line.get("row_offset_spaces", 0.0))
                verse, chorus_active = _resolve_lyric_verse(
                    raw,
                    row_offset,
                    verse_row_offsets,
                    chorus_active,
                    line_index,
                    len(lyric_lines),
                )

                raw_words = list(line["words"])
                if raw_words and re.fullmatch(r"\d{1,2}[.)]?", raw_words[0]["text"]):
                    raw_words.pop(0)
                if chorus_marker and raw_words and re.match(r"^(?:ĐK|D\.?K\.?)", raw_words[0]["text"], re.I):
                    raw_words.pop(0)
                raw_words = sorted(raw_words, key=lambda item: item["x"])

                words: list[dict[str, Any]] = []
                invalid_words: list[dict[str, Any]] = []
                for raw_word in raw_words:
                    expanded = _expand_vietnamese_ocr_word(raw_word)
                    if expanded:
                        words.extend(expanded)
                    else:
                        invalid_words.append(raw_word)
                words.sort(key=lambda item: item["x"])
                alignable_words = [
                    word for word in words
                    if float(word.get("confidence", 0.0)) >= min_confidence
                    and _is_plausible_vietnamese_syllable(word["text"])
                ]
                low_confidence_words = [
                    word for word in words
                    if float(word.get("confidence", 0.0)) < min_confidence
                ]
                pairs, skipped_indices = _align_words_to_anchors(
                    alignable_words,
                    anchors,
                    max_alignment_distance,
                )
                unaligned_words = invalid_words + low_confidence_words + [
                    alignable_words[index] for index in skipped_indices
                ]
                unaligned = [word["text"] for word in unaligned_words]
                unmatched_word_positions = [float(word["x"]) for word in unaligned_words]
                matches = []
                matched_anchors = []
                for word_index, anchor_index in pairs:
                    word = alignable_words[word_index]
                    anchor = anchors[anchor_index]
                    distance = abs(float(anchor["x"]) - float(word["x"]))
                    existing_lyric = next(
                        (
                            node for node in anchor["note"]
                            if _local(node) == "lyric"
                            and (node.get("number") or "1") == str(verse)
                        ),
                        None,
                    )
                    inserted_lyric = False
                    if existing_lyric is not None:
                        existing_text = _text(_child(existing_lyric, "text"))
                        if unicodedata.normalize("NFC", existing_text) != unicodedata.normalize("NFC", word["text"]):
                            unaligned.append(word["text"])
                            unmatched_word_positions.append(float(word["x"]))
                            continue
                    else:
                        if not _append_lyric(anchor["note"], word["text"], verse):
                            unaligned.append(word["text"])
                            continue
                        total_inserted += 1
                        inserted_lyric = True
                        insertions.append({
                            "word": word["text"], "verse": verse,
                            "part_id": anchor.get("part_id"),
                            "eligible_part_index": anchor.get("eligible_part_index"),
                            "measure": anchor["measure"],
                            "measure_index": anchor.get("measure_index"),
                            "note_index": anchor.get("note_index"),
                            "voice": anchor.get("voice"),
                            "staff": anchor.get("staff"),
                            "pitch": anchor.get("pitch"),
                            "duration": anchor.get("duration"),
                            "distance": round(distance, 5),
                            "confidence": round(word["confidence"], 1),
                        })
                    matches.append(word["text"])
                    mapping_records.append({
                        "part_id": anchor.get("part_id"),
                        "eligible_part_index": anchor.get("eligible_part_index"),
                        "measure": anchor["measure"],
                        "measure_index": anchor.get("measure_index"),
                        "note_index": anchor.get("note_index"),
                        "voice": anchor.get("voice"),
                        "staff": anchor.get("staff"),
                        "pitch": anchor.get("pitch"),
                        "duration": anchor.get("duration"),
                        "lyric_number": verse,
                        "text": word["text"],
                        "_note": anchor["note"],
                        "inserted": inserted_lyric,
                        "distance": round(distance, 5),
                        "confidence": round(float(word.get("confidence", 0.0)), 1),
                        "page": page_number,
                        "system": system_index + 1,
                    })
                    matched_anchors.append({
                        "anchor_index": anchor_index,
                        "anchor": anchor,
                        "word": word["text"],
                        "word_x": float(word["x"]),
                    })
                    # Each verse row is aligned independently to the same
                    # ordered note anchors; this produces stacked MusicXML
                    # lyric numbers instead of interleaving lyric lines.
                    section_measures[verse].add(anchor["measure"])
                # If two recognized syllables are separated by one or more
                # unmatched noteheads in the same source system, treat those
                # intervening pitched notes as a melisma for the preceding
                # syllable. Rests are never crossed or fabricated.
                for left_match, right_match in zip(matched_anchors, matched_anchors[1:]):
                    left_index = left_match["anchor_index"]
                    right_index = right_match["anchor_index"]
                    # Never infer a melisma across an OCR word that was rejected
                    # or could not be aligned. A missed syllable is not a lyric
                    # extender; only an otherwise empty note gap is eligible.
                    if _has_unmatched_lyric_between(
                        left_match["word_x"], right_match["word_x"], unmatched_word_positions
                    ):
                        continue
                    if right_index > left_index + 1:
                        start_note = left_match["anchor"]["note"]
                        end_note = right_match["anchor"]["note"]
                        if _has_rest_between(left_match["anchor"]["part"], start_note, end_note):
                            continue
                        continuation_notes = [
                            item["note"]
                            for item in anchors[left_index + 1:right_index]
                        ]
                        extenders += _add_spatial_lyric_extenders(
                            start_note,
                            continuation_notes,
                            verse,
                        )
                page_unresolved += len(unaligned)
                # Count expanded syllables, not pre-split OCR tokens. A fused
                # token such as "Hồngân" represents two source syllables.
                detected_syllables = len(words) + len(invalid_words)
                total_detected += detected_syllables
                unresolved.extend({"page": page_number, "system": system_index + 1, "verse": verse, "word": value} for value in unaligned)
                system_result["lines"].append({
                    "verse": verse, "text": raw, "row_offset_staff_spaces": round(row_offset, 2),
                    "words_detected": detected_syllables, "words_aligned": len(matches), "words_unaligned": unaligned,
                    "confidence": round(line["confidence"], 1),
                })
            # A standalone marker below the final lyric row still governs
            # the next system, even when it was not accepted as a lyric line.
            if section_marker_index < len(section_marker_ys):
                chorus_active = True
            page_systems.append(system_result)
        page_reports.append({
            "page": page_number,
            "status": "PASS" if page_systems and page_unresolved == 0 else "REVIEW",
            "systems": page_systems,
            "note_alignment_issues": page_alignment_issues,
            "words_unaligned": page_unresolved,
        })
        offset += len(regions)

    extenders += _add_tie_extenders_for_selected_tracks(
        selected_tracks,
        section_measures.keys(),
    )
    mapping_validation_issues = []
    for mapping in mapping_records:
        note_node = mapping.pop("_note")
        lyric_node = next(
            (
                child for child in note_node if _local(child) == "lyric"
                and (child.get("number") or "1") == str(mapping["lyric_number"])
                and unicodedata.normalize("NFC", _text(_child(child, "text")))
                    == unicodedata.normalize("NFC", mapping["text"])
            ),
            None,
        )
        if lyric_node is None:
            mapping_validation_issues.append({
                "code": "LYRIC_MAPPING_TARGET_MISSING_AFTER_INSERTION",
                "part_id": mapping["part_id"],
                "measure_index": mapping["measure_index"],
                "note_index": mapping["note_index"],
                "lyric_number": mapping["lyric_number"],
                "text": mapping["text"],
            })
            mapping["syllabic"] = None
            mapping["extend_type"] = None
            continue
        mapping["syllabic"] = _text(_child(lyric_node, "syllabic")) or None
        extender_node = _child(lyric_node, "extend")
        mapping["extend_type"] = (
            extender_node.get("type") if extender_node is not None else None
        )
        mapping["extend_attributes"] = (
            {str(key): str(value) for key, value in extender_node.attrib.items()}
            if extender_node is not None else {}
        )
    sections = []
    allowed = set()
    for verse, numbers in sorted(section_measures.items()):
        if not numbers:
            continue
        start, end = min(numbers), max(numbers)
        sections.append({
            "section_id": "chorus" if verse == 4 else f"verse_{verse}",
            "label": "Điệp khúc" if verse == 4 else f"Phiên khúc {verse}",
            "lyric_number": verse,
            "start_measure": start,
            "end_measure": end,
            "boundary_measures_may_be_incomplete": [start, end] if start != end else [start],
        })
        allowed.update((start, end))
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(out), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    lyric_text_count = sum(1 for node in root.iter() if _local(node) == "text" and _text(node) and any(_local(parent) == "lyric" for parent in node.getparent().iterancestors()))
    alignment_ratio = total_inserted / max(1, total_detected)
    status = "PASS" if (
        total_inserted > 0
        and not unresolved
        and not mapping_validation_issues
        and page_reports
        and all(item.get("status") == "PASS" for item in page_reports if item.get("status") != "SKIPPED")
    ) else "REVIEW"
    return {
        "engine": "ScoreFlow Vietnamese Lyrics OCR",
        "version": "2.4.0",
        "status": status,
        "ocr_engine": "Tesseract",
        "ocr_language": language,
        "ocr_segmentation_passes": ["6", "11"],
        "source_pages": len(images),
        "omr_pages": len(pages),
        "title": title,
        "composer": composer,
        "lyric_words_detected": total_detected,
        "lyric_words_inserted": total_inserted,
        "lyric_text_count": lyric_text_count,
        "alignment_ratio": round(alignment_ratio, 4),
        "melisma_extenders_added": extenders,
        "unresolved_words": unresolved,
        "sections": sections,
        "allowed_incomplete_measures": sorted(allowed),
        "mapping_index": {
            "kind": "note_to_lyric",
            "address": "part_id/measure_index/note_index",
            "mapping_count": len(mapping_records),
            "mapping_validation_issues": mapping_validation_issues,
            "mappings": mapping_records,
        },
        "pages": page_reports,
        "review_required": status != "PASS",
        "alignment_method": "omr_pitch_validated_part_staff_voice_selection_then_monotonic_word_note_geometry",
        "lyric_lane_policy": "staff-relative lyric band; next-system chord lane excluded",
        "note": "Mỗi hệ nhạc chọn tuyến part/staff/voice bằng độ khớp chuỗi cao độ OMR; các hàng lời được căn độc lập lên cùng tuyến nốt melody. Track không đủ bằng chứng hoặc không có ưu thế rõ ràng sẽ REVIEW, không đoán bè.",
    }
