#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Content-aware MusicXML spacing and page/system layout optimizer.

Changes only page defaults, lyric font metadata and system/page-break directives.
It never creates or removes notes/rests, changes pitch/duration/voice/tie/beam,
or edits lyric text. Measure widths account for rhythmic attacks, accidentals,
dots, tuplets, every separate lyric verse and chord symbols.
"""
from __future__ import annotations

import hashlib
import json
import math
import shutil
import tempfile
from pathlib import Path
from typing import Any

from lxml import etree

try:
    from PIL import ImageFont
except Exception:  # pragma: no cover
    ImageFont = None  # type: ignore[assignment]


# Typography ratios are renderer/font metrics, not song-specific coordinates.
# Verovio 6.5's default verse baseline pitch is approximately 1.112 em after
# the SVG-to-PDF physical-font-size calibration. The MusicXML baseline position
# needs a 1.30 correction in this renderer path; keep the value named and
# regression-tested across multiple font sizes and page geometries.
VEROVIO_REFERENCE_ROW_PITCH_PT = 36.65232849121094
VEROVIO_REFERENCE_LYRIC_SIZE = 8.0
VEROVIO_REFERENCE_LYRIC_HEIGHT_FACTOR = 2.0
VEROVIO_REFERENCE_LYRIC_FONT_SIZE_PT = 32.95
VEROVIO_REFERENCE_FONT_LINE_HEIGHT_EM = 1.36
VEROVIO_MUSICXML_ROW_PITCH_CORRECTION = 1.30
LYRIC_BASELINE_CLEARANCE_LINE_HEIGHT_RATIO = 0.36
LYRIC_ROW_GAP_PT = 6.0
DEFAULT_FONT_LINE_HEIGHT_EM = 1.36
# Harmony symbols occupy the area immediately above the next staff. Reserve
# explicit room after the previous lyric block so chord labels cannot collide
# with the last verse row when the renderer places them above that staff.
CHORD_CLEARANCE_BEFORE_NEXT_SYSTEM_MM = 30.0
MIN_LYRIC_WORD_GAP_MM = 3.5
MIN_LYRIC_STAFF_CLEARANCE_PT = 10.0


def _verovio_lyric_size(font_size_pt: float) -> float:
    """Return the same clamped lyricSize value passed to Verovio."""
    return min(8.0, max(2.0, 4.5 * float(font_size_pt) / 11.480315))


def _verovio_lyric_height_factor(
    font_size_pt: float,
    font_line_height_em: float,
) -> float:
    """Return the renderer line-height factor for this size and selected font."""
    return max(
        1.15,
        min(
            2.4,
            2.0
            * float(font_size_pt)
            / VEROVIO_REFERENCE_LYRIC_FONT_SIZE_PT
            * max(0.8, float(font_line_height_em))
            / VEROVIO_REFERENCE_FONT_LINE_HEIGHT_EM,
        ),
    )


def _verovio_default_row_pitch_pt(
    font_size_pt: float,
    font_line_height_em: float,
) -> float:
    """Estimate Verovio's unadjusted verse pitch from the options it receives."""
    size_scale = _verovio_lyric_size(font_size_pt) / VEROVIO_REFERENCE_LYRIC_SIZE
    height_scale = (
        _verovio_lyric_height_factor(font_size_pt, font_line_height_em)
        / VEROVIO_REFERENCE_LYRIC_HEIGHT_FACTOR
    )
    return VEROVIO_REFERENCE_ROW_PITCH_PT * size_scale * height_scale


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _child(node: etree._Element, name: str) -> etree._Element | None:
    return next((x for x in node if _local(x) == name), None)


def _children(node: etree._Element, name: str) -> list[etree._Element]:
    return [x for x in node if _local(x) == name]


def _text(node: etree._Element | None, default: str = "") -> str:
    return (node.text or "").strip() if node is not None else default


