#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Explicit, conservative merging of user-selected split measure fragments.

This module never creates, deletes, or changes a musical event. It only moves
existing MusicXML measure contents from the second selected fragment into the
first and removes the now-empty measure wrapper. Layout-only print directives
on the second fragment are discarded because the spacing optimizer recalculates
system/page breaks afterwards.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

from lxml import etree


def _local(node: etree._Element) -> str:
    return etree.QName(node).localname


def _child(node: etree._Element, name: str) -> etree._Element | None:
    return next((child for child in node if _local(child) == name), None)


def _text(node: etree._Element | None, default: str = "") -> str:
    return (node.text or "").strip() if node is not None else default


def _event_records(root: etree._Element) -> list[tuple[Any, ...]]:
    """A measure-number-independent signature of the complete event stream."""
    result: list[tuple[Any, ...]] = []
    for part_index, part in enumerate(x for x in root if _local(x) == "part"):
        part_id = part.get("id", str(part_index))
        for measure in (x for x in part if _local(x) == "measure"):
            for event in measure:
                name = _local(event)
                if name == "note":
                    pitch = _child(event, "pitch")
                    if pitch is not None:
                        pitch_value = (
                            _text(_child(pitch, "step")),
                            _text(_child(pitch, "alter"), "0"),
                            _text(_child(pitch, "octave")),
                        )
                    else:
                        pitch_value = None
                    ties = tuple(
                        x.get("type", "") for x in event if _local(x) == "tie"
                    )
                    lyrics = tuple(
                        (
                            lyric.get("number", "1"),
                            _text(_child(lyric, "text")),
                            _text(_child(lyric, "syllabic")),
                            tuple(
                                (x.get("type", ""), x.get("number", "1"))
                                for x in lyric if _local(x) == "extend"
                            ),
                        )
                        for lyric in event if _local(lyric) == "lyric"
                    )
                    notation = tuple(
                        (_local(x), etree.tostring(x, encoding="unicode"))
                        for x in event
                        if _local(x) in {
                            "pitch", "unpitched", "rest", "accidental",
                            "time-modification", "stem", "notehead", "beam",
                            "notations", "staff", "instrument",
                        }
                    )
                    result.append((
                        part_id, "note", pitch_value,
                        _child(event, "rest") is not None,
                        _text(_child(event, "duration")),
                        _text(_child(event, "voice"), "1"),
                        _child(event, "chord") is not None,
                        _child(event, "grace") is not None,
                        ties, notation, lyrics,
                    ))
                elif name in {"backup", "forward"}:
                    result.append((part_id, name, _text(_child(event, "duration"))))
                elif name == "direction":
                    result.append((part_id, "direction", etree.tostring(event, encoding="unicode")))
                elif name == "harmony":
                    result.append((part_id, "harmony", etree.tostring(event, encoding="unicode")))
    return result


