#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Conservative chord-symbol OCR and MusicXML harmony reconstruction.

Reads chord labels from the narrow area above each staff on the untouched
source page, maps them to OMR measure regions, and writes standard MusicXML
<harmony> elements. Unsupported/ambiguous symbols are reported, never guessed.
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


_CHORD_PATTERN = re.compile(
    r"^(?P<root>[A-G])(?P<alter>[#b♯♭]?)"
    r"(?P<quality>maj7|M7|Δ7|m7b5|ø7|dim7|dim|°|aug|sus2|sus4|"
    r"min7|m7|min|m|7|6|maj|M|\+)?"
    r"(?:/(?P<bass>[A-G])(?P<bass_alter>[#b♭♯]?))?$"
)
_QUALITY_MAP = {
    "": ("major", "major"),
    "maj": ("major", "major"),
    "M": ("major", "major"),
    "m": ("minor", "minor"),
    "min": ("minor", "minor"),
    "m7": ("minor-seventh", "minor seventh"),
    "min7": ("minor-seventh", "minor seventh"),
    "7": ("dominant", "dominant seventh"),
    "maj7": ("major-seventh", "major seventh"),
    "M7": ("major-seventh", "major seventh"),
    "Δ7": ("major-seventh", "major seventh"),
    "m7b5": ("half-diminished", "half-diminished seventh"),
    "ø7": ("half-diminished", "half-diminished seventh"),
    "dim": ("diminished", "diminished"),
    "°": ("diminished", "diminished"),
    "dim7": ("diminished-seventh", "diminished seventh"),
    "aug": ("augmented", "augmented"),
    "+": ("augmented", "augmented"),
    "sus2": ("suspended-second", "suspended second"),
    "sus4": ("suspended-fourth", "suspended fourth"),
    "6": ("major-sixth", "major sixth"),
}


def parse_chord_symbol(raw: str) -> dict[str, Any] | None:
    """Parse a common chord label without inferring missing quality/alterations."""
    value = (raw or "").strip()
    value = value.replace("♭", "b").replace("♯", "#").replace("−", "-")
    value = re.sub(r"^[\[\(\{]+|[\]\)\},;:]+$", "", value)
    if re.fullmatch(r"([A-Ga-g])\1", value):
        value = value[0].upper()
    elif value and value[0].lower() in "abcdefg":
        value = value[0].upper() + value[1:]
    match = _CHORD_PATTERN.fullmatch(value)
    if not match:
        return None

    groups = match.groupdict()
    quality = groups.get("quality") or ""
    if quality not in _QUALITY_MAP:
        return None
    kind, kind_text = _QUALITY_MAP[quality]

    def alteration(token: str | None) -> int:
        if token in {"b", "♭"}:
            return -1
        if token in {"#", "♯"}:
            return 1
        return 0

    result: dict[str, Any] = {
        "symbol": value,
        "root_step": groups["root"],
        "root_alter": alteration(groups.get("alter")),
        "kind": kind,
        "kind_text": kind_text,
    }
    if groups.get("bass"):
        result["bass_step"] = groups["bass"]
        result["bass_alter"] = alteration(groups.get("bass_alter"))
    return result


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _child(node: etree._Element, name: str) -> etree._Element | None:
    return next((item for item in node if _local(item) == name), None)


def _append_text(parent: etree._Element, name: str, text: str) -> etree._Element:
    namespace = etree.QName(parent).namespace
    tag = f"{{{namespace}}}{name}" if namespace else name
    child = etree.Element(tag)
    child.text = text
    parent.append(child)
    return child