def _signature(root: etree._Element) -> str:
    """Hash musical events independent of measure wrappers and layout metadata."""
    events: list[tuple[Any, ...]] = []
    for pi, part in enumerate(x for x in root if _local(x) == "part"):
        pid = part.get("id", str(pi))
        for measure in (x for x in part if _local(x) == "measure"):
            for node in measure:
                if _local(node) == "note":
                    pitch = _child(node, "pitch")
                    p = None if pitch is None else (
                        _text(_child(pitch, "step")),
                        _text(_child(pitch, "alter"), "0"),
                        _text(_child(pitch, "octave")),
                    )
                    lyrics = tuple(
                        (
                            lyr.get("number", "1"),
                            _text(_child(lyr, "text")),
                            _text(_child(lyr, "syllabic")),
                            tuple(
                                (x.get("type", ""), x.get("number", "1"))
                                for x in lyr if _local(x) == "extend"
                            ),
                        )
                        for lyr in _children(node, "lyric")
                    )
                    notation = tuple(
                        ( _local(x), etree.tostring(x, encoding="unicode") )
                        for x in node
                        if _local(x) in {
                            "pitch", "unpitched", "rest", "accidental",
                            "time-modification", "stem", "notehead", "beam",
                            "notations", "staff", "instrument",
                        }
                    )
                    events.append((
                        pid, p, _child(node, "rest") is not None,
                        _text(_child(node, "duration")),
                        _text(_child(node, "voice"), "1"),
                        _child(node, "chord") is not None,
                        _child(node, "grace") is not None,
                        tuple(x.get("type", "") for x in node if _local(x) == "tie"),
                        notation, lyrics,
                    ))
                elif _local(node) in {"backup", "forward"}:
                    events.append((pid, _local(node), _text(_child(node, "duration"))))
                elif _local(node) in {"attributes", "barline"}:
                    events.append((pid, _local(node), etree.tostring(node, encoding="unicode")))
                elif _local(node) in {"harmony", "direction"}:
                    events.append((pid, _local(node), etree.tostring(node, encoding="unicode")))
    payload = json.dumps(events, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _font(font_path: str | None, size_pt: float):
    """Load a font at 96-DPI pixels for a physical point-size input."""
    if ImageFont is None:
        return None
    size_px = max(1, round(float(size_pt) * 96.0 / 72.0))
    candidates = [font_path] if font_path else []
    candidates += [
        "/usr/share/fonts/truetype/noto/NotoSans-CondensedBold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ]
    for candidate in candidates:
        if candidate:
            try:
                return ImageFont.truetype(candidate, size_px)
            except Exception:
                pass
    return ImageFont.load_default()


def _font_line_height_pt(font: Any, size_pt: float) -> float:
    """Return the actual font line-box height in physical PDF points.

    Pillow reports ascent/descent in the font's raster size (96-DPI px here).
    Normalize by the loaded size so 14 pt, 16 pt, 32.95 pt, custom fonts and
    fallback fonts all use their own vertical metrics.
    """
    requested = float(size_pt)
    if requested <= 0:
        raise ValueError("Lyric font size must be positive.")
    try:
        ascent_px, descent_px = font.getmetrics()
        loaded_px = float(getattr(font, "size", requested * 96.0 / 72.0))
        ratio = (float(ascent_px) + float(descent_px)) / max(loaded_px, 1.0)
        if ratio > 0:
            return requested * ratio
    except Exception:
        pass
    return requested * DEFAULT_FONT_LINE_HEIGHT_EM


def _font_vertical_metrics(font_path: str | None, size_pt: float) -> dict[str, float]:
    """Resolve physical font metrics for layout and return a stable report."""
    font = _font(font_path, size_pt)
    requested = float(size_pt)
    fallback = requested * DEFAULT_FONT_LINE_HEIGHT_EM
    try:
        ascent_px, descent_px = font.getmetrics()
        loaded_px = float(getattr(font, "size", requested * 96.0 / 72.0))
        scale = requested / max(loaded_px, 1.0)
        ascent_pt = float(ascent_px) * scale
        descent_pt = float(descent_px) * scale
        line_height_pt = (float(ascent_px) + float(descent_px)) * scale
        if line_height_pt <= 0:
            raise ValueError("invalid font line metrics")
    except Exception:
        ascent_pt = requested * 0.9
        descent_pt = max(0.0, fallback - ascent_pt)
        line_height_pt = fallback
    return {
        "font_size_pt": round(requested, 4),
        "ascent_pt": round(ascent_pt, 4),
        "descent_pt": round(descent_pt, 4),
        "line_height_pt": round(line_height_pt, 4),
        "line_height_em": round(line_height_pt / requested, 6),
        "baseline_clearance_pt": round(
            line_height_pt * LYRIC_BASELINE_CLEARANCE_LINE_HEIGHT_RATIO, 4
        ),
    }


def _text_width_mm(text: str, size_pt: float, font: Any) -> float:
    """Estimate rendered width in mm using a 96-DPI font and physical points."""
    if not text:
        return 0.0
    requested_px = max(1.0, float(size_pt) * 96.0 / 72.0)
    if font is not None:
        try:
            base_px = float(getattr(font, "size", requested_px))
            scale = requested_px / max(1.0, base_px)
            width_px = float(font.getlength(text)) * scale
        except Exception:
            width_px = len(text) * requested_px * 0.54
    else:
        width_px = len(text) * requested_px * 0.54
    return width_px * 25.4 / 96.0


def _lyric_row_width(words: list[tuple[str, str]], size_pt: float, font: Any) -> float:
    if not words:
        return 0.0
    width = 0.0
    for index, (text, syllabic) in enumerate(words):
        width += _text_width_mm(text, size_pt, font)
        if syllabic in {"begin", "middle"}:
            width += 2.4
        if index < len(words) - 1:
            width += MIN_LYRIC_WORD_GAP_MM
    return width


def _harmony_text(harmony: etree._Element) -> str:
    root = _child(harmony, "root")
    kind = _child(harmony, "kind")
    bass = _child(harmony, "bass")

    def pitch_text(node: etree._Element | None) -> str:
        if node is None:
            return ""
        step = _text(_child(node, "root-step")) or _text(_child(node, "bass-step"))
        alter = _text(_child(node, "root-alter")) or _text(_child(node, "bass-alter"))
        suffix = {"-1": "b", "-2": "bb", "1": "#", "2": "##"}.get(alter, "")
        return step + suffix

    # MusicXML kind@text may contain the complete chord symbol (e.g. Bbmaj7),
    # not only a quality suffix. Prefer that whole label instead of prepending
    # the root a second time and inflating the measure-width estimate.
    custom_symbol = (kind.get("text") or "").strip() if kind is not None else ""
    if custom_symbol:
        value = custom_symbol
    else:
        value = pitch_text(root) + (_text(kind) if kind is not None else "")
        if bass is not None:
            value += "/" + pitch_text(bass)
    return value


def _measure_width(
    measure: etree._Element,
    index: int,
    font_size_pt: float,
    font: Any,
    chord_font_size_pt: float,
) -> dict[str, Any]:
    notes = [x for x in measure if _local(x) == "note"]
    attacks = [x for x in notes if _child(x, "chord") is None and _child(x, "grace") is None]
    accidentals = sum(len(_children(x, "accidental")) for x in notes)
    dots = sum(len(_children(x, "dot")) for x in notes)
    tuplets = sum(sum(1 for y in x.iter() if _local(y) == "tuplet") for x in notes)
    beam_starts = sum(
        1 for x in notes
        if any(_local(y) == "beam" and _text(y) in {"begin", "forward hook"} for y in x)
    )
    directions = sum(1 for x in measure if _local(x) == "direction")
    chord_labels = [_harmony_text(x) for x in measure if _local(x) == "harmony"]
    chord_widths = [_text_width_mm(x, chord_font_size_pt, font) + 3.0 for x in chord_labels if x]

    verse_words: dict[str, list[tuple[str, str]]] = {}
    for note in notes:
        for lyric in _children(note, "lyric"):
            number = lyric.get("number", "1")
            text = _text(_child(lyric, "text"))
            if not text:
                continue
            syllabic = _text(_child(lyric, "syllabic"))
            verse_words.setdefault(number, []).append((text, syllabic))
    verse_widths = {
        verse: _lyric_row_width(items, font_size_pt, font)
        for verse, items in verse_words.items()
    }
    max_lyric_width = max(verse_widths.values(), default=0.0)

    # The prior engine used max(note width, lyric width) alone, which ignored
    # the space occupied by chord labels. Here note columns are additive,
    # then the longest independent lyric row is compared against them.
    rhythmic_demand = (
        5.4 + len(attacks) * 3.05 + accidentals * 2.25
        + dots * 1.0 + tuplets * 2.0 + beam_starts * 0.35 + directions * 3.0
    )
    chord_demand = sum(chord_widths) + max(0, len(chord_widths) - 1) * 2.0
    width = max(max(rhythmic_demand, max_lyric_width), rhythmic_demand + chord_demand * 0.22) + 5.0
    return {
        "index": index,
        "measure_number": measure.get("number", str(index + 1)),
        "width_mm": round(width, 2),
        "note_attacks": len(attacks),
        "visible_rests": sum(
            1 for x in notes
            if _child(x, "rest") is not None and x.get("print-object") != "no"
        ),
        "accidentals": accidentals,
        "dots": dots,
        "tuplets": tuplets,
        "lyric_words_by_verse": {key: len(value) for key, value in verse_words.items()},
        "lyric_widths_mm": {key: round(value, 2) for key, value in verse_widths.items()},
        "max_lyric_width_mm": round(max_lyric_width, 2),
        "chord_labels": chord_labels,
        "chord_width_demand_mm": round(chord_demand, 2),
    }


def _measure_boundary_profile(measure: etree._Element) -> dict[str, Any]:
    """Summarize musical evidence that should influence a natural system break."""
    tie_out = False
    lyric_continues = False
    phrase_end = False
    lyric_rows = 0
    for note in _children(measure, "note"):
        if any(x.get("type") == "start" for x in _children(note, "tie")):
            tie_out = True
        notations = _child(note, "notations")
        if notations is not None and any(
            _local(item) == "tied" and item.get("type") == "start"
            for item in notations.iter()
        ):
            tie_out = True
        for lyric in _children(note, "lyric"):
            text = _text(_child(lyric, "text"))
            if not text:
                continue
            lyric_rows += 1
            syllabic = _text(_child(lyric, "syllabic"), "single")
            extender = any(
                _local(item) == "extend" and item.get("type") in {"start", "continue"}
                for item in lyric
            )
            lyric_continues = lyric_continues or syllabic in {"begin", "middle"} or extender
            if text.rstrip().endswith((".", "!", "?", ";", ":", "…")):
                phrase_end = True
    repeat_end = False
    for barline in _children(measure, "barline"):
        repeat = _child(barline, "repeat")
        ending = _child(barline, "ending")
        if repeat is not None and repeat.get("direction") == "backward":
            repeat_end = True
        if ending is not None and ending.get("type") in {"stop", "discontinue"}:
            repeat_end = True

    # Positive values discourage a break; negative values reward a natural phrase edge.
    penalty = (6.0 if tie_out else 0.0)
    penalty += (4.0 if lyric_continues else 0.0)
    penalty -= (4.0 if phrase_end else 0.0)
    penalty -= (1.5 if repeat_end else 0.0)
    return {
        "tie_out": tie_out,
        "lyric_continues": lyric_continues,
        "phrase_end": phrase_end,
        "repeat_end": repeat_end,
        "lyric_items": lyric_rows,
        "break_penalty": round(penalty, 2),
    }


def _aggregate_boundary_profiles(measures_by_part: list[list[etree._Element]]) -> list[dict[str, Any]]:
    """Merge boundary evidence across synchronized parts/staves."""
    if not measures_by_part:
        return []
    measure_count = min((len(items) for items in measures_by_part), default=0)
    profiles = []
    for index in range(measure_count):
        items = [_measure_boundary_profile(part[index]) for part in measures_by_part]
        tie_out = any(item["tie_out"] for item in items)
        lyric_continues = any(item["lyric_continues"] for item in items)
        phrase_end_count = sum(1 for item in items if item["phrase_end"])
        repeat_end = any(item["repeat_end"] for item in items)
        # A phrase edge in one lyric row should not override a tied continuation
        # or a melisma in another part. Use a bounded reward for aligned text rows.
        penalty = (6.0 if tie_out else 0.0) + (4.0 if lyric_continues else 0.0)
        penalty -= min(6.0, phrase_end_count * 2.0)
        penalty -= 1.5 if repeat_end else 0.0
        profiles.append({
            "after_measure_index_1based": index + 1,
            "tie_out": tie_out,
            "lyric_continues": lyric_continues,
            "phrase_end_count": phrase_end_count,
            "repeat_end": repeat_end,
            "break_penalty": round(penalty, 2),
        })
    return profiles


def _partition_exact(
    widths: list[float],
    groups: int,
    available: float,
    *,
    boundary_penalties: list[float] | None = None,
    max_measures_per_system: int = 8,
) -> list[int] | None:
    """V1-style phrase-aware DP using V2 measured widths and content constraints."""
    n = len(widths)
    if groups < 1 or groups > n:
        return None
    prefix = [0.0]
    for value in widths:
        prefix.append(prefix[-1] + value)
    target_width = min(available * 0.92, prefix[-1] / groups)
    penalties = boundary_penalties or [0.0] * n
    if len(penalties) != n:
        raise ValueError("boundary_penalties must contain one value per measure.")
    max_measures = max(1, int(max_measures_per_system))
    inf = float("inf")
    dp = [[inf] * (n + 1) for _ in range(groups + 1)]
    prev = [[-1] * (n + 1) for _ in range(groups + 1)]
    dp[0][0] = 0.0
    for g in range(1, groups + 1):
        min_end = g
        max_end = n - (groups - g)
        for end in range(min_end, max_end + 1):
            min_start = max(g - 1, end - max_measures)
            for start in range(min_start, end):
                if not math.isfinite(dp[g - 1][start]):
                    continue
                width = prefix[end] - prefix[start]
                if width > available:
                    continue
                measure_count = end - start
                fill_ratio = width / max(1.0, available)
                # Keep V1's 92% target fill, short-line penalty and tie/phrase awareness.
                segment_cost = ((fill_ratio - min(0.92, target_width / max(1.0, available))) ** 2) * 55.0
                segment_cost += 5.0
                if measure_count == 1 and fill_ratio < 0.55:
                    segment_cost += 14.0 * (0.55 - fill_ratio) / 0.55
                if end < n:
                    segment_cost += float(penalties[end - 1])
                # Retain a light count-balance term so equally filled candidates
                # do not create an unnecessarily uneven number of measures per line.
                count_target = n / groups
                segment_cost += 0.035 * (
                    (measure_count - count_target) / max(1.0, count_target)
                ) ** 2
                cost = dp[g - 1][start] + segment_cost
                if cost < dp[g][end]:
                    dp[g][end], prev[g][end] = cost, start
    if not math.isfinite(dp[groups][n]):
        return None
    starts = [n]
    end = n
    for g in range(groups, 0, -1):
        start = prev[g][end]
        if start < 0:
            return None
        starts.append(start)
        end = start
    return sorted(starts[1:])


def _choose_phrase_aware_system_breaks(
    widths: list[float],
    available: float,
    *,
    boundary_penalties: list[float] | None = None,
    max_measures_per_system: int = 8,
    system_penalty: float = 5.0,
    short_line_penalty: float = 14.0,
) -> list[int] | None:
    """V1-style global DP: choose both break locations and the system count.

    Unlike exact-N partitioning, this optimizes the whole score in one pass.
    It preserves V1's 92% fill target, per-system penalty, short-single-bar
    penalty and eight-measure cap, while adding V2 lyric/melisma/phrase evidence.
    """
    n = len(widths)
    if n == 0:
        return []
    if available <= 0:
        raise ValueError("available width must be positive.")
    penalties = boundary_penalties or [0.0] * n
    if len(penalties) != n:
        raise ValueError("boundary_penalties must contain one value per measure.")
    max_measures = max(1, int(max_measures_per_system))
    prefix = [0.0]
    for value in widths:
        prefix.append(prefix[-1] + float(value))

    inf = float("inf")
    dp = [inf] * (n + 1)
    previous = [-1] * (n + 1)
    dp[0] = 0.0
    for end in range(1, n + 1):
        start_min = max(0, end - max_measures)
        for start in range(end - 1, start_min - 1, -1):
            width = prefix[end] - prefix[start]
            measure_count = end - start
            # V2 does not silently overflow a system, even for a single wide bar.
            if width > available:
                continue
            fill_ratio = width / available
            segment_cost = ((1.0 - fill_ratio) - 0.08) ** 2 * 55.0
            segment_cost += float(system_penalty)
            if measure_count == 1 and fill_ratio < 0.55:
                segment_cost += (
                    float(short_line_penalty) * (0.55 - fill_ratio) / 0.55
                )
            if end < n:
                segment_cost += float(penalties[end - 1])
            cost = dp[start] + segment_cost
            if cost < dp[end]:
                dp[end] = cost
                previous[end] = start

    if previous[n] < 0:
        return None
    starts: list[int] = []
    cursor = n
    while cursor > 0:
        start = previous[cursor]
        if start < 0:
            return None
        starts.append(start)
        cursor = start
    return sorted(starts)


def _measure_start_print(measure: etree._Element) -> etree._Element | None:
    """Return a print directive before the first event, not a mid-measure one."""
    event_names = {"note", "backup", "forward", "direction", "harmony"}
    for node in measure:
        if _local(node) in event_names:
            break
        if _local(node) == "print":
            return node
    return None


def _clear_layout_flags(root: etree._Element) -> None:
    for measure in (x for x in root.iter() if _local(x) == "measure"):
        seen_music_event = False
        for node in list(measure):
            if _local(node) in {"note", "backup", "forward", "direction", "harmony"}:
                seen_music_event = True
            if _local(node) != "print":
                continue
            if not seen_music_event:
                node.attrib.pop("new-system", None)
                node.attrib.pop("new-page", None)


def _set_page_defaults(
    root: etree._Element,
    page_width_mm: float,
    page_height_mm: float,
    margin_mm: float,
    system_distance_mm: float,
    lyric_font_size_pt: float,
    lyric_font_family: str,
) -> None:
    namespace = etree.QName(root).namespace
    def q(name: str) -> str:
        return f"{{{namespace}}}{name}" if namespace else name

    defaults = _child(root, "defaults")
    if defaults is None:
        defaults = etree.Element(q("defaults"))
        children = list(root)
        part_list = next((x for x in children if _local(x) == "part-list"), None)
        root.insert(children.index(part_list) if part_list is not None else len(children), defaults)

    scaling = _child(defaults, "scaling")
    if scaling is None:
        scaling = etree.SubElement(defaults, q("scaling"))
        etree.SubElement(scaling, q("millimeters")).text = "7"
        etree.SubElement(scaling, q("tenths")).text = "40"
    mm = float(_text(_child(scaling, "millimeters"), "7"))
    tenths = float(_text(_child(scaling, "tenths"), "40"))
    ratio = tenths / mm if mm else 40.0 / 7.0

    for old in list(defaults):
        if _local(old) in {"page-layout", "system-layout", "lyric-font"}:
            defaults.remove(old)

    page = etree.Element(q("page-layout"))
    etree.SubElement(page, q("page-height")).text = str(round(page_height_mm * ratio))
    etree.SubElement(page, q("page-width")).text = str(round(page_width_mm * ratio))
    margins = etree.SubElement(page, q("page-margins"), type="both")
    margin = str(round(margin_mm * ratio))
    for name in ("left-margin", "right-margin", "top-margin", "bottom-margin"):
        etree.SubElement(margins, q(name)).text = margin
    defaults.append(page)

    system = etree.Element(q("system-layout"))
    system_margins = etree.SubElement(system, q("system-margins"))
    etree.SubElement(system_margins, q("left-margin")).text = "0"
    etree.SubElement(system_margins, q("right-margin")).text = "0"
    etree.SubElement(system, q("system-distance")).text = str(round(system_distance_mm * ratio))
    defaults.append(system)

    lyric_font = etree.Element(q("lyric-font"), {
        "font-family": lyric_font_family,
        "font-size": f"{lyric_font_size_pt:g}",
        "font-weight": "bold",
    })
    defaults.append(lyric_font)



def _clef_top_line_pitch_index(sign: str, line: int, octave_change: int = 0) -> int:
    """Diatonic pitch index of the top line for a MusicXML clef."""
    references = {"G": (4, 4), "F": (3, 3), "C": (4, 0)}
    octave, step = references.get(str(sign).upper(), (4, 4))
    return (octave + int(octave_change)) * 7 + step + 2 * (5 - max(1, min(5, int(line))))


def _lowest_note_y_tenths(
    part_measures: list[etree._Element], start: int, end: int, *,
    staff_number: str | None = None,
) -> float:
    """Find the lowest notehead relative to its staff top line (treble A3=-60)."""
    clefs: dict[str, tuple[str, int, int]] = {"1": ("G", 2, 0)}
    step_index = {"C": 0, "D": 1, "E": 2, "F": 3, "G": 4, "A": 5, "B": 6}
    lowest: float | None = None
    for measure_index, measure in enumerate(part_measures[:end]):
        for attributes in _children(measure, "attributes"):
            for clef in _children(attributes, "clef"):
                number = _text(_child(clef, "number"), "1")
                sign = _text(_child(clef, "sign"), "G")
                try:
                    line = int(_text(_child(clef, "line"), "2"))
                    octave_change = int(_text(_child(clef, "clef-octave-change"), "0"))
                except ValueError:
                    sign, line, octave_change = "G", 2, 0
                clefs[number] = (sign, line, octave_change)
        if measure_index < start:
            continue
        for note in _children(measure, "note"):
            pitch = _child(note, "pitch")
            if pitch is None or _child(note, "rest") is not None:
                continue
            number = _text(_child(note, "staff"), "1")
            if staff_number is not None and number != str(staff_number):
                continue
            step = _text(_child(pitch, "step")).upper()
            if step not in step_index:
                continue
            try:
                octave = int(_text(_child(pitch, "octave")))
            except ValueError:
                continue
            sign, line, octave_change = clefs.get(number, ("G", 2, 0))
            top_line = _clef_top_line_pitch_index(sign, line, octave_change)
            y = float((octave * 7 + step_index[step] - top_line) * 5)
            lowest = y if lowest is None else min(lowest, y)
    return min(-40.0, lowest) if lowest is not None else -40.0


def _assign_lyric_positions_for_system(
    part_measures: list[etree._Element], start: int, end: int, *,
    lyric_font_size_pt: float, points_per_tenth: float,
    font_line_height_pt: float | None = None,
) -> list[dict[str, Any]]:
    """Place each verse row using the selected font's measured line height."""
    lyrics_by_staff: dict[str, dict[str, list[etree._Element]]] = {}
    for measure in part_measures[start:end]:
        for note in _children(measure, "note"):
            staff = _text(_child(note, "staff"), "1")
            for lyric in _children(note, "lyric"):
                if _text(_child(lyric, "text")):
                    verse = lyric.get("number", "1")
                    lyrics_by_staff.setdefault(staff, {}).setdefault(verse, []).append(lyric)

    reports: list[dict[str, Any]] = []
    glyph_height_pt = (
        float(font_line_height_pt)
        if font_line_height_pt is not None and font_line_height_pt > 0
        else float(lyric_font_size_pt) * DEFAULT_FONT_LINE_HEIGHT_EM
    )
    row_gap_pt = LYRIC_ROW_GAP_PT
    points_per_tenth = max(points_per_tenth, 1e-6)

    # These are Verovio 6.5 renderer calibrations expressed as dimensionless
    # font-relative ratios. The actual selected font's line-box height is
    # measured above; no score, title, pitch, or fixed page coordinate is used.
    renderer_row_pitch_correction = VEROVIO_MUSICXML_ROW_PITCH_CORRECTION
    glyph_height_tenths = glyph_height_pt / points_per_tenth
    row_pitch_tenths = (
        (glyph_height_pt + row_gap_pt) / points_per_tenth
        * renderer_row_pitch_correction
    )
    baseline_render_correction_pt = (
        glyph_height_pt * LYRIC_BASELINE_CLEARANCE_LINE_HEIGHT_RATIO
    )
    baseline_offset_tenths = (
        baseline_render_correction_pt / points_per_tenth
        * renderer_row_pitch_correction
    )
    for staff, verses in sorted(
        lyrics_by_staff.items(),
        key=lambda item: int(item[0]) if item[0].isdigit() else 999,
    ):
        lowest = _lowest_note_y_tenths(part_measures, start, end, staff_number=staff)
        clearance_pt = MIN_LYRIC_STAFF_CLEARANCE_PT + max(0.0, -40.0 - lowest) * points_per_tenth
        first_baseline = (
            min(-40.0, lowest)
            - clearance_pt / points_per_tenth
            - glyph_height_tenths
            - baseline_offset_tenths
        )
        ordered = sorted(
            verses,
            key=lambda value: (0, int(value)) if str(value).isdigit() else (1, str(value)),
        )
        baselines: dict[str, float] = {}
        for row_index, verse in enumerate(ordered):
            baseline = first_baseline - row_index * row_pitch_tenths
            baselines[verse] = round(baseline, 2)
            for lyric in verses[verse]:
                lyric.set("default-y", f"{baseline:.2f}")
                lyric.set("placement", "below")
                lyric.attrib.pop("relative-y", None)
        reports.append({
            "staff": staff,
            "lyric_rows": len(ordered),
            "lowest_note_y_tenths": round(lowest, 2),
            "lyric_baselines_tenths": baselines,
            "glyph_height_pt_estimate": round(glyph_height_pt, 2),
            "glyph_height_line_box_em": round(glyph_height_pt / max(float(lyric_font_size_pt), 1e-6), 4),
            "row_pitch_pt_target": round(glyph_height_pt + row_gap_pt, 2),
            "row_pitch_renderer_correction": renderer_row_pitch_correction,
            "row_pitch_musicxml_tenths": round(row_pitch_tenths, 2),
            "baseline_render_correction_pt": round(baseline_render_correction_pt, 2),
            "baseline_render_correction_tenths": round(baseline_offset_tenths, 2),
            "clearance_below_lowest_note_pt": round(clearance_pt, 2),
        })
    return reports


def _lyric_vertical_metrics(
    verse_rows: int, lyric_font_size_pt: float, *,
    lowest_note_y_tenths: float = -40.0,
    points_per_tenth: float = 72.0 * 0.175 / 25.4,
    font_line_height_pt: float | None = None,
) -> dict[str, float]:
    """Estimate lyric block height from the selected font's vertical metrics."""
    rows = max(0, int(verse_rows))
    staff_height_mm = 40.0 * points_per_tenth * 25.4 / 72.0
    glyph_height_pt = (
        float(font_line_height_pt)
        if rows and font_line_height_pt is not None and font_line_height_pt > 0
        else (float(lyric_font_size_pt) * DEFAULT_FONT_LINE_HEIGHT_EM if rows else 0.0)
    )
    row_gap_pt = LYRIC_ROW_GAP_PT if rows else 0.0
    clearance_pt = (
        MIN_LYRIC_STAFF_CLEARANCE_PT + max(0.0, -40.0 - float(lowest_note_y_tenths)) * points_per_tenth
        if rows else 0.0
    )
    baseline_render_correction_pt = (
        glyph_height_pt * LYRIC_BASELINE_CLEARANCE_LINE_HEIGHT_RATIO if rows else 0.0
    )
    lyric_block_pt = rows * glyph_height_pt + (rows - 1) * row_gap_pt if rows else 0.0
    if rows == 0:
        terminal_below_staff_mm = 0.0
        gap_after_mm = 16.0
    else:
        terminal_below_staff_mm = (
            clearance_pt + baseline_render_correction_pt + lyric_block_pt
        ) * 25.4 / 72.0
        # Multi-verse blocks keep the roomier 8 mm paragraph gap. A single
        # lyric row uses 6 mm so a chorus/one-verse system does not waste the
        # vertical budget needed to keep the final system on the same page.
        gap_after_mm = 6.0 if rows == 1 else 8.0
    terminal_height_mm = staff_height_mm + terminal_below_staff_mm
    # MusicXML system-distance is measured from the previous staff's
    # bottom line to the next staff's top line. The top-to-top pitch therefore
    # includes the previous staff height as a separate component.
    system_distance_mm = terminal_below_staff_mm + gap_after_mm
    return {
        "staff_height_mm": staff_height_mm,
        "terminal_height_mm": terminal_height_mm,
        "baseline_render_correction_pt": round(baseline_render_correction_pt, 2),
        "clearance_below_lowest_note_pt": round(clearance_pt, 2),
        "lyric_block_height_pt": round(lyric_block_pt, 2),
        "system_distance_mm": system_distance_mm,
        "system_pitch_mm": staff_height_mm + system_distance_mm,
        "gap_after_lyric_block_mm": gap_after_mm,
    }


def _system_distance_for_verses(
    verse_count: int, lyric_font_size_pt: float, *,
    lowest_note_y_tenths: float = -40.0,
    points_per_tenth: float = 72.0 * 0.175 / 25.4,
    font_line_height_pt: float | None = None,
) -> float:
    return _lyric_vertical_metrics(
        verse_count, lyric_font_size_pt,
        lowest_note_y_tenths=lowest_note_y_tenths,
        points_per_tenth=points_per_tenth,
        font_line_height_pt=font_line_height_pt,
    )["system_distance_mm"]


def _pack_systems_by_vertical_budget(
    system_pitch_mm: list[float], *, page_height_mm: float, margin_mm: float,
    max_systems_per_page: int, reserved_vertical_mm: float = 14.5,
    terminal_heights_mm: list[float] | None = None,
) -> tuple[list[int], list[int], float]:
    """Pack full systems by staff, lyric-block and inter-system heights."""
    max_systems = max(1, int(max_systems_per_page))
    budget = float(page_height_mm) - 2.0 * float(margin_mm) - max(0.0, float(reserved_vertical_mm))
    if budget <= 0:
        raise ValueError("Page height and margins leave no vertical layout budget.")

    if terminal_heights_mm is None:
        breaks: list[int] = []
        distribution: list[int] = []
        count = 0
        load = 0.0
        for index, pitch in enumerate(system_pitch_mm):
            value = max(1.0, float(pitch))
            if count and (count >= max_systems or load + value > budget):
                distribution.append(count)
                breaks.append(index)
                count = 0
                load = 0.0
            count += 1
            load += value
        if count:
            distribution.append(count)
        # Keep the established orphan-page balancing behavior for old callers.
        if len(distribution) >= 2 and distribution[-1] == 1 and distribution[-2] >= 3:
            last_page_start = sum(distribution[:-1])
            moved_index = last_page_start - 1
            if (
                distribution[-1] + 1 <= max_systems
                and sum(float(v) for v in system_pitch_mm[moved_index:]) <= budget
            ):
                distribution[-2] -= 1
                distribution[-1] += 1
                breaks[-1] -= 1
        return breaks, distribution, round(budget, 2)

    if len(terminal_heights_mm) != len(system_pitch_mm):
        raise ValueError("terminal_heights_mm must match system_pitch_mm.")
    breaks = []
    distribution = []
    count = 0
    load = 0.0
    previous_gap = 0.0
    for index, (pitch, terminal) in enumerate(zip(system_pitch_mm, terminal_heights_mm)):
        terminal = max(1.0, float(terminal))
        candidate_load = terminal if count == 0 else load + previous_gap + terminal
        if count and (count >= max_systems or candidate_load > budget):
            distribution.append(count)
            breaks.append(index)
            count = 0
            load = terminal
        else:
            load = candidate_load
        count += 1
        previous_gap = max(0.0, float(pitch) - terminal)
    if count:
        distribution.append(count)

    # When content-aware terminal heights are supplied, the old branch did
    # not balance a final one-system page. Move one system from the previous
    # page only when the two-system final page fits the measured budget.
    if len(distribution) >= 2 and distribution[-1] == 1 and distribution[-2] >= 3:
        moved_index = sum(distribution[:-1]) - 1
        rebalanced_load = max(1.0, float(terminal_heights_mm[moved_index]))
        for index in range(moved_index + 1, len(system_pitch_mm)):
            gap_after_previous = max(
                0.0,
                float(system_pitch_mm[index - 1]) - float(terminal_heights_mm[index - 1]),
            )
            rebalanced_load += gap_after_previous + max(1.0, float(terminal_heights_mm[index]))
        if distribution[-1] + 1 <= max_systems and rebalanced_load <= budget:
            distribution[-2] -= 1
            distribution[-1] += 1
            breaks[-1] = moved_index

    return breaks, distribution, round(budget, 2)


def _set_print_system_distance(
    print_node: etree._Element,
    distance_mm: float,
    ratio: float,
) -> None:
    """Write a per-system MusicXML print/system-layout override."""
    namespace = etree.QName(print_node).namespace
    def q(name: str) -> str:
        return f"{{{namespace}}}{name}" if namespace else name

    layouts = [node for node in print_node if _local(node) == "system-layout"]
    if layouts:
        system_layout = layouts[0]
        for duplicate in layouts[1:]:
            print_node.remove(duplicate)
    else:
        system_layout = etree.Element(q("system-layout"))
        # print/system-layout precedes staff-layout and measure-numbering.
        insert_at = next(
            (
                index for index, node in enumerate(print_node)
                if _local(node) in {"staff-layout", "measure-numbering"}
            ),
            len(print_node),
        )
        print_node.insert(insert_at, system_layout)

    distance = next(
        (node for node in system_layout if _local(node) == "system-distance"),
        None,
    )
    if distance is None:
        distance = etree.SubElement(system_layout, q("system-distance"))
    distance.text = str(round(float(distance_mm) * ratio))


def _layout_break_signature(root: etree._Element) -> list[tuple[str, str, str]]:
    """Capture explicit system/page starts so typography-only changes cannot reflow."""
    signature = []
    for measure in (node for node in root.iter() if _local(node) == "measure"):
        print_node = _measure_start_print(measure)
        signature.append((
            measure.get("number", ""),
            print_node.get("new-system", "") if print_node is not None else "",
            print_node.get("new-page", "") if print_node is not None else "",
        ))
    return signature



def _note_event_signature(root: etree._Element) -> str:
    """Hash note/rest events without lyric labels or engraving-only metadata."""
    events: list[tuple[Any, ...]] = []
    for part_index, part in enumerate(x for x in root if _local(x) == "part"):
        part_id = part.get("id", str(part_index))
        for measure_index, measure in enumerate(x for x in part if _local(x) == "measure"):
            for note in _children(measure, "note"):
                pitch = _child(note, "pitch")
                pitch_value = None if pitch is None else (
                    _text(_child(pitch, "step")),
                    _text(_child(pitch, "alter"), "0"),
                    _text(_child(pitch, "octave")),
                )
                events.append((
                    part_id, measure.get("number", str(measure_index + 1)),
                    pitch_value, _child(note, "rest") is not None,
                    _text(_child(note, "duration")),
                    _text(_child(note, "voice"), "1"),
                    _text(_child(note, "type")),
                    _child(note, "chord") is not None,
                    _child(note, "grace") is not None,
                    tuple(x.get("type", "") for x in note if _local(x) == "tie"),
                ))
    payload = json.dumps(events, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def normalize_section_lyric_numbers(
    input_musicxml: str | Path,
    output_musicxml: str | Path,
    sections: list[dict[str, Any]],
    *,
    section_id: str = "chorus",
    display_lyric_number: str = "1",
) -> dict[str, Any]:
    """Renumber a non-overlapping section's lyric row for compact engraving.

    The OCR/section identity is retained in the report. Only MusicXML lyric
    @number values in the declared measure range change; note pitches,
    durations, rests, ties, and lyric text remain untouched.
    """
    source, target = Path(input_musicxml), Path(output_musicxml)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    tree = etree.parse(str(source), parser)
    root = tree.getroot()
    if _local(root) != "score-partwise":
        raise ValueError("Chỉ hỗ trợ MusicXML score-partwise.")
    before_note_signature = _note_event_signature(root)
    parts = [node for node in root if _local(node) == "part"]
    normalized_sections: list[dict[str, Any]] = []
    total_changed = 0
    found_section = False

    for section in sections or []:
        if str(section.get("section_id", "")).casefold() != section_id.casefold():
            continue
        found_section = True
        source_number = str(section.get("source_lyric_number", section.get("lyric_number", "4")))
        target_number = str(section.get("display_lyric_number", display_lyric_number))
        try:
            start_measure = int(section["start_measure"])
            end_measure = int(section["end_measure"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Section {section_id!r} thiếu phạm vi measure hợp lệ.") from exc
        if start_measure < 1 or end_measure < start_measure:
            raise ValueError(f"Section {section_id!r} có phạm vi measure không hợp lệ.")
        changed = 0
        conflicts: list[dict[str, Any]] = []
        for other_section in sections or []:
            if str(other_section.get("section_id", "")).casefold() == section_id.casefold():
                continue
            try:
                other_start = int(other_section["start_measure"])
                other_end = int(other_section["end_measure"])
            except (KeyError, TypeError, ValueError):
                continue
            other_number = str(other_section.get("display_lyric_number", other_section.get("lyric_number", "1")))
            overlaps = max(start_measure, other_start) <= min(end_measure, other_end)
            if overlaps and other_number == target_number:
                conflicts.append({
                    "section_id": other_section.get("section_id"),
                    "reason": "chorus_measure_range_overlaps_existing_display_row",
                })

        for part in parts:
            measures = [node for node in part if _local(node) == "measure"]
            for index, measure in enumerate(measures, 1):
                try:
                    measure_number = int(measure.get("number", str(index)))
                except ValueError:
                    measure_number = index
                if not start_measure <= measure_number <= end_measure:
                    continue
                for note in _children(measure, "note"):
                    lyrics = _children(note, "lyric")
                    source_lyrics = [lyric for lyric in lyrics if lyric.get("number", "1") == source_number]
                    if not source_lyrics:
                        continue
                    target_lyrics = [
                        lyric for lyric in lyrics
                        if lyric.get("number", "1") == target_number
                        and lyric not in source_lyrics
                    ]
                    if target_lyrics:
                        conflicts.append({
                            "measure": measure.get("number", str(index)),
                            "reason": "target_lyric_number_already_exists_on_note",
                        })
                        continue
                    for lyric in source_lyrics:
                        lyric.set("number", target_number)
                        changed += 1
        if conflicts:
            raise ValueError(
                f"Không thể chuẩn hóa section {section_id!r}: trùng lyric number "
                f"{target_number!r}; {conflicts[:5]!r}"
            )
        if changed == 0:
            raise ValueError(
                f"Không tìm thấy lyric number {source_number!r} trong measures "
                f"{start_measure}-{end_measure} của section {section_id!r}."
            )
        total_changed += changed
        normalized_sections.append({
            "section_id": section_id,
            "source_lyric_number": source_number,
            "display_lyric_number": target_number,
            "start_measure": start_measure,
            "end_measure": end_measure,
            "lyric_elements_renumbered": changed,
        })

    if not found_section:
        return {
            "engine": "ScoreFlow Section-aware Lyrics Layout",
            "version": "1.0.0",
            "status": "SKIPPED",
            "reason": f"No {section_id!r} section supplied.",
            "lyric_elements_renumbered": 0,
            "note_events_preserved": True,
        }

    after_note_signature = _note_event_signature(root)
    if before_note_signature != after_note_signature:
        raise RuntimeError("Section lyric normalization changed note/rest events.")
    target.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    return {
        "engine": "ScoreFlow Section-aware Lyrics Layout",
        "version": "1.0.0",
        "status": "PASS",
        "input_file": source.name,
        "output_file": target.name,
        "sections": normalized_sections,
        "lyric_elements_renumbered": total_changed,
        "note_events_preserved": True,
        "note_event_signature_before": before_note_signature,
        "note_event_signature_after": after_note_signature,
        "layout_effect": "Chorus is engraved as the first lyric row in its own non-overlapping section.",
    }


def apply_lyric_typography(
    input_musicxml: str | Path,
    output_musicxml: str | Path,
    *,
    page_width_mm: float = 406.4,
    page_height_mm: float = 228.6,
    margin_mm: float = 6.35,
    system_distance_mm: float = 52.0,
    lyric_font_size_pt: float = 40.0,
    lyric_font_family: str = "Noto Sans Condensed",
    lyric_font_path: str | None = None,
) -> dict[str, Any]:
    """Apply the 2027 typography profile without changing source system breaks.

    This is the source-layout path: it applies page defaults and the Unicode
    lyric face, but it never recalculates measure/system boundaries.
    """
    source, target = Path(input_musicxml), Path(output_musicxml)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    tree = etree.parse(str(source), parser)
    root = tree.getroot()
    if _local(root) != "score-partwise":
        raise ValueError("Chỉ hỗ trợ MusicXML score-partwise.")
    before_hash = _signature(root)
    before_breaks = _layout_break_signature(root)
    part_count = sum(1 for node in root if _local(node) == "part")
    measure_count = sum(
        1 for part in root if _local(part) == "part"
        for measure in part if _local(measure) == "measure"
    )
    lyric_count = sum(1 for node in root.iter() if _local(node) == "lyric")
    font = _font(lyric_font_path, lyric_font_size_pt)
    font_line_height_pt = _font_line_height_pt(font, lyric_font_size_pt)

    _set_page_defaults(
        root,
        page_width_mm,
        page_height_mm,
        margin_mm,
        system_distance_mm,
        lyric_font_size_pt,
        lyric_font_family,
    )
    # MusicXML 3.1 stores lyric typography in <defaults><lyric-font>; individual
    # <lyric> elements must not carry unsupported font-family/size/weight attrs.
    for lyric in (node for node in root.iter() if _local(node) == "lyric"):
        for attribute in ("font-size", "font-family", "font-weight"):
            lyric.attrib.pop(attribute, None)
        for text_node in _children(lyric, "text"):
            text_node.set("font-family", lyric_font_family)
            text_node.set("font-weight", "bold")
            text_node.set("font-size", f"{lyric_font_size_pt:g}")

    # Keep source system/page starts, but make vertical pitch responsive to
    # the number of lyric verses in each already-defined system.
    parts = [node for node in root if _local(node) == "part"]
    measures_by_part = [
        [node for node in part if _local(node) == "measure"]
        for part in parts
    ]
    first_part_measures = measures_by_part[0] if measures_by_part else []
    system_starts = [0] if first_part_measures else []
    for index, measure in enumerate(first_part_measures[1:], 1):
        print_node = _measure_start_print(measure)
        if print_node is not None and (print_node.get("new-system") == "yes" or print_node.get("new-page") == "yes"):
            system_starts.append(index)

    scaling = _child(_child(root, "defaults"), "scaling")
    scaling_mm = float(_text(_child(scaling, "millimeters"), "7"))
    scaling_tenths = float(_text(_child(scaling, "tenths"), "40"))
    scaling_ratio = scaling_tenths / scaling_mm if scaling_mm else 40.0 / 7.0
    system_distance_report: list[dict[str, Any]] = []
    for system_no, start in enumerate(system_starts):
        end = (
            system_starts[system_no + 1]
            if system_no + 1 < len(system_starts)
            else len(first_part_measures)
        )
        verse_numbers: set[str] = set()
        for part_measures in measures_by_part:
            for measure in part_measures[start:end]:
                for note in _children(measure, "note"):
                    for lyric in _children(note, "lyric"):
                        if _text(_child(lyric, "text")):
                            verse_numbers.add(lyric.get("number", "1"))
        distance_mm = _system_distance_for_verses(
            len(verse_numbers), lyric_font_size_pt,
            font_line_height_pt=font_line_height_pt,
        )
        system_distance_report.append({
            "system": system_no + 1,
            "first_measure": start + 1,
            "last_measure": end,
            "lyric_verse_rows": len(verse_numbers),
            "system_distance_mm": distance_mm,
        })
        distance_for_current_start_mm = (
            float(system_distance_report[system_no - 1]["system_distance_mm"])
            if system_no > 0
            else distance_mm
        )
        system_distance_report[-1]["distance_from_previous_system_mm"] = round(
            distance_for_current_start_mm, 2
        )
        system_distance_report[-1]["system_distance_semantics"] = (
            "distance_from_previous_system_bottom_to_this_system_top"
        )
        for part_measures in measures_by_part:
            start_measure = part_measures[start]
            print_node = _measure_start_print(start_measure)
            if print_node is None:
                namespace = etree.QName(start_measure).namespace
                print_node = etree.Element(
                    f"{{{namespace}}}print" if namespace else "print"
                )
                start_measure.insert(0, print_node)
            _set_print_system_distance(
                print_node, distance_for_current_start_mm, scaling_ratio
            )

    # The global layout is only a fallback; retain the smallest local system
    # pitch so sparse sections do not inherit the verse's largest distance.
    default_distance_mm = min(
        (float(item["system_distance_mm"]) for item in system_distance_report),
        default=float(system_distance_mm),
    )
    _set_page_defaults(
        root,
        page_width_mm,
        page_height_mm,
        margin_mm,
        default_distance_mm,
        lyric_font_size_pt,
        lyric_font_family,
    )

    after_hash = _signature(root)
    after_breaks = _layout_break_signature(root)
    if before_hash != after_hash:
        raise RuntimeError("Typography-only pass changed the musical event signature.")
    if before_breaks != after_breaks:
        raise RuntimeError("Typography-only pass changed source system/page breaks.")

    target.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    return {
        "engine": "ScoreFlow Lyric Typography Profile",
        "version": "1.0.0",
        "status": "PASS",
        "input_file": source.name,
        "output_file": target.name,
        "parts": part_count,
        "measures": measure_count,
        "lyric_elements": lyric_count,
        "lyric_font_family": lyric_font_family,
        "lyric_font_size_pt": lyric_font_size_pt,
        "default_system_distance_mm": default_distance_mm,
        "system_distance_mm_by_system": system_distance_report,
        "vertical_spacing_mode": "per_system_lyric_verse_count_with_compact_global_fallback",
        "music_content_changed": False,
        "source_system_breaks_preserved": True,
        "music_content_hash_before": before_hash,
        "music_content_hash_after": after_hash,
    }


def _optimize_musicxml_layout_once(
    input_musicxml: str | Path,
    output_musicxml: str | Path,
    *,
    omr_json_path: str | None = None,
    fixed_system_starts_1based: list[int] | None = None,
    fixed_page_start_measures_1based: list[int] | None = None,
    page_width_mm: float = 406.4,
    page_height_mm: float = 228.6,
    margin_mm: float = 6.35,
    systems_per_page: int = 4,
    target_system_count: int | None = None,
    lyric_font_size_pt: float = 14.0,
    lyric_font_family: str = "Noto Sans Condensed",
    lyric_font_path: str | None = None,
    chord_font_size_pt: float | None = None,
) -> dict[str, Any]:
    source, target_path = Path(input_musicxml), Path(output_musicxml)
    if systems_per_page < 1:
        raise ValueError("systems_per_page must be >= 1")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    tree = etree.parse(str(source), parser)
    root = tree.getroot()
    if _local(root) != "score-partwise":
        raise ValueError("Chỉ hỗ trợ MusicXML score-partwise.")
    parts = [node for node in root if _local(node) == "part"]
    if not parts:
        raise ValueError("MusicXML không có part.")
    measures_by_part = [[node for node in part if _local(node) == "measure"] for part in parts]
    if len({len(items) for items in measures_by_part}) != 1:
        raise ValueError("Các part có số measure khác nhau; không thể layout đồng bộ.")
    measures = measures_by_part[0]
    if not measures:
        raise ValueError("MusicXML không có measure.")

    before_hash = _signature(root)
    font = _font(lyric_font_path, lyric_font_size_pt)
    font_line_height_pt = _font_line_height_pt(font, lyric_font_size_pt)
    chord_font_size_pt = float(chord_font_size_pt) if chord_font_size_pt is not None else lyric_font_size_pt * 0.92
    records: list[dict[str, Any]] = []
    for measure_index in range(len(measures)):
        per_part = [
            _measure_width(part_measures[measure_index], measure_index,
                           lyric_font_size_pt, font, chord_font_size_pt)
            for part_measures in measures_by_part
        ]
        records.append(max(per_part, key=lambda item: item["width_mm"]))
    widths = [float(item["width_mm"]) for item in records]
    available = page_width_mm - 2.0 * margin_mm
    if available <= 0:
        raise ValueError("Page margins leave no printable width.")

    boundary_profiles = _aggregate_boundary_profiles(measures_by_part)
    boundary_penalties = [float(item["break_penalty"]) for item in boundary_profiles]
    fixed_starts = None
    if fixed_system_starts_1based is not None:
        fixed_starts = [int(value) for value in fixed_system_starts_1based]
        if (
            not fixed_starts
            or fixed_starts[0] != 1
            or fixed_starts != sorted(set(fixed_starts))
            or any(value < 1 or value > len(widths) for value in fixed_starts)
        ):
            raise ValueError("fixed_system_starts_1based must be sorted, unique, in-range, and start at measure 1.")
        starts = [value - 1 for value in fixed_starts]
        desired_systems = len(starts)
        relaxed = False
        if any(sum(widths[start:end]) > available for start, end in zip(
            starts, starts[1:] + [len(widths)]
        )):
            starts = None
    elif target_system_count is None:
        # Default unified flow uses the original V1 global DP: the DP itself
        # decides how many systems are needed; no preliminary system-count
        # heuristic can force an unnatural distribution.
        starts = _choose_phrase_aware_system_breaks(
            widths,
            available,
            boundary_penalties=boundary_penalties,
            max_measures_per_system=8,
        )
        desired_systems = len(starts) if starts is not None else 0
        relaxed = False
    else:
        desired_systems = max(1, min(int(target_system_count), len(widths)))
        starts = _partition_exact(
            widths, desired_systems, available,
            boundary_penalties=boundary_penalties,
            max_measures_per_system=8,
        )
        relaxed = False
        if starts is None:
            for candidate in range(desired_systems + 1, len(widths) + 1):
                starts = _partition_exact(
                    widths, candidate, available,
                    boundary_penalties=boundary_penalties,
                    max_measures_per_system=8,
                )
                if starts is not None:
                    desired_systems = candidate
                    relaxed = True
                    break
    if starts is None:
        too_wide = [records[i] for i, width in enumerate(widths) if width > available]
        return {
            "engine": "ScoreFlow Content-Aware Spacing Optimizer",
            "version": "2.0.0",
            "status": "REVIEW",
            "error": "one_or_more_single_measures_exceed_page_width",
            "available_width_mm": round(available, 2),
            "unfit_measures": too_wide,
            "music_content_changed": False,
        }

    defaults_node = _child(root, "defaults")
    scaling_node = _child(defaults_node, "scaling") if defaults_node is not None else None
    scaling_mm = float(_text(_child(scaling_node, "millimeters"), "7")) if scaling_node is not None else 7.0
    scaling_tenths = float(_text(_child(scaling_node, "tenths"), "40")) if scaling_node is not None else 40.0
    scaling_ratio = scaling_tenths / scaling_mm if scaling_mm else 40.0 / 7.0
    points_per_tenth = (
        scaling_mm / scaling_tenths * 72.0 / 25.4
        if scaling_tenths else 72.0 * 0.175 / 25.4
    )

    system_plans: list[dict[str, Any]] = []
    for system_no, start in enumerate(starts):
        end = starts[system_no + 1] if system_no + 1 < len(starts) else len(records)
        verse_count = max(
            (len(records[index].get("lyric_words_by_verse", {})) for index in range(start, end)),
            default=0,
        )
        lowest_note = min(
            (_lowest_note_y_tenths(part_measures, start, end) for part_measures in measures_by_part),
            default=-40.0,
        )
        metrics = _lyric_vertical_metrics(
            verse_count, lyric_font_size_pt,
            lowest_note_y_tenths=lowest_note,
            points_per_tenth=points_per_tenth,
            font_line_height_pt=font_line_height_pt,
        )
        system_chord_labels = [
            label
            for index in range(start, end)
            for label in records[index].get("chord_labels", [])
        ]
        system_plans.append({
            "system": system_no + 1,
            "first_measure": start + 1,
            "last_measure": end,
            "lyric_verse_rows": verse_count,
            "lowest_note_y_tenths": round(lowest_note, 2),
            "system_chord_labels": system_chord_labels,
            "chord_clearance_before_next_system_mm": 0.0,
            "vertical_flow_order": "staff_then_all_verse_rows_then_next_staff",
            **{key: round(value, 2) for key, value in metrics.items()},
        })

    # Reserve a chord-label lane above the next staff. This space belongs to
    # the gap after the current system's lyric block, not to the lyric rows,
    # so lyric baselines and every musical event remain unchanged.
    for plan, next_plan in zip(system_plans, system_plans[1:]):
        if next_plan.get("system_chord_labels"):
            plan["chord_clearance_before_next_system_mm"] = CHORD_CLEARANCE_BEFORE_NEXT_SYSTEM_MM
            plan["gap_after_lyric_block_mm"] = round(
                float(plan["gap_after_lyric_block_mm"]) + CHORD_CLEARANCE_BEFORE_NEXT_SYSTEM_MM,
                2,
            )
            plan["system_distance_mm"] = round(
                float(plan["system_distance_mm"]) + CHORD_CLEARANCE_BEFORE_NEXT_SYSTEM_MM,
                2,
            )
            plan["system_pitch_mm"] = round(
                float(plan["system_pitch_mm"]) + CHORD_CLEARANCE_BEFORE_NEXT_SYSTEM_MM,
                2,
            )

    system_starts_1based = [int(item["first_measure"]) for item in system_plans]
    fixed_page_starts = (
        [int(value) for value in fixed_page_start_measures_1based]
        if fixed_page_start_measures_1based is not None else None
    )
    if fixed_page_starts is None:
        page_break_indices, page_distribution, vertical_page_budget_mm = _pack_systems_by_vertical_budget(
            [float(item["system_pitch_mm"]) for item in system_plans],
            page_height_mm=page_height_mm,
            margin_mm=margin_mm,
            max_systems_per_page=systems_per_page,
            reserved_vertical_mm=14.5,
            terminal_heights_mm=[float(item["terminal_height_mm"]) for item in system_plans],
        )
    else:
        if (
            fixed_page_starts != sorted(set(fixed_page_starts))
            or any(value not in system_starts_1based for value in fixed_page_starts)
            or any(value <= 1 for value in fixed_page_starts)
        ):
            raise ValueError(
                "fixed_page_start_measures_1based must be sorted unique system starts after measure 1."
            )
        forced_indices = [
            system_starts_1based.index(value)
            for value in fixed_page_starts
        ]
        segment_starts = [0, *forced_indices]
        segment_ends = [*forced_indices, len(system_plans)]
        page_break_indices = []
        page_distribution = []
        vertical_page_budget_mm = None
        pitches = [float(item["system_pitch_mm"]) for item in system_plans]
        terminals = [float(item["terminal_height_mm"]) for item in system_plans]
        for segment_index, (segment_start, segment_end) in enumerate(
            zip(segment_starts, segment_ends)
        ):
            local_breaks, local_distribution, local_budget = _pack_systems_by_vertical_budget(
                pitches[segment_start:segment_end],
                page_height_mm=page_height_mm,
                margin_mm=margin_mm,
                max_systems_per_page=systems_per_page,
                reserved_vertical_mm=14.5,
                terminal_heights_mm=terminals[segment_start:segment_end],
            )
            if segment_index > 0:
                page_break_indices.append(segment_start)
            page_break_indices.extend(segment_start + value for value in local_breaks)
            page_distribution.extend(local_distribution)
            vertical_page_budget_mm = local_budget
        if vertical_page_budget_mm is None:
            raise RuntimeError("No page segments were produced by fixed source page packing.")
    page_start_systems = set(page_break_indices)
    page_number_by_system: list[int] = []
    for page_number, count in enumerate(page_distribution, 1):
        page_number_by_system.extend([page_number] * count)

    # defaults/system-layout is only a fallback. Every encoded system has
    # its own <print><system-layout> override below; using the largest system
    # distance globally was stretching one-row chorus systems like 3-verse
    # systems and wasting most of the lower half of page 2.
    default_system_distance = min(
        (float(item["system_distance_mm"]) for item in system_plans),
        default=16.0,
    )
    _set_page_defaults(
        root, page_width_mm, page_height_mm, margin_mm,
        default_system_distance, lyric_font_size_pt, lyric_font_family,
    )
    for lyric in (node for node in root.iter() if _local(node) == "lyric"):
        for attribute in ("font-size", "font-family", "font-weight"):
            lyric.attrib.pop(attribute, None)
        for text_node in _children(lyric, "text"):
            text_node.set("font-family", lyric_font_family)
            text_node.set("font-weight", "bold")
            text_node.set("font-size", f"{lyric_font_size_pt:g}")
    _clear_layout_flags(root)

    page_breaks: list[int] = []
    system_breaks: list[int] = []
    system_distance_report: list[dict[str, Any]] = []
    lyric_position_report: list[dict[str, Any]] = []
    for system_no, start in enumerate(starts):
        plan = system_plans[system_no]
        end = int(plan["last_measure"])
        system_distance_mm = float(plan["system_distance_mm"])
        system_distance_report.append({**plan, "page": page_number_by_system[system_no]})
        if start > 0:
            system_breaks.append(start + 1)
        for part_index, part_measures in enumerate(measures_by_part):
            start_measure = part_measures[start]
            print_node = _measure_start_print(start_measure)
            if print_node is None:
                namespace = etree.QName(start_measure).namespace
                print_node = etree.Element(f"{{{namespace}}}print" if namespace else "print")
                start_measure.insert(0, print_node)
            if start > 0:
                print_node.set("new-system", "yes")
            if system_no in page_start_systems:
                print_node.set("new-page", "yes")
            # MusicXML system-distance belongs to the *current* system's
            # print directive but measures from the bottom of the PREVIOUS
            # system to the top of this one. Each plan stores the distance
            # after its own system, so encode the preceding plan at this start.
            # The first system's value is only a harmless defaults-compatible
            # placeholder because MusicXML ignores it on the first page system.
            distance_for_current_start_mm = (
                float(system_plans[system_no - 1]["system_distance_mm"])
                if system_no > 0
                else system_distance_mm
            )
            _set_print_system_distance(
                print_node, distance_for_current_start_mm, scaling_ratio
            )
            system_distance_report[-1]["distance_from_previous_system_mm"] = round(
                distance_for_current_start_mm, 2
            )
            system_distance_report[-1]["system_distance_semantics"] = (
                "distance_from_previous_system_bottom_to_this_system_top"
            )
            for lyric_position in _assign_lyric_positions_for_system(
                part_measures, start, end,
                lyric_font_size_pt=lyric_font_size_pt,
                points_per_tenth=points_per_tenth,
                font_line_height_pt=font_line_height_pt,
            ):
                lyric_position_report.append({
                    "system": system_no + 1,
                    "part": parts[part_index].get("id", ""),
                    **lyric_position,
                })
        if system_no in page_start_systems:
            page_breaks.append(start + 1)

    after_hash = _signature(root)
    content_preserved = before_hash == after_hash
    if not content_preserved:
        raise RuntimeError("Content signature changed: layout optimizer must be notation-only.")

    target_path.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(target_path), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    system_ranges = []
    for idx, start in enumerate(starts):
        end = starts[idx + 1] if idx + 1 < len(starts) else len(widths)
        system_ranges.append({
            "system": idx + 1,
            "first_measure": start + 1,
            "last_measure": end,
            "measures": end - start,
            "estimated_width_mm": round(sum(widths[start:end]), 2),
            "available_width_mm": round(available, 2),
            "utilization": round(sum(widths[start:end]) / available, 3),
            "page": page_number_by_system[idx],
        })
    return {
        "engine": "ScoreFlow Content-Aware Spacing Optimizer",
        "version": "2.1.0",
        "status": "PASS" if content_preserved else "REVIEW",
        "input_file": source.name,
        "output_file": target_path.name,
        "measure_count": len(measures),
        "system_count": desired_systems,
        "systems_per_page_target": systems_per_page,
        "systems_per_page_actual": page_distribution,
        "vertical_page_budget_mm": vertical_page_budget_mm,
        "system_starts_1based": [value + 1 for value in starts],
        "system_break_measures_1based": system_breaks,
        "page_break_before_systems_1based": page_breaks,
        "measures_per_system": [item["measures"] for item in system_ranges],
        "system_ranges": system_ranges,
        "available_width_mm": round(available, 2),
        "page_size_mm": [page_width_mm, page_height_mm],
        "lyric_font_family": lyric_font_family,
        "lyric_font_size_pt": lyric_font_size_pt,
        "lyric_font_size_unit": "numeric MusicXML font size, no CSS suffix",
        "chord_font_size_pt": chord_font_size_pt,
        "default_system_distance_mm": default_system_distance,
        "system_distance_is_per_system": True,
        "system_distance_mm_by_system": system_distance_report,
        "lyric_vertical_positioning": lyric_position_report,
        "vertical_spacing_mode": "lowest_note_anchored_lyric_rows_with_content_aware_page_packing",
        "target_system_count_relaxed": relaxed,
        "music_content_hash_before": before_hash,
        "music_content_hash_after": after_hash,
        "music_content_changed": not content_preserved,
        "measure_widths": records,
        "layout_algorithm": (
            "source_system_breaks_locked_with_v2_measured_width_and_vertical_metrics"
            if fixed_starts is not None else
            "v1_phrase_aware_dynamic_programming_with_v2_measured_width_and_vertical_metrics"
        ),
        "system_break_rationales": [
            {
                "before_measure_1based": int(start + 1),
                "boundary_after_measure_1based": int(start),
                "boundary_profile": boundary_profiles[start - 1] if start > 0 and start - 1 < len(boundary_profiles) else None,
            }
            for start in starts if start > 0
        ],
        "principles": [
            "V1-style dynamic programming selects phrase-aware measure groups using tie, syllable continuation and phrase-end evidence.",
            "V2 measures lyric width with the selected font and includes all lyric verses, note density and chord demand.",
            "A source layout is retained only when OMR maps every source system to contiguous MusicXML measures; those breaks are then locked.",
            "One selected layout authority writes all <print> system/page breaks; the renderer never reflows them.",
            "No note or rest is inserted, removed, or changed by the spacing optimizer.",
            "Vertical order is staff, all lyric verse rows for that staff, then the next staff.",
            "Every lyric row is placed below the lowest notehead in its system.",
            "The next system starts only after the complete previous lyric block and a reserved chord-label lane.",
            "Rows use estimated glyph height plus inter-row clearance.",
            "Multi-verse lyric blocks retain an 8 mm paragraph gap; one-row blocks use 6 mm.",
            "Pages are packed using staff height, lyric block height and the gap after each block.",
            "The actual PDF must pass independent raster and text-geometry QA.",
        ],
    }


def optimize_musicxml_layout(
    input_musicxml: str | Path,
    output_musicxml: str | Path,
    *,
    omr_json_path: str | None = None,
    fixed_system_starts_1based: list[int] | None = None,
    fixed_page_start_measures_1based: list[int] | None = None,
    page_width_mm: float = 406.4,
    page_height_mm: float = 228.6,
    margin_mm: float = 6.35,
    systems_per_page: int = 4,
    target_system_count: int | None = None,
    lyric_font_size_pt: float = 14.0,
    lyric_font_family: str = "Noto Sans Condensed",
    lyric_font_path: str | None = None,
    chord_font_size_pt: float | None = None,
    auto_fit_lyric_size: bool = False,
    minimum_lyric_font_size_pt: float | None = None,
) -> dict[str, Any]:
    """Find the largest lyric size that achieves the fewest pages."""
    base_size = float(lyric_font_size_pt)
    minimum_size = (
        max(1.0, min(base_size, float(minimum_lyric_font_size_pt)))
        if minimum_lyric_font_size_pt is not None else base_size * 0.85
    )
    if auto_fit_lyric_size:
        # Try the original size first, then reduce in explicit 5% steps.
        scales = [1.0, 0.95, 0.90, 0.85]
        candidates = [
            round(base_size * scale, 2)
            for scale in scales
            if base_size * scale >= minimum_size - 1e-6
        ]
        if not candidates or candidates[-1] > minimum_size + 1e-6:
            candidates.append(round(minimum_size, 2))
    else:
        candidates = [round(base_size, 2)]

    target = Path(output_musicxml)
    target.parent.mkdir(parents=True, exist_ok=True)
    successful: list[tuple[int, float, Path, dict[str, Any]]] = []
    attempts: list[dict[str, Any]] = []
    last_review: dict[str, Any] | None = None
    with tempfile.TemporaryDirectory(prefix="scoreflow_auto_fit_") as work_dir:
        for index, candidate_size in enumerate(candidates):
            candidate_path = Path(work_dir) / f"candidate_{index:03d}.musicxml"
            chord_size = (
                float(chord_font_size_pt)
                if chord_font_size_pt is not None else base_size * 0.92
            )
            report = _optimize_musicxml_layout_once(
                input_musicxml, candidate_path,
                omr_json_path=omr_json_path,
                fixed_system_starts_1based=fixed_system_starts_1based,
                fixed_page_start_measures_1based=fixed_page_start_measures_1based,
                page_width_mm=page_width_mm,
                page_height_mm=page_height_mm,
                margin_mm=margin_mm,
                systems_per_page=systems_per_page,
                target_system_count=target_system_count,
                lyric_font_size_pt=candidate_size,
                lyric_font_family=lyric_font_family,
                lyric_font_path=lyric_font_path,
                chord_font_size_pt=chord_size,
            )
            page_count = len(report.get("systems_per_page_actual", []))
            attempts.append({
                "lyric_font_size_pt": candidate_size,
                "lyric_scale_percent": round(candidate_size / max(base_size, 1e-6) * 100.0, 2),
                "status": report.get("status"),
                "page_count": page_count,
                "systems_per_page": report.get("systems_per_page_actual"),
            })
            if report.get("status") == "PASS" and candidate_path.is_file():
                successful.append((page_count, -candidate_size, candidate_path, report))
            else:
                last_review = report

        if not successful:
            if last_review is not None:
                last_review["auto_fit_lyric_size"] = auto_fit_lyric_size
                last_review["auto_fit_candidates"] = attempts
                last_review["minimum_lyric_font_size_pt"] = round(minimum_size, 2)
                return last_review
            return {
                "engine": "ScoreFlow Content-Aware Spacing Optimizer",
                "version": "2.0.0",
                "status": "REVIEW",
                "error": "no_layout_candidate_passed",
                "auto_fit_candidates": attempts,
                "music_content_changed": False,
            }

        best_pages, negative_size, best_path, best_report = min(
            successful, key=lambda item: (item[0], item[1])
        )
        shutil.copyfile(best_path, target)
        selected_size = -negative_size
        best_report["output_file"] = target.name
        best_report["lyric_font_size_pt"] = selected_size
        best_report["lyric_scale_percent"] = round(selected_size / max(base_size, 1e-6) * 100.0, 2)
        best_report["auto_fit_lyric_size"] = auto_fit_lyric_size
        best_report["minimum_lyric_font_size_pt"] = round(minimum_size, 2)
        best_report["auto_fit_candidate_count"] = len(attempts)
        best_report["auto_fit_selected_page_count"] = best_pages
        best_report["auto_fit_candidates"] = attempts
        return best_report