def _hash(records: list[tuple[Any, ...]]) -> str:
    payload = json.dumps(records, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _active_meter_and_divisions(part: etree._Element, target_index: int) -> tuple[float, float]:
    divisions: float | None = None
    beats: float | None = None
    beat_type: float | None = None
    measures = [x for x in part if _local(x) == "measure"]
    for measure in measures[: target_index + 1]:
        attrs = _child(measure, "attributes")
        if attrs is None:
            continue
        value = _text(_child(attrs, "divisions"))
        if value:
            divisions = float(value)
        time = _child(attrs, "time")
        if time is not None:
            b, bt = _text(_child(time, "beats")), _text(_child(time, "beat-type"))
            if b and bt:
                beats, beat_type = float(b), float(bt)
    if divisions is None or beats is None or beat_type is None or beat_type <= 0:
        raise ValueError("Thiếu divisions/time signature để xác định độ dài ô nhịp.")
    return divisions, divisions * beats * 4.0 / beat_type


def _measure_duration(measure: etree._Element) -> tuple[float, set[str], list[str]]:
    total = 0.0
    voices: set[str] = set()
    blockers: list[str] = []
    for node in measure:
        name = _local(node)
        if name in {"backup", "forward"}:
            blockers.append(name)
        elif name == "barline":
            blockers.append("explicit_barline")
        elif name == "note":
            if _child(node, "grace") is not None:
                continue
            if _child(node, "chord") is not None:
                blockers.append("chord_tone_cursor")
                continue
            if node.get("print-object") == "no":
                blockers.append("hidden_spacer")
            voices.add(_text(_child(node, "voice"), "1"))
            duration = _text(_child(node, "duration"))
            if duration:
                total += float(duration)
    if len(voices) != 1:
        blockers.append("voice_count_not_one")
    return total, voices, blockers


def apply_manual_measure_merges(
    input_musicxml: str | Path,
    output_musicxml: str | Path,
    merge_pairs: Iterable[tuple[str | int, str | int]],
    *,
    section_start_measures: Iterable[str | int] = (),
    allowed_partial_measures: Iterable[str | int] = (),
    tolerance_divisions: float = 1.0,
) -> dict[str, Any]:
    """Merge explicitly selected adjacent underfull pairs if their sum is one bar.

    Measure numbers are 1-based. All parts must have matching measure counts.
    A rejected pair is left untouched. There is no automatic merge and no
    insertion/removal of note, rest, lyric, chord, tie or other musical events.
    """
    source, target = Path(input_musicxml), Path(output_musicxml)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    tree = etree.parse(str(source), parser)
    root = tree.getroot()
    if _local(root) != "score-partwise":
        raise ValueError("Chỉ hỗ trợ MusicXML score-partwise.")
    parts = [x for x in root if _local(x) == "part"]
    if not parts:
        raise ValueError("MusicXML không có part.")
    part_measures = [[x for x in part if _local(x) == "measure"] for part in parts]
    if len({len(x) for x in part_measures}) != 1:
        raise ValueError("Các part không có cùng số measure; không thể ghép đồng bộ an toàn.")

    before = _event_records(root)
    before_hash = _hash(before)
    section_starts = {str(x).strip() for x in section_start_measures}
    partial = {str(x).strip() for x in allowed_partial_measures}
    pairs: list[tuple[int, int]] = []
    occupied: set[int] = set()
    for raw_a, raw_b in merge_pairs:
        a, b = int(raw_a), int(raw_b)
        if a < 1 or b != a + 1:
            raise ValueError(f"Cặp ghép phải là hai measure liên tiếp, ví dụ 4+5: {a}+{b}.")
        if a in occupied or b in occupied:
            raise ValueError(f"Measure bị lặp trong nhiều cặp: {a}+{b}.")
        occupied.update((a, b))
        pairs.append((a, b))

    # Process descending so later deletions never change earlier requested ids.
    pairs.sort(reverse=True)
    merged: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []

    for first_no, second_no in pairs:
        if second_no > len(part_measures[0]):
            rejected.append({"pair": [first_no, second_no], "reason": "measure_out_of_range"})
            continue
        if (
            str(first_no) in section_starts or str(second_no) in section_starts
            or str(first_no) in partial or str(second_no) in partial
        ):
            rejected.append({"pair": [first_no, second_no], "reason": "section_boundary_or_declared_partial"})
            continue

        pair_ok = True
        per_part: list[tuple[etree._Element, etree._Element]] = []
        pair_reasons: list[str] = []
        combined_beats: list[float] = []
        for p_index, (part, measures) in enumerate(zip(parts, part_measures)):
            first, second = measures[first_no - 1], measures[second_no - 1]
            second_attributes = _child(second, "attributes")
            if second_attributes is not None:
                attr_names = {_local(x) for x in second_attributes}
                if attr_names - {"divisions"}:
                    pair_ok = False
                    pair_reasons.append(f"part_{p_index + 1}:second_fragment_has_non_layout_attributes")
                    continue
            try:
                divisions_a, expected_a = _active_meter_and_divisions(part, first_no - 1)
                divisions_b, expected_b = _active_meter_and_divisions(part, second_no - 1)
            except Exception as exc:
                pair_ok = False
                pair_reasons.append(f"part_{p_index + 1}:{exc}")
                continue
            if abs(divisions_a - divisions_b) > 1e-9 or abs(expected_a - expected_b) > tolerance_divisions:
                pair_ok = False
                pair_reasons.append(f"part_{p_index + 1}:meter_or_divisions_changed")
                continue
            dur_a, voices_a, blockers_a = _measure_duration(first)
            dur_b, voices_b, blockers_b = _measure_duration(second)
            blockers = blockers_a + blockers_b
            if blockers:
                pair_ok = False
                pair_reasons.extend(f"part_{p_index + 1}:{x}" for x in sorted(set(blockers)))
                continue
            if voices_a != voices_b:
                pair_ok = False
                pair_reasons.append(f"part_{p_index + 1}:voice_mismatch")
                continue
            if dur_a >= expected_a - tolerance_divisions or dur_b >= expected_b - tolerance_divisions:
                pair_ok = False
                pair_reasons.append(f"part_{p_index + 1}:one_or_both_measures_not_underfull")
                continue
            if abs((dur_a + dur_b) - expected_a) > tolerance_divisions:
                pair_ok = False
                pair_reasons.append(f"part_{p_index + 1}:combined_duration_not_one_bar")
                continue
            combined_beats.append((dur_a + dur_b) / divisions_a)
            per_part.append((first, second))

        if not pair_ok:
            rejected.append({"pair": [first_no, second_no], "reason": sorted(set(pair_reasons))})
            continue

        for part, (first, second) in zip(parts, per_part):
            for node in list(second):
                if _local(node) == "attributes":
                    continue
                # The second wrapper's page/system break is layout metadata;
                # the optimizer recalculates breaks after the merge.
                if _local(node) == "print":
                    second.remove(node)
                    continue
                second.remove(node)
                first.append(node)
            part.remove(second)
            measures = [x for x in part if _local(x) == "measure"]
            labels = [x.get("number", "") for x in measures]
            if all(value.isdigit() for value in labels):
                for index, measure in enumerate(measures, 1):
                    measure.set("number", str(index))

        for measures in part_measures:
            measures.pop(second_no - 1)
        merged.append({
            "pair": [first_no, second_no],
            "combined_duration_in_quarters": round(combined_beats[0], 6) if combined_beats else None,
            "events_added": 0,
            "events_deleted": 0,
            "reason": "two_explicitly_selected_underfull_fragments_sum_to_exactly_one_bar",
        })

    after = _event_records(root)
    after_hash = _hash(after)
    preserved = before_hash == after_hash and len(before) == len(after)
    if not preserved:
        raise RuntimeError("Music event stream changed during manual merge; output was not written.")

    target.parent.mkdir(parents=True, exist_ok=True)
    tree.write(str(target), encoding="UTF-8", xml_declaration=True, pretty_print=True)
    return {
        "engine": "ScoreFlow Manual Measure Merge",
        "version": "1.0.0",
        "status": "PASS" if not rejected else ("PARTIAL" if merged else "REVIEW"),
        "input_file": source.name,
        "output_file": target.name,
        "requested_pairs": [[a, b] for a, b in pairs],
        "merged_pairs": merged,
        "rejected_pairs": rejected,
        "summary": {"requested": len(pairs), "merged": len(merged), "rejected": len(rejected)},
        "events_before": len(before),
        "events_after": len(after),
        "music_event_hash_before": before_hash,
        "music_event_hash_after": after_hash,
        "music_event_hash_preserved": preserved,
        "music_events_added": 0,
        "music_events_deleted": 0,
    }