def _visible_harmony_symbol(harmony: etree._Element) -> str | None:
    """Return an ASCII chord label from structured MusicXML harmony fields."""
    root = _child(harmony, "root")
    kind = _child(harmony, "kind")
    if root is None or kind is None:
        return None

    custom = (kind.get("text") or "").strip()
    if custom and parse_chord_symbol(custom):
        return parse_chord_symbol(custom)["symbol"]

    step = (_child(root, "root-step").text or "").strip() if _child(root, "root-step") is not None else ""
    if not step or step not in "ABCDEFG":
        return None
    alter_node = _child(root, "root-alter")
    try:
        alter = int(float(alter_node.text)) if alter_node is not None and alter_node.text else 0
    except (TypeError, ValueError):
        return None
    alteration = {-2: "bb", -1: "b", 0: "", 1: "#", 2: "##"}.get(alter)
    if alteration is None:
        return None

    kind_value = (kind.text or "").strip()
    suffixes = {
        "major": "",
        "minor": "m",
        "dominant": "7",
        "major-seventh": "maj7",
        "minor-seventh": "m7",
        "major-sixth": "6",
        "minor-sixth": "m6",
        "suspended-second": "sus2",
        "suspended-fourth": "sus4",
        "diminished": "dim",
        "diminished-seventh": "dim7",
        "half-diminished": "m7b5",
        "augmented": "aug",
    }
    suffix = suffixes.get(kind_value)
    if suffix is None:
        return None

    symbol = f"{step}{alteration}{suffix}"
    bass = _child(harmony, "bass")
    if bass is not None:
        bass_step = _child(bass, "bass-step")
        if bass_step is not None and bass_step.text:
            bass_alter_node = _child(bass, "bass-alter")
            try:
                bass_alter = int(float(bass_alter_node.text)) if bass_alter_node is not None and bass_alter_node.text else 0
            except (TypeError, ValueError):
                return None
            bass_accidental = {-2: "bb", -1: "b", 0: "", 1: "#", 2: "##"}.get(bass_alter)
            if bass_accidental is None:
                return None
            symbol += f"/{bass_step.text.strip()}{bass_accidental}"
    return symbol


def _add_visible_chord_direction(
    measure: etree._Element,
    symbol: str,
    *,
    staff: int = 1,
) -> bool:
    """Print the chord as Unicode-safe text while retaining semantic <harmony>."""
    if any(
        _local(node) == "direction"
        and any(
            _local(child) == "words" and (child.text or "").strip() == symbol
            for child in node.iter()
        )
        for node in measure
    ):
        return False

    namespace = etree.QName(measure).namespace
    tag = lambda name: f"{{{namespace}}}{name}" if namespace else name
    direction = etree.Element(tag("direction"), placement="above")
    direction_type = etree.SubElement(direction, tag("direction-type"))
    words = etree.SubElement(direction_type, tag("words"))
    words.set("font-family", "Noto Sans")
    words.set("font-size", "18")
    words.set("default-y", "60")
    words.set("font-weight", "bold")
    words.text = symbol
    etree.SubElement(direction, tag("staff")).text = str(staff)

    # MusicXML directions and harmony labels are both positioned before the
    # note stream. The text uses a normal Unicode font (ASCII b/# accidentals),
    # not a private-use SMuFL glyph that may render as an empty square.
    notes = [index for index, node in enumerate(measure) if _local(node) == "note"]
    insert_at = notes[0] if notes else len(measure)
    measure.insert(insert_at, direction)
    return True


def add_harmony_to_measure(
    measure: etree._Element,
    chord: dict[str, Any],
    *,
    staff: int = 1,
) -> bool:
    """Insert semantic harmony plus a Unicode-safe visible chord label."""
    if any(_local(node) == "harmony" for node in measure):
        return False

    namespace = etree.QName(measure).namespace
    tag = lambda name: f"{{{namespace}}}{name}" if namespace else name
    # MusicXML 3.1 harmony has no @staff attribute. Keep the semantic element
    # hidden in print; the visible chord text is a regular Unicode direction.
    harmony = etree.Element(tag("harmony"), placement="above", **{"print-object": "no"})

    root = etree.SubElement(harmony, tag("root"))
    _append_text(root, "root-step", chord["root_step"])
    if chord.get("root_alter"):
        _append_text(root, "root-alter", str(chord["root_alter"]))

    kind = etree.SubElement(harmony, tag("kind"))
    kind.text = chord["kind"]
    kind.set("text", chord["symbol"])

    if chord.get("bass_step"):
        bass = etree.SubElement(harmony, tag("bass"))
        _append_text(bass, "bass-step", chord["bass_step"])
        if chord.get("bass_alter"):
            _append_text(bass, "bass-alter", str(chord["bass_alter"]))

    _add_visible_chord_direction(measure, chord["symbol"], staff=staff)

    notes = [index for index, node in enumerate(measure) if _local(node) == "note"]
    insert_at = notes[0] if notes else len(measure)
    measure.insert(insert_at, harmony)
    return True




def _typed_harmony_index(
    root: etree._Element,
) -> dict[tuple[str, int, int], Any]:
    """Parse the current XML into Music Model and index semantic harmony events."""
    from scoreflow_music_model import parse_musicxml

    source = etree.tostring(root, encoding="UTF-8", xml_declaration=True)
    score = parse_musicxml(source)
    index: dict[tuple[str, int, int], Any] = {}
    for part in score.parts:
        for measure_index, measure in enumerate(part.measures):
            for event_index, event in enumerate(measure.events):
                if event.kind != "harmony":
                    continue
                if event.harmony is None:
                    raise ValueError(
                        "Typed Music Model harmony event has no HarmonyData at "
                        f"{part.part_id}/{measure_index}/{event_index}."
                    )
                key = (part.part_id, measure_index, event_index)
                if key in index:
                    raise ValueError(f"Duplicate typed harmony address: {key}")
                index[key] = event.harmony
    return index


def _validate_chord_mapping_index(
    root: etree._Element,
    mappings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate every OCR mapping against the final typed Music Model."""
    typed_harmonies = _typed_harmony_index(root)
    issues: list[dict[str, Any]] = []
    for mapping in mappings:
        key = (
            str(mapping.get("part_id") or ""),
            int(mapping["measure_index"]),
            int(mapping["event_index"]),
        )
        harmony = typed_harmonies.get(key)
        expected = {
            "root_step": str(mapping.get("root_step") or ""),
            "root_alter": (
                str(mapping["root_alter"])
                if mapping.get("root_alter") not in (None, 0, "0", "")
                else None
            ),
            "kind": str(mapping.get("quality") or ""),
            "bass_step": mapping.get("bass_step"),
            "bass_alter": (
                str(mapping["bass_alter"])
                if mapping.get("bass_alter") not in (None, 0, "0", "")
                else None
            ),
            "kind_text": str(mapping.get("symbol") or ""),
        }
        actual = None if harmony is None else {
            "root_step": harmony.root_step,
            "root_alter": harmony.root_alter,
            "kind": harmony.kind,
            "bass_step": harmony.bass_step,
            "bass_alter": harmony.bass_alter,
            "kind_text": harmony.kind_text,
        }
        if actual != expected:
            issues.append({
                "code": "CHORD_MAPPING_TYPED_HARMONY_MISMATCH",
                "part_id": key[0],
                "measure_index": key[1],
                "event_index": key[2],
                "expected": expected,
                "actual": actual,
            })
    return issues

def _chord_mapping_address(
    part: etree._Element,
    measure: etree._Element,
    harmony: etree._Element,
    measure_index: int,
    *,
    staff: int = 1,
) -> dict[str, Any]:
    """Return the stable Music Model address of an inserted measure-level harmony."""
    event_index = next(
        (index for index, event in enumerate(measure) if event is harmony),
        None,
    )
    if event_index is None:
        raise ValueError("Inserted harmony is not a direct child of the target measure.")
    return {
        "part_id": part.get("id"),
        "measure": str(measure.get("number", measure_index + 1)),
        "measure_index": measure_index,
        "event_index": event_index,
        "staff": staff,
        "address": f"{part.get('id')}:{measure_index}:{event_index}",
        "mapping_level": "measure",
    }




def normalize_musicxml_chord_display(
    input_musicxml: str | Path,
    output_musicxml: str | Path,
) -> dict[str, Any]:
    """Make uploaded MusicXML chord labels visible as Unicode-safe text.

    Semantic <harmony> is retained for editors/MIDI; its renderer output is
    suppressed to avoid duplicated root/quality text. A regular-text
    <direction><words> label is created once per harmony.
    """
    source = Path(input_musicxml)
    target = Path(output_musicxml)
    tree = etree.parse(
        str(source),
        etree.XMLParser(resolve_entities=False, no_network=True),
    )
    root = tree.getroot()
    before = sum(1 for node in root.iter() if _local(node) == "harmony")
    added = normalize_harmony_for_unicode_display(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    after = sum(1 for node in root.iter() if _local(node) == "harmony")
    return {
        "engine": "ScoreFlow Unicode Chord Display",
        "status": "PASS",
        "input_file": source.name,
        "output_file": target.name,
        "semantic_harmonies": before,
        "visible_text_labels_added": added,
        "semantic_harmonies_preserved": before == after,
        "display": "Noto Sans bold text using ASCII-safe chord symbols",
    }


def normalize_harmony_for_unicode_display(root: etree._Element) -> int:
    """Render every structured harmony through standard text, including OMR harmonies."""
    changed = 0
    for measure in (node for node in root.iter() if _local(node) == "measure"):
        for harmony in [node for node in measure if _local(node) == "harmony"]:
            symbol = _visible_harmony_symbol(harmony)
            if not symbol:
                continue
            harmony.set("print-object", "no")
            kind = _child(harmony, "kind")
            if kind is not None:
                # Keep the textual chord symbol on hidden semantic harmony so
                # the spacing optimizer measures the label, not an enum name.
                kind.set("text", symbol)
            if _add_visible_chord_direction(measure, symbol):
                changed += 1
    return changed


def _render_pages(
    source_paths: list[Path],
    selected_pdf_pages: list[int] | None,
    dpi: int,
) -> list[Image.Image]:
    pages: list[Image.Image] = []
    selected = set(selected_pdf_pages or [])
    for source in source_paths:
        if source.suffix.lower() == ".pdf":
            with fitz.open(source) as document:
                for page_number, page in enumerate(document, 1):
                    if selected and page_number not in selected:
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


def _chord_ocr_candidates(image: Image.Image, language: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run multiple Tesseract layouts and keep candidates from the chord row.

    PSM 6's lowest text line is the chord row. PSM 7/11 provide additional
    isolated-word candidates, but only tokens close to the staff are accepted.
    Results are merged later by MusicXML measure; disagreements are not guessed.
    """
    with tempfile.TemporaryDirectory(prefix="scoreflow_chord_ocr_") as td:
        path = Path(td) / "chord-band.png"
        image.convert("RGB").save(path, format="PNG")
        all_candidates: list[dict[str, Any]] = []
        unknown: list[dict[str, Any]] = []
        for psm in (6, 7, 11):
            proc = subprocess.run(
                ["tesseract", str(path), "stdout", "-l", language, "--psm", str(psm), "tsv"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
            )
            if proc.returncode:
                continue
            raw_lines = proc.stdout.splitlines()
            if not raw_lines:
                continue
            header = raw_lines[0].split("\t")
            pos = {name: index for index, name in enumerate(header)}
            required = {
                "level", "block_num", "par_num", "line_num",
                "left", "top", "width", "height", "conf", "text",
            }
            if not required.issubset(pos):
                continue
            line_groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
            for raw in raw_lines[1:]:
                cells = raw.split("\t")
                if len(cells) < len(header):
                    continue
                try:
                    if int(cells[pos["level"]]) != 5:
                        continue
                    text = cells[pos["text"]].strip()
                    confidence = float(cells[pos["conf"]])
                    left = int(cells[pos["left"]])
                    top = int(cells[pos["top"]])
                    width = int(cells[pos["width"]])
                    height = int(cells[pos["height"]])
                except (ValueError, IndexError):
                    continue
                if not text or confidence < 20 or width <= 0 or height <= 0:
                    continue
                key = tuple(cells[pos[name]] for name in ("block_num", "par_num", "line_num"))
                line_groups.setdefault(key, []).append(
                    {
                        "text": text,
                        "confidence": confidence,
                        "x": (left + width / 2) / max(1, image.width),
                        "y_center": (top + height / 2) / max(1, image.height),
                        "psm": psm,
                    }
                )

            if not line_groups:
                continue
            if psm == 6:
                # The chord row is the line nearest the staff (bottom of crop).
                chosen_lines = [
                    max(
                        line_groups.values(),
                        key=lambda words: sum(word["y_center"] for word in words) / len(words),
                    )
                ]
            else:
                # Sparse-text modes may find individual chord labels; reject
                # any words high in the crop where previous lyrics can appear.
                chosen_lines = [
                    words for words in line_groups.values()
                    if sum(word["y_center"] for word in words) / len(words) >= 0.45
                ]

            for words in chosen_lines:
                for word in words:
                    parsed = parse_chord_symbol(word["text"])
                    if parsed is not None:
                        all_candidates.append({**parsed, **word})
                    elif (
                        psm == 6
                        and re.match(r"^[A-Ga-g][A-Za-z0-9#b♭♯/+]{0,5}$", word["text"])
                        and len(word["text"]) > 1
                    ):
                        unknown.append(word)
    return all_candidates, unknown


def _systems(measures: list[dict[str, Any]], tolerance: float = 0.012) -> list[dict[str, Any]]:
    indexed = sorted(
        enumerate(measures),
        key=lambda item: (float(item[1].get("top", 0)), float(item[1].get("left", 0))),
    )
    groups: list[list[tuple[int, dict[str, Any]]]] = []
    for item in indexed:
        top = float(item[1].get("top", 0))
        average = (
            sum(float(entry[1].get("top", 0)) for entry in groups[-1]) / len(groups[-1])
            if groups else 0
        )
        if not groups or abs(top - average) > tolerance:
            groups.append([item])
        else:
            groups[-1].append(item)
    return [
        {
            "measure_indices": [index for index, _ in group],
            "top": min(float(measure.get("top", 0)) for _, measure in group),
            "bottom": max(float(measure.get("bottom", 1)) for _, measure in group),
            "left": min(float(measure.get("left", 0)) for _, measure in group),
            "right": max(float(measure.get("right", 1)) for _, measure in group),
        }
        for group in groups
    ]


def _measure_for_x(
    x: float,
    measure_indices: list[int],
    regions: list[dict[str, Any]],
    max_distance: float = 0.025,
) -> tuple[int | None, float]:
    choices = []
    for index in measure_indices:
        region = regions[index]
        left = float(region.get("left", 0))
        right = float(region.get("right", 1))
        if left <= x <= right:
            distance = 0.0
        else:
            distance = min(abs(x - left), abs(x - right))
        choices.append((distance, index))
    if not choices:
        return None, float("inf")
    distance, index = min(choices)
    if distance > max_distance:
        return None, distance
    return index, distance


def recover_chords_from_source(
    source_paths: Iterable[str | Path],
    omr_json_path: str | Path,
    musicxml_path: str | Path,
    output_path: str | Path,
    report_path: str | Path | None = None,
    *,
    selected_pdf_pages: list[int] | None = None,
    language: str = "vie+eng",
    dpi: int = 300,
    min_confidence: float = 45.0,
) -> dict[str, Any]:
    """OCR chord labels above each staff and attach them to OMR measure regions."""
    sources = [Path(value) for value in source_paths]
    omr = json.loads(Path(omr_json_path).read_text(encoding="utf-8"))
    pages = omr.get("pages", [])
    images = _render_pages(sources, selected_pdf_pages, dpi)
    base_report: dict[str, Any] = {
        "engine": "ScoreFlow Chord OCR",
        "version": "1.1.0",
        "status": "REVIEW",
        "source_pages": len(images),
        "omr_pages": len(pages),
        "chords_detected": 0,
        "chords_inserted": 0,
        "unresolved": [],
        "insertions": [],
        "pages": [],
        "note": "Only recognized chord symbols are inserted; no harmony is inferred from melody notes.",
    }
    if len(images) != len(pages):
        base_report["error"] = "source_omr_page_count_mismatch"
        return base_report

    total_measure_regions = sum(
        len(page.get("score", {}).get("measures", []))
        for page in pages
    )
    if total_measure_regions == 0:
        base_report["error"] = "no_omr_measure_regions"
        return base_report

    tree = etree.parse(
        str(musicxml_path),
        etree.XMLParser(resolve_entities=False, no_network=True),
    )
    root = tree.getroot()
    try:
        initial_typed_harmonies = _typed_harmony_index(root)
    except Exception as exc:
        base_report["error"] = "typed_music_model_unavailable"
        base_report["detail"] = f"{type(exc).__name__}: {exc}"
        return base_report
    parts = [node for node in root if _local(node) == "part"]
    if len(parts) != 1:
        base_report["error"] = "multi_part_chord_alignment_requires_review"
        return base_report
    part = parts[0]
    measures = [node for node in part if _local(node) == "measure"]
    if total_measure_regions != len(measures):
        base_report["error"] = "omr_musicxml_measure_count_mismatch"
        base_report["omr_regions"] = total_measure_regions
        base_report["musicxml_measures"] = len(measures)
        return base_report
    offset = 0
    mapping_records: list[dict[str, Any]] = []

    for page_number, (image, page) in enumerate(zip(images, pages), 1):
        width = int(page.get("width", 0))
        height = int(page.get("height", 0))
        regions = page.get("score", {}).get("measures", [])
        page_report: dict[str, Any] = {
            "page": page_number,
            "status": "REVIEW",
            "systems": [],
            "unresolved": [],
        }
        if (
            not regions
            or not width
            or not height
            or abs(image.width / image.height - width / height) > 0.025
        ):
            page_report["error"] = "source_omr_geometry_mismatch_or_no_regions"
            base_report["pages"].append(page_report)
            offset += len(regions)
            continue

        systems = _systems(regions)
        staff_bands = detect_staff_bands(image)
        if len(staff_bands) != len(systems):
            page_report["error"] = "source_staff_system_count_mismatch"
            page_report["source_staff_systems"] = len(staff_bands)
            page_report["omr_systems"] = len(systems)
            base_report["pages"].append(page_report)
            offset += len(regions)
            continue

        page_inserted = 0
        for system_index, (band, system) in enumerate(zip(staff_bands, systems), 1):
            # Chord labels live just above the top staff line. Keep the crop
            # narrow so title, previous-system lyrics and the next staff do
            # not enter this chord row.
            crop_top = max(0, int(band.top - 5.5 * band.spacing))
            crop_bottom = max(crop_top + 1, int(band.top - 0.35 * band.spacing))
            chord_crop = image.crop((0, crop_top, image.width, crop_bottom))
            boxes, unknown_boxes = _chord_ocr_candidates(chord_crop, language)
            system_result = {
                "system": system_index,
                "measures": [offset + index + 1 for index in system["measure_indices"]],
                "chords": [],
                "unresolved": [],
            }

            mapped_candidates: dict[int, list[dict[str, Any]]] = {}
            for box in boxes:
                if float(box.get("confidence", 0)) < min_confidence:
                    continue
                x = float(box["x"])
                local_measure, distance = _measure_for_x(
                    x, system["measure_indices"], regions
                )
                if local_measure is None:
                    continue
                mapped_candidates.setdefault(local_measure, []).append(
                    {**box, "measure_distance": distance}
                )

            # Record only unresolved chord-like tokens from the PSM 6 chord row.
            for box in unknown_boxes:
                if float(box.get("confidence", 0)) < min_confidence:
                    continue
                x = float(box["x"])
                local_measure, distance = _measure_for_x(
                    x, system["measure_indices"], regions
                )
                if local_measure is None:
                    continue
                recognized_nearby = any(
                    abs(float(candidate["x"]) - x) <= 0.025
                    for candidate in mapped_candidates.get(local_measure, [])
                )
                if recognized_nearby:
                    system_result.setdefault("ocr_alternates", []).append(
                        {
                            "text": box["text"],
                            "measure": str(offset + local_measure + 1),
                            "confidence": round(float(box["confidence"]), 1),
                            "reason": "alternate_ocr_mode_disagreed_with_recognized_chord",
                        }
                    )
                else:
                    system_result["unresolved"].append(
                        {
                            "text": box["text"],
                            "measure": str(offset + local_measure + 1),
                            "confidence": round(float(box["confidence"]), 1),
                            "reason": "chord_like_token_not_safely_parsed",
                        }
                    )

            for local_measure, candidates in mapped_candidates.items():
                grouped: dict[str, list[dict[str, Any]]] = {}
                for candidate in candidates:
                    grouped.setdefault(candidate["symbol"], []).append(candidate)
                if len(grouped) > 1:
                    system_result["unresolved"].append(
                        {
                            "measure": str(offset + local_measure + 1),
                            "reason": "ocr_modes_disagree",
                            "symbols": [
                                {
                                    "symbol": symbol,
                                    "confidence": round(max(float(item["confidence"]) for item in items), 1),
                                    "psm": sorted({item["psm"] for item in items}),
                                }
                                for symbol, items in grouped.items()
                            ],
                        }
                    )
                    continue
                symbol, same_symbol_candidates = next(iter(grouped.items()))
                best = max(same_symbol_candidates, key=lambda item: float(item["confidence"]))
                chord = parse_chord_symbol(symbol)
                global_measure = offset + local_measure
                if chord is None or global_measure >= len(measures):
                    system_result["unresolved"].append(
                        {"text": symbol, "reason": "invalid_chord_or_measure_index"}
                    )
                    continue
                measure = measures[global_measure]
                existing = any(
                    key[0] == str(part.get("id"))
                    and key[1] == global_measure
                    for key in initial_typed_harmonies
                ) or any(_local(node) == "harmony" for node in measure)
                if existing:
                    system_result["unresolved"].append(
                        {
                            "text": symbol,
                            "measure": str(measure.get("number", global_measure + 1)),
                            "reason": "existing_harmony_not_overwritten",
                        }
                    )
                    continue
                if add_harmony_to_measure(measure, chord, staff=1):
                    page_inserted += 1
                    harmony_node = next(
                        node for node in measure if _local(node) == "harmony"
                    )
                    address = _chord_mapping_address(
                        part, measure, harmony_node, global_measure, staff=1
                    )
                    mapping_record = {
                        **address,
                        "symbol": symbol,
                        "root_step": chord["root_step"],
                        "root_alter": chord.get("root_alter", 0),
                        "quality": chord["kind"],
                        "bass_step": chord.get("bass_step"),
                        "bass_alter": chord.get("bass_alter", 0),
                        "distance": round(float(best["measure_distance"]), 5),
                        "confidence": round(float(best["confidence"]), 1),
                        "ocr_psm": best["psm"],
                        "page": page_number,
                        "system": system_index,
                    }
                    mapping_records.append(mapping_record)
                    system_result["chords"].append(mapping_record)

            page_report["systems"].append(system_result)
            page_report["unresolved"].extend(system_result["unresolved"])

        page_report["chords_inserted"] = page_inserted
        page_report["status"] = (
            "PASS"
            if page_inserted > 0 and not page_report["unresolved"]
            else "REVIEW"
        )
        if page_inserted == 0 and not page_report["unresolved"]:
            page_report["review_note"] = (
                "No chord symbol was recognized on a page that contains musical staves. "
                "Confirm whether the source has no chord labels or OCR missed them."
            )
        base_report["chords_inserted"] += page_inserted
        base_report["chords_detected"] += sum(
            len(system["chords"]) + len(system["unresolved"])
            for system in page_report["systems"]
        )
        base_report["unresolved"].extend(page_report["unresolved"])
        base_report["pages"].append(page_report)
        offset += len(regions)

    # Some OMR engines already emit <harmony> elements. Normalize those too,
    # so every visible chord uses a regular Unicode text label and no PUA glyph.
    unicode_labels_added = normalize_harmony_for_unicode_display(root)
    mapping_validation_issues = _validate_chord_mapping_index(root, mapping_records)

    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(output), encoding="UTF-8", xml_declaration=True, pretty_print=True)

    non_skipped = [page for page in base_report["pages"] if page["status"] != "SKIPPED"]
    if not non_skipped:
        base_report["status"] = "SKIPPED"
    elif (
        base_report["chords_inserted"] > 0
        and not base_report["unresolved"]
        and not mapping_validation_issues
        and all(page["status"] == "PASS" for page in non_skipped)
    ):
        base_report["status"] = "PASS"
    else:
        base_report["status"] = "REVIEW"
    base_report["output_file"] = output.name
    base_report["mapping_index"] = {
        "kind": "measure_to_harmony",
        "address": "part_id/measure_index/event_index",
        "count": len(mapping_records),
        "mapping_validation_issues": mapping_validation_issues,
        "music_model": "HarmonyData",
        "mappings": mapping_records,
    }
    base_report["unicode_chord_labels_added"] = unicode_labels_added
    base_report["chord_display"] = "ASCII-safe chord text in Noto Sans; structured harmony retained but hidden in print"
    if report_path:
        report = Path(report_path)
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text(json.dumps(base_report, ensure_ascii=False, indent=2), encoding="utf-8")
    return base_report
