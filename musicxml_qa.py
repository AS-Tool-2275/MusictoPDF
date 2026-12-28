#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""MusicXML structural QA and conservative, duration-preserving repairs.

The module never changes pitch, duration, voice, ties, lyrics, or measure order.
It only fills a missing visual note type when the existing MusicXML duration
maps exactly to a conventional type (optionally dotted/tupleted).
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import tempfile
import zipfile
from collections import Counter
from importlib import resources
from pathlib import Path, PurePosixPath
from typing import Any

from lxml import etree


_NOTE_TYPE_QUARTERS = {
    "maxima": 32.0,
    "long": 16.0,
    "breve": 8.0,
    "whole": 4.0,
    "half": 2.0,
    "quarter": 1.0,
    "eighth": 0.5,
    "16th": 0.25,
    "32nd": 0.125,
    "64th": 0.0625,
    "128th": 0.03125,
    "256th": 0.015625,
    "512th": 0.0078125,
    "1024th": 0.00390625,
}
_NOTE_TYPE_ORDER = list(_NOTE_TYPE_QUARTERS)
_CHILD_ORDER = {
    name: index
    for index, name in enumerate(
        (
            "grace", "cue", "chord", "pitch", "unpitched", "rest", "duration",
            "tie", "instrument", "footnote", "level", "voice", "type", "dot",
            "accidental", "time-modification", "stem", "notehead", "staff",
            "beam", "notations", "lyric", "play", "listen",
        )
    )
}


def _local(element: etree._Element) -> str:
    if isinstance(element.tag, str):
        return etree.QName(element).localname
    if isinstance(element, etree._Comment):
        return "#comment"
    if isinstance(element, etree._ProcessingInstruction):
        return "#processing-instruction"
    return "#non-element"


def _children(element: etree._Element, name: str) -> list[etree._Element]:
    return [child for child in element if _local(child) == name]


def _first(element: etree._Element, name: str) -> etree._Element | None:
    return next((child for child in element if _local(child) == name), None)


def _text(element: etree._Element | None, default: str = "") -> str:
    return (element.text or "").strip() if element is not None else default


def _new_child(parent: etree._Element, name: str, value: str) -> etree._Element:
    namespace = etree.QName(parent).namespace
    tag = f"{{{namespace}}}{name}" if namespace else name
    node = etree.Element(tag)
    node.text = value
    return node


def _insert_in_musicxml_order(parent: etree._Element, node: etree._Element) -> None:
    rank = _CHILD_ORDER.get(_local(node), 10_000)
    for index, child in enumerate(parent):
        if _CHILD_ORDER.get(_local(child), 10_000) > rank:
            parent.insert(index, node)
            return
    parent.append(node)


def _safe_xml_bytes(source: Path) -> tuple[bytes, str]:
    """Read .musicxml/.xml or extract the root score from a compressed .mxl."""
    data = source.read_bytes()
    if source.suffix.lower() != ".mxl" and not data[:4].startswith(b"PK"):
        return data, source.name

    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = archive.namelist()
        for name in names:
            member = PurePosixPath(name)
            if member.is_absolute() or ".." in member.parts:
                raise ValueError(f"Unsafe path in MXL archive: {name}")
        root_name = None
        if "META-INF/container.xml" in names:
            container = etree.fromstring(
                archive.read("META-INF/container.xml"),
                parser=etree.XMLParser(resolve_entities=False, no_network=True),
            )
            for node in container.iter():
                if _local(node) == "rootfile" and node.get("full-path"):
                    root_name = node.get("full-path")
                    break
        if root_name not in names:
            candidates = [
                name for name in names
                if name.lower().endswith((".musicxml", ".xml"))
                and not name.startswith("META-INF/")
            ]
            if not candidates:
                raise ValueError("MXL archive has no MusicXML score document.")
            root_name = candidates[0]
        return archive.read(root_name), root_name


def _parse_xml(data: bytes) -> etree._ElementTree:
    parser = etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        recover=False,
        remove_blank_text=False,
        huge_tree=False,
    )
    return etree.parse(io.BytesIO(data), parser)


def _event_signature(root: etree._Element) -> str:
    """Hash musical event content, excluding visual note-type metadata."""
    events: list[tuple[Any, ...]] = []
    for part_index, part in enumerate(
        node for node in root if _local(node) == "part"
    ):
        part_id = part.get("id", str(part_index))
        for measure in (node for node in part if _local(node) == "measure"):
            measure_no = measure.get("number", "")
            for note in _children(measure, "note"):
                pitch = _first(note, "pitch")
                rest = _first(note, "rest")
                if pitch is not None:
                    pitch_value = (
                        _text(_first(pitch, "step")),
                        _text(_first(pitch, "alter"), "0"),
                        _text(_first(pitch, "octave")),
                    )
                else:
                    pitch_value = None
                duration = _text(_first(note, "duration"))
                voice = _text(_first(note, "voice"))
                ties = tuple(
                    child.get("type", "")
                    for child in note
                    if _local(child) == "tie"
                )
                lyrics = tuple(
                    _text(_first(lyric, "text"))
                    for lyric in _children(note, "lyric")
                )
                events.append(
                    (
                        part_id, pitch_value, rest is not None, duration,
                        voice, _first(note, "chord") is not None, ties, lyrics,
                    )
                )
    payload = json.dumps(events, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _type_candidate(
    duration_ql: float,
    actual_notes: int = 1,
    normal_notes: int = 1,
    max_dots: int = 3,
    tolerance: float = 1e-6,
) -> tuple[str, int] | None:
    if actual_notes <= 0 or normal_notes <= 0:
        return None
    # MusicXML duration is the performed duration. Undo the tuplet ratio to
    # infer the written note value without changing the actual duration.
    written_ql = duration_ql * actual_notes / normal_notes
    candidates: list[tuple[float, int, str]] = []
    for note_type in _NOTE_TYPE_ORDER:
        base = _NOTE_TYPE_QUARTERS[note_type]
        for dots in range(max_dots + 1):
            factor = 2.0 - (1.0 / (2**dots)) if dots else 1.0
            expected = base * factor
            candidates.append((abs(written_ql - expected), dots, note_type))
    if not candidates:
        return None
    difference, dots, note_type = min(candidates)
    if difference <= max(tolerance, abs(written_ql) * 1e-7):
        return note_type, dots
    return None


_XML_NAMESPACE_SCHEMA = """<?xml version="1.0"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
           targetNamespace="http://www.w3.org/XML/1998/namespace"
           xmlns:xml="http://www.w3.org/XML/1998/namespace"
           attributeFormDefault="qualified">
  <xs:attribute name="lang" type="xs:language"/>
  <xs:attribute name="space">
    <xs:simpleType>
      <xs:restriction base="xs:NCName">
        <xs:enumeration value="default"/>
        <xs:enumeration value="preserve"/>
      </xs:restriction>
    </xs:simpleType>
  </xs:attribute>
  <xs:attribute name="base" type="xs:anyURI"/>
  <xs:attribute name="id" type="xs:ID"/>
</xs:schema>
"""

_XLINK_NAMESPACE_SCHEMA = """<?xml version="1.0"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema"
           targetNamespace="http://www.w3.org/1999/xlink"
           xmlns:xlink="http://www.w3.org/1999/xlink"
           attributeFormDefault="qualified">
  <xs:attribute name="type">
    <xs:simpleType>
      <xs:restriction base="xs:NCName">
        <xs:enumeration value="simple"/>
        <xs:enumeration value="extended"/>
        <xs:enumeration value="locator"/>
        <xs:enumeration value="arc"/>
        <xs:enumeration value="resource"/>
        <xs:enumeration value="title"/>
        <xs:enumeration value="none"/>
      </xs:restriction>
    </xs:simpleType>
  </xs:attribute>
  <xs:attribute name="href" type="xs:anyURI"/>
  <xs:attribute name="role" type="xs:anyURI"/>
  <xs:attribute name="title" type="xs:string"/>
  <xs:attribute name="show">
    <xs:simpleType>
      <xs:restriction base="xs:NCName">
        <xs:enumeration value="new"/>
        <xs:enumeration value="replace"/>
        <xs:enumeration value="embed"/>
        <xs:enumeration value="other"/>
        <xs:enumeration value="none"/>
      </xs:restriction>
    </xs:simpleType>
  </xs:attribute>
  <xs:attribute name="actuate">
    <xs:simpleType>
      <xs:restriction base="xs:NCName">
        <xs:enumeration value="onLoad"/>
        <xs:enumeration value="onRequest"/>
        <xs:enumeration value="other"/>
        <xs:enumeration value="none"/>
      </xs:restriction>
    </xs:simpleType>
  </xs:attribute>
</xs:schema>
"""


class _MusicXmlSchemaResolver(etree.Resolver):
    """Resolve the two W3C namespace schemas locally; never enable network I/O."""

    def resolve(self, url: str, public_id: str | None, context: Any) -> Any:
        if url.rstrip("/").endswith("/xml.xsd"):
            return self.resolve_string(
                _XML_NAMESPACE_SCHEMA,
                context,
                base_url="memory://scoreflow/xml.xsd",
            )
        if url.rstrip("/").endswith("/xlink.xsd"):
            return self.resolve_string(
                _XLINK_NAMESPACE_SCHEMA,
                context,
                base_url="memory://scoreflow/xlink.xsd",
            )
        return None


def _check_schema(tree: etree._ElementTree) -> dict[str, Any]:
    result: dict[str, Any] = {
        "checked": False,
        "valid": None,
        "errors": [],
        "schema": "MusicXML 3.1 XSD bundled with Partitura; local W3C namespace imports",
    }
    try:
        xsd_resource = resources.files("partitura").joinpath("assets/musicxml.xsd")
        with resources.as_file(xsd_resource) as xsd_path:
            parser = etree.XMLParser(resolve_entities=False, no_network=True)
            parser.resolvers.add(_MusicXmlSchemaResolver())
            schema_tree = etree.parse(str(xsd_path), parser)
            schema = etree.XMLSchema(schema_tree)
            result["checked"] = True
            result["valid"] = bool(schema.validate(tree))
            if not result["valid"]:
                result["errors"] = [
                    str(entry.message)
                    for entry in list(schema.error_log)[:20]
                ]
    except Exception as exc:
        result["errors"] = [
            f"Schema validation unavailable: {type(exc).__name__}: {exc}"
        ]
    return result


_ACCIDENTAL_ALTER = {
    "flat": -1.0,
    "natural": 0.0,
    "sharp": 1.0,
    "double-flat": -2.0,
    "flat-flat": -2.0,
    "double-sharp": 2.0,
    "sharp-sharp": 2.0,
    "natural-flat": -1.0,
    "natural-sharp": 1.0,
}


def _key_signature_alter(fifths: int, step: str) -> float:
    sharp_order = ("F", "C", "G", "D", "A", "E", "B")
    flat_order = ("B", "E", "A", "D", "G", "C", "F")
    if fifths > 0 and step in sharp_order[: min(fifths, 7)]:
        return 1.0
    if fifths < 0 and step in flat_order[: min(abs(fifths), 7)]:
        return -1.0
    return 0.0


def _validate_accidentals(root: etree._Element) -> list[dict[str, Any]]:
    """Report accidental glyphs that contradict pitch alter or repeat the key signature."""
    issues: list[dict[str, Any]] = []
    for part_index, part in enumerate(
        node for node in root if _local(node) == "part"
    ):
        part_id = part.get("id", str(part_index))
        fifths = 0
        for measure in (node for node in part if _local(node) == "measure"):
            measure_no = measure.get("number", "")
            attributes = _first(measure, "attributes")
            if attributes is not None:
                key = _first(attributes, "key")
                if key is not None:
                    try:
                        fifths = int(_text(_first(key, "fifths"), "0"))
                    except ValueError:
                        fifths = 0
            accidental_state: dict[tuple[str, str], float] = {}
            for note_index, note in enumerate(_children(measure, "note"), 1):
                pitch = _first(note, "pitch")
                if pitch is None:
                    continue
                step = _text(_first(pitch, "step"))
                octave = _text(_first(pitch, "octave"))
                if not step:
                    continue
                try:
                    pitch_alter = float(_text(_first(pitch, "alter"), "0"))
                except ValueError:
                    continue
                accidental_node = _first(note, "accidental")
                key_alter = _key_signature_alter(fifths, step)
                state_key = (step, octave)
                location = {
                    "part": part_id,
                    "measure": measure_no,
                    "note_index": note_index,
                    "pitch": f"{step}{octave}",
                    "key_fifths": fifths,
                    "pitch_alter": pitch_alter,
                }
                if accidental_node is not None:
                    accidental_text = _text(accidental_node).lower()
                    glyph_alter = _ACCIDENTAL_ALTER.get(accidental_text)
                    if glyph_alter is None:
                        issues.append(
                            {
                                "code": "unsupported-accidental-glyph",
                                "severity": "info",
                                **location,
                                "accidental": accidental_text,
                                "message": "Accidental glyph is outside the validator's common alteration map; review visually.",
                            }
                        )
                        continue
                    if abs(glyph_alter - pitch_alter) > 1e-6:
                        issues.append(
                            {
                                "code": "accidental-alter-conflict",
                                "severity": "warning",
                                **location,
                                "accidental": accidental_text,
                                "message": "Displayed accidental does not match the pitch alter in MusicXML.",
                            }
                        )
                    elif (
                        abs(glyph_alter - key_alter) < 1e-6
                        and accidental_node.get("cautionary") != "yes"
                        and accidental_node.get("editorial") != "yes"
                        and accidental_node.get("parentheses") != "yes"
                        and accidental_node.get("bracket") != "yes"
                    ):
                        issues.append(
                            {
                                "code": "redundant-accidental-in-key-signature",
                                "severity": "warning",
                                **location,
                                "accidental": accidental_text,
                                "message": "Accidental repeats the current key signature; verify whether OMR added it unnecessarily. It was not removed.",
                            }
                        )
                    accidental_state[state_key] = pitch_alter
                else:
                    previous_alter = accidental_state.get(state_key, key_alter)
                    if abs(pitch_alter - previous_alter) > 1e-6:
                        issues.append(
                            {
                                "code": "missing-accidental-glyph",
                                "severity": "warning",
                                **location,
                                "expected_alter": previous_alter,
                                "message": "Pitch alter changes without a corresponding accidental glyph in this measure.",
                            }
                        )
                        accidental_state[state_key] = pitch_alter
    return issues


def _validate_ties(root: etree._Element) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    active: Counter[tuple[str, str, tuple[str, str, str]]] = Counter()

    for part_index, part in enumerate(
        node for node in root if _local(node) == "part"
    ):
        part_id = part.get("id", str(part_index))
        active.clear()
        for measure in (node for node in part if _local(node) == "measure"):
            measure_no = measure.get("number", "")
            for note in _children(measure, "note"):
                pitch = _first(note, "pitch")
                if pitch is None:
                    continue
                pitch_key = (
                    _text(_first(pitch, "step")),
                    _text(_first(pitch, "alter"), "0"),
                    _text(_first(pitch, "octave")),
                )
                voice = _text(_first(note, "voice"), "1")
                key = (part_id, voice, pitch_key)
                tie_types = [
                    child.get("type", "")
                    for child in note
                    if _local(child) == "tie"
                ]
                # Notations/tied is the visual counterpart; use it if the
                # playback-level tie element is absent.
                if not tie_types:
                    for notations in _children(note, "notations"):
                        tie_types.extend(
                            child.get("type", "")
                            for child in notations
                            if _local(child) == "tied"
                        )
                if "stop" in tie_types:
                    if active[key] <= 0:
                        issues.append(
                            {
                                "code": "unmatched-tie-stop",
                                "part": part_id,
                                "measure": measure_no,
                                "voice": voice,
                                "pitch": ".".join(pitch_key),
                                "message": "Tie stop has no preceding tie start in the same part/voice.",
                            }
                        )
                    else:
                        active[key] -= 1
                        if active[key] == 0:
                            del active[key]
                if "start" in tie_types:
                    active[key] += 1

        for (active_part, voice, pitch_key), count in active.items():
            if count:
                issues.append(
                    {
                        "code": "unclosed-tie-start",
                        "part": active_part,
                        "measure": "end",
                        "voice": voice,
                        "pitch": ".".join(pitch_key),
                        "count": count,
                        "message": "Tie start has no matching stop before the end of the part.",
                    }
                )
    return issues


def _measure_metrics(root: etree._Element) -> list[dict[str, Any]]:
    """Calculate visible note/rest duration per measure and voice.

    Hidden rests are reported separately: they may be OMR alignment spacers,
    not rests intended by the composer. They are never converted into visible
    rests or used as automatic merge evidence.
    """
    records: list[dict[str, Any]] = []
    for part_index, part in enumerate(
        node for node in root if _local(node) == "part"
    ):
        part_id = part.get("id", str(part_index))
        divisions: float | None = None
        beats, beat_type = 4.0, 4.0
        measures = [node for node in part if _local(node) == "measure"]
        for measure_index, measure in enumerate(measures):
            measure_no = measure.get("number", str(measure_index + 1))
            attributes = _first(measure, "attributes")
            if attributes is not None:
                value = _text(_first(attributes, "divisions"))
                if value:
                    try:
                        divisions = float(value)
                    except ValueError:
                        divisions = None
                time_node = _first(attributes, "time")
                if time_node is not None:
                    try:
                        beats = float(_text(_first(time_node, "beats"), "4"))
                        beat_type = float(_text(_first(time_node, "beat-type"), "4"))
                    except ValueError:
                        pass
            if divisions is None or divisions <= 0 or beat_type <= 0:
                continue

            visible_duration_by_voice: Counter[str] = Counter()
            hidden_rest_by_voice: Counter[str] = Counter()
            visible_pitched_by_voice: Counter[str] = Counter()
            visible_rest_by_voice: Counter[str] = Counter()
            visible_voice_ids: set[str] = set()
            all_voice_ids: set[str] = set()
            hidden_rest_count = 0
            visible_rest_count = 0
            pitched_count = 0
            has_backup = any(_local(node) == "backup" for node in measure)
            has_forward = any(_local(node) == "forward" for node in measure)
            has_left_or_right_barline = any(
                _local(node) == "barline"
                and node.get("location", "right") in {"left", "right"}
                for node in measure
            )

            # For single-voice fragments, the sum of actual visible durations
            # is a reliable measure length. Chord tones share the preceding
            # onset and must not be counted twice.
            for note in _children(measure, "note"):
                if _first(note, "grace") is not None:
                    continue
                duration_text = _text(_first(note, "duration"))
                try:
                    duration = float(duration_text)
                except (TypeError, ValueError):
                    continue
                voice = _text(_first(note, "voice"), "1")
                all_voice_ids.add(voice)
                hidden = note.get("print-object") == "no"
                is_rest = _first(note, "rest") is not None
                is_chord_tone = _first(note, "chord") is not None
                if is_rest and hidden:
                    hidden_rest_count += 1
                    hidden_rest_by_voice[voice] += duration
                    continue
                visible_voice_ids.add(voice)
                if not is_chord_tone:
                    visible_duration_by_voice[voice] += duration
                if is_rest:
                    visible_rest_count += 1
                    visible_rest_by_voice[voice] += duration
                elif _first(note, "pitch") is not None:
                    pitched_count += 1
                    visible_pitched_by_voice[voice] += duration

            expected = beats * 4.0 / beat_type * divisions
            voice_count = len(visible_voice_ids)
            single_voice = voice_count == 1
            only_voice = next(iter(visible_voice_ids), None)
            visible_actual = (
                float(visible_duration_by_voice[only_voice])
                if single_voice and only_voice is not None
                else None
            )
            # Cursor span is useful for multi-voice validation, but not used
            # to auto-merge fragments: backups and hidden spacers can mask a
            # true underfull musical phrase.
            cursor = 0.0
            cursor_max = 0.0
            for node in measure:
                name = _local(node)
                if name in {"note", "forward", "backup"}:
                    if name == "note":
                        if _first(node, "grace") is not None or _first(node, "chord") is not None:
                            continue
                        duration_text = _text(_first(node, "duration"))
                        if not duration_text:
                            continue
                        try:
                            cursor += float(duration_text)
                        except ValueError:
                            continue
                    else:
                        duration_text = _text(_first(node, "duration"))
                        if not duration_text:
                            continue
                        try:
                            amount = float(duration_text)
                        except ValueError:
                            continue
                        cursor += amount if name == "forward" else -amount
                    cursor_max = max(cursor_max, cursor)

            actual = visible_actual if visible_actual is not None else cursor_max
            records.append(
                {
                    "part": part_id,
                    "measure": str(measure_no),
                    "measure_index": measure_index,
                    "expected_divisions": round(expected, 6),
                    "actual_visible_divisions": (
                        round(visible_actual, 6) if visible_actual is not None else None
                    ),
                    "cursor_max_divisions": round(cursor_max, 6),
                    "actual_divisions_for_review": round(actual, 6),
                    "expected_beats": round(expected / divisions, 6),
                    "actual_beats": (
                        round(visible_actual / divisions, 6)
                        if visible_actual is not None else None
                    ),
                    "voice_count": voice_count,
                    "voices": sorted(all_voice_ids),
                    "single_voice": single_voice,
                    "has_backup": has_backup,
                    "has_forward": has_forward,
                    "has_explicit_barline": has_left_or_right_barline,
                    "hidden_rest_count": hidden_rest_count,
                    "hidden_rest_divisions": round(sum(hidden_rest_by_voice.values()), 6),
                    "visible_rest_count": visible_rest_count,
                    "pitched_count": pitched_count,
                    "implicit": measure.get("implicit") == "yes",
                    "underfull": actual < expected - max(1.0, expected * 0.005),
                    "overfull": actual > expected + max(1.0, expected * 0.005),
                }
            )
    return records



def _apply_source_notation_overrides(
    root: etree._Element,
    time_signature: tuple[int, int] | None,
    key_fifths: int | None,
) -> dict[str, Any]:
    """Apply only user-confirmed global source metadata on the first measure."""
    applied = {"time_signature": None, "key_fifths": None}
    if time_signature is None and key_fifths is None:
        return applied
    for part in (node for node in root if _local(node) == "part"):
        measure = next((node for node in part if _local(node) == "measure"), None)
        if measure is None:
            continue
        namespace = etree.QName(measure).namespace
        tag = lambda name: f"{{{namespace}}}{name}" if namespace else name
        attributes = _first(measure, "attributes")
        if attributes is None:
            attributes = etree.Element(tag("attributes"))
            measure.insert(0, attributes)
        if time_signature:
            beats, beat_type = time_signature
            time_node = _first(attributes, "time")
            if time_node is None:
                time_node = etree.SubElement(attributes, tag("time"))
            for name, value in (("beats", beats), ("beat-type", beat_type)):
                node = _first(time_node, name)
                if node is None:
                    node = etree.SubElement(time_node, tag(name))
                node.text = str(int(value))
            applied["time_signature"] = [int(beats), int(beat_type)]
        if key_fifths is not None:
            key_node = _first(attributes, "key")
            if key_node is None:
                key_node = etree.SubElement(attributes, tag("key"))
            fifths = _first(key_node, "fifths")
            if fifths is None:
                fifths = etree.SubElement(key_node, tag("fifths"))
            fifths.text = str(int(key_fifths))
            applied["key_fifths"] = int(key_fifths)
    return applied


def _omr_measure_systems(omr_json_path: str | Path | None) -> list[str] | None:
    """Map flattened OMR measure-region indices to page/system identities."""
    if not omr_json_path:
        return None
    try:
        data = json.loads(Path(omr_json_path).read_text(encoding="utf-8"))
    except Exception:
        return None
    result: list[str] = []
    for page_number, page in enumerate(data.get("pages", []), 1):
        regions = page.get("score", {}).get("measures", [])
        groups: list[list[int]] = []
        for index, region in enumerate(regions):
            top = float(region.get("top", 0))
            average = (
                sum(float(regions[item].get("top", 0)) for item in groups[-1]) / len(groups[-1])
                if groups else 0.0
            )
            if not groups or abs(top - average) > 0.012:
                groups.append([index])
            else:
                groups[-1].append(index)
        by_index = {}
        for system_number, group in enumerate(groups, 1):
            for index in group:
                by_index[index] = f"page{page_number}:system{system_number}"
        result.extend(by_index[index] for index in range(len(regions)))
    return result


def _find_split_measure_candidates(
    records: list[dict[str, Any]],
    section_starts: set[str] | None = None,
    allowed_partial_measures: set[str] | None = None,
    measure_systems: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Find adjacent underfull bars that could be one bar split by OMR.

    This is deliberately conservative. The analyzer reports a candidate but
    does not merge it unless the caller explicitly enables the repair policy.
    A declared section start always blocks merging across that boundary.
    """
    section_starts = section_starts or set()
    allowed_partial_measures = allowed_partial_measures or set()
    candidates: list[dict[str, Any]] = []
    by_part: dict[str, list[dict[str, Any]]] = {}
    for record in records:
        by_part.setdefault(record["part"], []).append(record)

    for part_id, part_records in by_part.items():
        part_records.sort(key=lambda item: item["measure_index"])
        for left, right in zip(part_records, part_records[1:]):
            if left["measure_index"] + 1 != right["measure_index"]:
                continue
            if left["implicit"] or right["implicit"]:
                continue
            if not left["underfull"] or not right["underfull"]:
                continue
            if left["voice_count"] != 1 or right["voice_count"] != 1:
                continue
            if left["voices"] != right["voices"]:
                continue
            if left["actual_visible_divisions"] is None or right["actual_visible_divisions"] is None:
                continue
            expected = left["expected_divisions"]
            if abs(expected - right["expected_divisions"]) > max(1.0, expected * 0.005):
                continue
            combined = left["actual_visible_divisions"] + right["actual_visible_divisions"]
            if abs(combined - expected) > max(1.0, expected * 0.005):
                continue

            right_measure = right["measure"]
            crosses_section = right_measure in section_starts
            touches_intentional_partial = (
                left["measure"] in allowed_partial_measures
                or right_measure in allowed_partial_measures
            )
            hidden_spacers = (
                left["hidden_rest_count"] > 0 or right["hidden_rest_count"] > 0
            )
            left_system = (
                measure_systems[left["measure_index"]]
                if measure_systems is not None and left["measure_index"] < len(measure_systems)
                else None
            )
            right_system = (
                measure_systems[right["measure_index"]]
                if measure_systems is not None and right["measure_index"] < len(measure_systems)
                else None
            )
            same_source_system = left_system is not None and left_system == right_system
            adjacent_source_systems = False
            if left_system and right_system:
                left_match = re.fullmatch(r"page(\d+):system(\d+)", left_system)
                right_match = re.fullmatch(r"page(\d+):system(\d+)", right_system)
                adjacent_source_systems = bool(
                    left_match and right_match
                    and left_match.group(1) == right_match.group(1)
                    and int(right_match.group(2)) == int(left_match.group(2)) + 1
                )
            complex_cursor = (
                left["has_backup"] or right["has_backup"]
                or left["has_forward"] or right["has_forward"]
            )
            explicit_barlines = (
                left["has_explicit_barline"] or right["has_explicit_barline"]
            )
            # OMR split-bar repair is intended for a bar fragmented at a
            # source system break. Adjacent fragments within one system are
            # not merged automatically: they may be two genuine short bars.
            safe_candidate = (
                adjacent_source_systems
                and not (
                    crosses_section or touches_intentional_partial
                    or hidden_spacers or complex_cursor or explicit_barlines
                )
            )
            candidates.append(
                {
                    "part": part_id,
                    "first_measure": left["measure"],
                    "second_measure": right_measure,
                    "first_measure_index": left["measure_index"],
                    "second_measure_index": right["measure_index"],
                    "first_actual_beats": left["actual_beats"],
                    "second_actual_beats": right["actual_beats"],
                    "expected_beats": left["expected_beats"],
                    "combined_beats": round(combined / (expected / left["expected_beats"]), 6)
                        if left["expected_beats"] else None,
                    "crosses_section_boundary": crosses_section,
                    "touches_intentional_partial": touches_intentional_partial,
                    "same_source_system": same_source_system,
                    "adjacent_source_systems": adjacent_source_systems,
                    "first_source_system": left_system,
                    "second_source_system": right_system,
                    "source_system": left_system,
                    "hidden_spacers_present": hidden_spacers,
                    "complex_voice_cursor": complex_cursor,
                    "explicit_barline_present": explicit_barlines,
                    "safe_to_merge": safe_candidate,
                    "status": "safe-candidate" if safe_candidate else "review-only",
                    "message": (
                        "Hai fragment thiếu nhịp ở hai system nguồn liền kề trên cùng trang cộng đúng một ô; đủ điều kiện gộp an toàn."
                        if safe_candidate else
                        (
                            "Không gộp: không chứng minh được hai system nguồn liền kề trên cùng trang."
                            if not same_source_system else
                            "Không gộp: section boundary, intentional partial, hidden spacer, voice cursor hoặc explicit barline."
                        )
                    ),
                }
            )
    return candidates


def _merge_single_voice_measure_pair(
    part: etree._Element,
    first_measure: etree._Element,
    second_measure: etree._Element,
) -> bool:
    """Merge a strictly simple, single-voice pair without inventing rests."""
    for measure in (first_measure, second_measure):
        if any(_local(node) in {"backup", "forward"} for node in measure):
            return False
        if any(
            _local(node) == "barline"
            and node.get("location", "right") in {"left", "right"}
            for node in measure
        ):
            return False
        voices = {
            _text(_first(note, "voice"), "1")
            for note in _children(measure, "note")
            if note.get("print-object") != "no"
            and _first(note, "grace") is None
        }
        if len(voices) != 1:
            return False

    first_attrs = _first(first_measure, "attributes")
    second_attrs = _first(second_measure, "attributes")
    if second_attrs is not None:
        # Only a repeated divisions declaration can be safely discarded.
        second_attr_children = [_local(node) for node in second_attrs]
        if any(name != "divisions" for name in second_attr_children):
            return False
        first_divisions = _text(_first(first_attrs, "divisions")) if first_attrs is not None else ""
        second_divisions = _text(_first(second_attrs, "divisions"))
        if first_divisions and second_divisions and first_divisions != second_divisions:
            return False

    # Preserve a system break from the second fragment inside the combined
    # measure. Verovio can then lay out the same bar across a new system.
    moved_nodes = []
    for node in list(second_measure):
        name = _local(node)
        if name == "attributes":
            continue
        moved_nodes.append(node)
    for node in moved_nodes:
        second_measure.remove(node)
        first_measure.append(node)

    parent = second_measure.getparent()
    if parent is None:
        return False
    parent.remove(second_measure)
    return True


def _validate_measure_cursors(
    root: etree._Element,
    allowed_partial_measures: set[str] | None = None,
    section_start_measures: set[str] | None = None,
    measure_systems: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Validate measure lengths; never fill incomplete measures with rests."""
    allowed_partial_measures = allowed_partial_measures or set()
    section_start_measures = section_start_measures or set()
    records = _measure_metrics(root)
    issues: list[dict[str, Any]] = []
    partials: list[dict[str, Any]] = []

    for record in records:
        measure_no = record["measure"]
        if record["underfull"]:
            if measure_no in allowed_partial_measures or record.get("implicit", False):
                record["intentional_partial"] = True
                record["implicit_from_musicxml"] = bool(record.get("implicit", False))
                partials.append(record)
                issues.append(
                    {
                        "code": "intentional-partial-measure",
                        "severity": "info",
                        **record,
                        "message": (
                            "Ô nhịp implicit đã được đánh dấu trong MusicXML hoặc được người dùng cho phép; giữ nguyên, không chèn nốt lặng."
                        ),
                    }
                )
            else:
                issues.append(
                    {
                        "code": "underfull-measure",
                        "severity": "warning",
                        **record,
                        "message": (
                            "Ô nhịp thiếu trường độ. So sánh ô kế tiếp để kiểm tra có phải một ô bị tách qua khuông; "
                            "không tự chèn nốt lặng."
                        ),
                    }
                )
        elif record["overfull"]:
            issues.append(
                {
                    "code": "overfull-measure",
                    "severity": "warning",
                    **record,
                    "message": "Ô nhịp vượt quá thời lượng theo time signature; kiểm tra nhịp nguồn và segmentation.",
                }
            )

    candidates = _find_split_measure_candidates(
        records,
        section_starts=section_start_measures,
        allowed_partial_measures=allowed_partial_measures,
        measure_systems=measure_systems,
    )
    for candidate in candidates:
        if candidate["crosses_section_boundary"]:
            issues.append(
                {
                    "code": "section-boundary-partial-pair",
                    "severity": "info",
                    **candidate,
                }
            )
        else:
            issues.append(
                {
                    "code": "possible-split-measure-pair",
                    "severity": "warning",
                    **candidate,
                }
            )
    return issues, partials, candidates


def _optional_parser_checks(xml_bytes: bytes, suffix: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        "partitura": {"available": False, "parsed": None, "parts": None, "pitched_events": None, "error": None},
        "music21": {"available": False, "parsed": None, "events": None, "error": None},
    }
    with tempfile.NamedTemporaryFile(suffix=suffix or ".musicxml") as handle:
        handle.write(xml_bytes)
        handle.flush()
        try:
            import partitura

            result["partitura"]["available"] = True
            score = partitura.load_score(handle.name)
            parts = getattr(score, "parts", [])
            pitched = 0
            for part in parts:
                try:
                    pitched += len(part.note_array())
                except Exception:
                    pass
            result["partitura"].update(
                {"parsed": True, "parts": len(parts), "pitched_events": pitched}
            )
        except Exception as exc:
            result["partitura"]["error"] = f"{type(exc).__name__}: {exc}"
        try:
            from music21 import converter

            result["music21"]["available"] = True
            score21 = converter.parse(handle.name, format="musicxml")
            events = list(score21.recurse().notesAndRests)
            result["music21"].update({"parsed": True, "events": len(events)})
        except Exception as exc:
            result["music21"]["error"] = f"{type(exc).__name__}: {exc}"
    return result


def validate_and_repair_musicxml(
    source_path: str | Path,
    output_path: str | Path,
    report_path: str | Path | None = None,
    *,
    allowed_partial_measures: list[str | int] | None = None,
    section_start_measures: list[str | int] | None = None,
    auto_merge_split_measures: bool = False,
    omr_json_path: str | Path | None = None,
    time_signature_override: tuple[int, int] | None = None,
    key_fifths_override: int | None = None,
) -> dict[str, Any]:
    """Validate MusicXML and apply only exact, visual note-type repairs.

    All pitch and duration values are preserved byte-for-byte at the XML text
    level. A missing or unsupported <type> (and its <dot> children) is repaired
    only when the existing duration, divisions and tuplet ratio map exactly to
    a conventional written note value. Unrepresentable values remain REVIEW.
    """
    source = Path(source_path)
    output = Path(output_path)
    xml_bytes, source_member = _safe_xml_bytes(source)
    tree = _parse_xml(xml_bytes)
    root = tree.getroot()
    root_name = _local(root)
    if root_name != "score-partwise":
        raise ValueError(
            f"Unsupported MusicXML root element: {root_name}. "
            "V2.1 currently validates score-partwise documents only; score-timewise is rejected rather than silently skipped."
        )

    source_overrides = _apply_source_notation_overrides(
        root,
        time_signature_override,
        key_fifths_override,
    )
    original_hash = _event_signature(root)
    allowed_partial_set = {str(value).strip() for value in (allowed_partial_measures or []) if str(value).strip()}
    section_start_set = {str(value).strip() for value in (section_start_measures or []) if str(value).strip()}
    # A section's first bar and the previous section's last bar may both be
    # incomplete. Protect both sides of every declared section boundary.
    for section_start in list(section_start_set):
        if section_start.isdigit():
            allowed_partial_set.add(section_start)
            if int(section_start) > 1:
                allowed_partial_set.add(str(int(section_start) - 1))
    split_merges: list[dict[str, Any]] = []
    measure_systems = _omr_measure_systems(omr_json_path)
    merged_source_indices: list[int] = []
    if measure_systems is not None:
        initial_count = sum(
            1 for part in root if _local(part) == "part"
            for measure in part if _local(measure) == "measure"
        )
        if len(measure_systems) != initial_count:
            # Never infer an index relationship when OMR regions and XML bars
            # disagree. Keep the candidate in REVIEW; do not auto-merge.
            measure_systems = None

    # Optionally merge only exact, adjacent, single-voice fragments. Section
    # starts and intentional partial bars are never merged. No rest is inserted.
    if auto_merge_split_measures:
        initial_records = _measure_metrics(root)
        initial_candidates = _find_split_measure_candidates(
            initial_records,
            section_starts=section_start_set,
            allowed_partial_measures=allowed_partial_set,
            measure_systems=measure_systems,
        )
        part_lookup = {
            part.get("id", str(index)): part
            for index, part in enumerate(node for node in root if _local(node) == "part")
        }
        for candidate in initial_candidates:
            if not candidate.get("safe_to_merge"):
                continue
            part = part_lookup.get(candidate["part"])
            if part is None:
                continue
            measures = [node for node in part if _local(node) == "measure"]
            first = next((m for m in measures if m.get("number") == candidate["first_measure"]), None)
            second = next((m for m in measures if m.get("number") == candidate["second_measure"]), None)
            if first is not None and second is not None and _merge_single_voice_measure_pair(part, first, second):
                merged_source_indices.append(int(candidate["second_measure_index"]))
                split_merges.append({
                    "code": "merged-split-measure",
                    "part": candidate["part"],
                    "first_measure": candidate["first_measure"],
                    "second_measure": candidate["second_measure"],
                    "source_system": candidate.get("source_system"),
                    "combined_beats": candidate["combined_beats"],
                    "rest_inserted": False,
                    "message": "Merged two adjacent exact-duration fragments across neighboring source systems on the same page; no rests or note events were added.",
                })
        # Update source-system indices and declared section measure numbers
        # after removed right-hand fragments; otherwise later boundaries drift.
        for removed_index in sorted(set(merged_source_indices), reverse=True):
            if measure_systems is not None and removed_index < len(measure_systems):
                measure_systems.pop(removed_index)
        for removed_measure in sorted(
            {int(item["second_measure"]) for item in split_merges},
            reverse=True,
        ):
            allowed_partial_set = {
                str(int(value) - 1 if int(value) > removed_measure else int(value))
                for value in allowed_partial_set
            }
            section_start_set = {
                str(int(value) - 1 if int(value) > removed_measure else int(value))
                for value in section_start_set
            }

        # Re-number consecutive numeric measures after any merges.
        for part in (node for node in root if _local(node) == "part"):
            measures = [node for node in part if _local(node) == "measure"]
            if all((m.get("number") or "").isdigit() for m in measures):
                for number, measure in enumerate(measures, 1):
                    measure.set("number", str(number))

    summary: dict[str, Any] = {
        "parts": 0,
        "measures": 0,
        "note_events": 0,
        "pitched_events": 0,
        "rests": 0,
        "lyric_elements": 0,
        "lyric_text_count": 0,
        "notes_missing_type": 0,
        "hidden_rests_missing_type": 0,
        "unknown_note_types": 0,
        "unknown_note_types_repaired": 0,
        "unrepresentable_unknown_note_types": 0,
        "duration_type_mismatches": 0,
        "safe_repairs": 0,
        "unrepresentable_missing_type": 0,
        "tie_issues": 0,
        "measure_cursor_issues": 0,
        "accidental_issues": 0,
    }
    warnings: list[dict[str, Any]] = []
    repairs: list[dict[str, Any]] = []
    summary["split_measure_merges"] = len(split_merges)
    summary["intentional_partial_measures"] = 0
    summary["hidden_rest_count"] = 0
    summary["visible_rest_count"] = 0
    summary["spurious_accidental_suspects"] = 0

    parts = [node for node in root if _local(node) == "part"]
    summary["parts"] = len(parts)

    for part_index, part in enumerate(parts):
        part_id = part.get("id", str(part_index))
        divisions: float | None = None
        for measure in (node for node in part if _local(node) == "measure"):
            summary["measures"] += 1
            measure_no = measure.get("number", "")
            attributes = _first(measure, "attributes")
            if attributes is not None:
                value = _text(_first(attributes, "divisions"))
                if value:
                    try:
                        divisions = float(value)
                    except ValueError:
                        divisions = None

            for note_index, note in enumerate(_children(measure, "note"), 1):
                summary["note_events"] += 1
                is_rest = _first(note, "rest") is not None
                is_grace = _first(note, "grace") is not None
                hidden = note.get("print-object") == "no"
                if is_rest:
                    summary["rests"] += 1
                    if hidden:
                        summary["hidden_rest_count"] += 1
                    else:
                        summary["visible_rest_count"] += 1
                elif _first(note, "pitch") is not None:
                    summary["pitched_events"] += 1
                lyric_nodes = _children(note, "lyric")
                summary["lyric_elements"] += len(lyric_nodes)
                summary["lyric_text_count"] += sum(
                    1
                    for lyric in lyric_nodes
                    if _text(_first(lyric, "text"))
                )

                duration_node = _first(note, "duration")
                duration_text = _text(duration_node)
                note_type = _text(_first(note, "type"))
                dots = len(_children(note, "dot"))
                location = {
                    "part": part_id,
                    "measure": measure_no,
                    "note_index": note_index,
                    "voice": _text(_first(note, "voice"), "1"),
                }

                if is_grace:
                    continue
                if not duration_text:
                    warnings.append(
                        {
                            "code": "missing-duration",
                            "severity": "error",
                            **location,
                            "message": "Non-grace note/rest has no <duration>.",
                        }
                    )
                    continue
                try:
                    duration = float(duration_text)
                except ValueError:
                    warnings.append(
                        {
                            "code": "invalid-duration",
                            "severity": "error",
                            **location,
                            "value": duration_text,
                            "message": "Duration is not numeric.",
                        }
                    )
                    continue
                if duration <= 0:
                    warnings.append(
                        {
                            "code": "nonpositive-duration",
                            "severity": "error",
                            **location,
                            "value": duration_text,
                            "message": "Duration must be greater than zero.",
                        }
                    )
                    continue

                if not note_type:
                    summary["notes_missing_type"] += 1
                    if hidden and is_rest:
                        summary["hidden_rests_missing_type"] += 1

                    if divisions is None or divisions <= 0:
                        candidate = None
                    else:
                        time_mod = _first(note, "time-modification")
                        actual = int(_text(_first(time_mod, "actual-notes"), "1")) if time_mod is not None else 1
                        normal = int(_text(_first(time_mod, "normal-notes"), "1")) if time_mod is not None else 1
                        candidate = _type_candidate(duration / divisions, actual, normal)

                    if candidate is not None:
                        inferred_type, inferred_dots = candidate
                        type_node = _new_child(note, "type", inferred_type)
                        _insert_in_musicxml_order(note, type_node)
                        for _ in range(inferred_dots):
                            dot_node = etree.Element(
                                f"{{{etree.QName(note).namespace}}}dot"
                                if etree.QName(note).namespace else "dot"
                            )
                            _insert_in_musicxml_order(note, dot_node)
                        summary["safe_repairs"] += 1
                        repairs.append(
                            {
                                "code": (
                                    "inferred-hidden-rest-type"
                                    if hidden and is_rest else "inferred-note-type"
                                ),
                                **location,
                                "type": inferred_type,
                                "dots": inferred_dots,
                                "duration_preserved": duration_text,
                                "hidden_rest_preserved": bool(hidden and is_rest),
                            }
                        )
                    else:
                        summary["unrepresentable_missing_type"] += 1
                        warnings.append(
                            {
                                "code": (
                                    "hidden-rest-missing-type-not-safely-inferable"
                                    if hidden and is_rest
                                    else "missing-type-not-safely-inferable"
                                ),
                                "severity": "warning",
                                **location,
                                "duration": duration_text,
                                "message": (
                                    "Hidden rest is retained as a timing spacer, but Verovio "
                                    "requires a conventional visual duration. No exact note "
                                    "type can be inferred from the existing duration/divisions; "
                                    "no musical timing or event was changed."
                                    if hidden and is_rest else
                                    "No exact conventional note value matches the existing duration; no automatic change was made."
                                ),
                            }
                        )
                    continue

                if note_type not in _NOTE_TYPE_QUARTERS:
                    summary["unknown_note_types"] += 1
                    time_mod = _first(note, "time-modification")
                    actual = (
                        int(_text(_first(time_mod, "actual-notes"), "1"))
                        if time_mod is not None else 1
                    )
                    normal = (
                        int(_text(_first(time_mod, "normal-notes"), "1"))
                        if time_mod is not None else 1
                    )
                    candidate = (
                        _type_candidate(duration / divisions, actual, normal)
                        if divisions is not None and divisions > 0
                        else None
                    )
                    if candidate is not None:
                        inferred_type, inferred_dots = candidate
                        type_node = _first(note, "type")
                        original_type = note_type
                        if type_node is None:
                            type_node = _new_child(note, "type", inferred_type)
                            _insert_in_musicxml_order(note, type_node)
                        else:
                            type_node.text = inferred_type

                        # Dots are visual duration metadata. Reconcile their
                        # count with the exact duration-derived value while
                        # retaining existing print/placement attributes on
                        # reused dot elements.
                        dot_nodes = _children(note, "dot")
                        while len(dot_nodes) > inferred_dots:
                            note.remove(dot_nodes.pop())
                        while len(dot_nodes) < inferred_dots:
                            dot_node = _new_child(note, "dot", "")
                            _insert_in_musicxml_order(note, dot_node)
                            dot_nodes.append(dot_node)

                        note_type = inferred_type
                        dots = inferred_dots
                        summary["unknown_note_types_repaired"] += 1
                        summary["safe_repairs"] += 1
                        repairs.append(
                            {
                                "code": "repaired-unknown-note-type-from-duration",
                                **location,
                                "original_type": original_type,
                                "type": inferred_type,
                                "dots": inferred_dots,
                                "duration_preserved": duration_text,
                                "basis": "exact_duration_divisions_and_time_modification",
                            }
                        )
                    else:
                        summary["unrepresentable_unknown_note_types"] += 1
                        warnings.append(
                            {
                                "code": "unknown-note-type",
                                "severity": "error",
                                **location,
                                "value": note_type,
                                "duration": duration_text,
                                "divisions": divisions,
                                "message": (
                                    "Unsupported MusicXML note type and no exact conventional "
                                    "note value can be derived from the existing duration. "
                                    "The type and duration were left unchanged."
                                ),
                            }
                        )
                        continue
                if divisions and divisions > 0:
                    time_mod = _first(note, "time-modification")
                    actual = int(_text(_first(time_mod, "actual-notes"), "1")) if time_mod is not None else 1
                    normal = int(_text(_first(time_mod, "normal-notes"), "1")) if time_mod is not None else 1
                    ratio = (normal / actual) if actual > 0 else 1.0
                    dot_factor = 2.0 - (1.0 / (2**dots)) if dots else 1.0
                    expected_ql = _NOTE_TYPE_QUARTERS[note_type] * dot_factor * ratio
                    actual_ql = duration / divisions
                    if abs(actual_ql - expected_ql) > max(0.002, expected_ql * 0.02):
                        summary["duration_type_mismatches"] += 1
                        warnings.append(
                            {
                                "code": "duration-type-mismatch",
                                "severity": "warning",
                                **location,
                                "duration_divisions": duration_text,
                                "divisions": divisions,
                                "note_type": note_type,
                                "dots": dots,
                                "actual_quarter_length": round(actual_ql, 6),
                                "expected_quarter_length": round(expected_ql, 6),
                                "message": "The printed note type does not agree with the exact MusicXML duration; duration was not changed.",
                            }
                        )

    # Mark only genuinely underfull, explicitly allowed boundary bars as
    # implicit. A full measure must never be reclassified just because it is
    # listed in a section boundary configuration.
    underfull_keys = {
        (record["part"], str(record["measure"]))
        for record in _measure_metrics(root)
        if record["underfull"]
    }
    for part_index, part in enumerate(node for node in root if _local(node) == "part"):
        part_id = part.get("id", str(part_index))
        for measure in (node for node in part if _local(node) == "measure"):
            measure_no = str(measure.get("number", ""))
            if measure_no in allowed_partial_set and (part_id, measure_no) in underfull_keys:
                measure.set("implicit", "yes")
                measure.set("non-controlling", "yes")

    accidental_issues = _validate_accidentals(root)
    summary["accidental_issues"] = len(accidental_issues)
    summary["spurious_accidental_suspects"] = sum(
        1 for issue in accidental_issues
        if issue.get("code") == "redundant-accidental-in-key-signature"
    )
    for issue in accidental_issues:
        warnings.append(issue)

    tie_issues = _validate_ties(root)
    summary["tie_issues"] = len(tie_issues)
    for issue in tie_issues:
        warnings.append({"severity": "warning", **issue})

    cursor_issues, partial_records, split_candidates = _validate_measure_cursors(
        root,
        allowed_partial_measures=allowed_partial_set,
        section_start_measures=section_start_set,
        measure_systems=measure_systems,
    )
    summary["measure_cursor_issues"] = sum(
        1 for issue in cursor_issues if issue.get("severity") != "info"
    )
    summary["intentional_partial_measures"] = len(partial_records)
    summary["split_measure_candidates"] = len(split_candidates)
    summary["split_measure_merges"] = len(split_merges)
    for issue in cursor_issues:
        warnings.append(issue if "severity" in issue else {"severity": "warning", **issue})
    for merge in split_merges:
        repairs.append(merge)

    # Keep the XML payload intact apart from documented safe visual repairs.
    repaired_bytes = etree.tostring(
        tree,
        encoding="UTF-8",
        xml_declaration=True,
        pretty_print=False,
    )
    repaired_tree = _parse_xml(repaired_bytes)
    repaired_hash = _event_signature(repaired_tree.getroot())
    summary["core_music_hash_preserved"] = original_hash == repaired_hash

    schema = _check_schema(repaired_tree)
    parser_checks = _optional_parser_checks(repaired_bytes, ".musicxml")

    if schema.get("checked") and schema.get("valid") is False:
        for message in schema.get("errors", []):
            warnings.append(
                {
                    "code": "musicxml-xsd-validation",
                    "severity": "error",
                    "message": message,
                }
            )
    elif not schema.get("checked"):
        warnings.append(
            {
                "code": "musicxml-xsd-unavailable",
                "severity": "warning",
                "message": "MusicXML XSD validation could not run; inspect schema_validation.errors.",
            }
        )

    for parser_name, parser_result in parser_checks.items():
        if parser_result.get("available") and parser_result.get("parsed") is False:
            warnings.append(
                {
                    "code": f"{parser_name}-parse-failed",
                    "severity": "error",
                    "message": parser_result.get("error") or f"{parser_name} could not parse the MusicXML.",
                }
            )
        elif not parser_result.get("available"):
            warnings.append(
                {
                    "code": f"{parser_name}-unavailable",
                    "severity": "warning",
                    "message": f"{parser_name} is not installed; independent cross-check was skipped.",
                }
            )

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(repaired_bytes)

    error_count = sum(1 for item in warnings if item.get("severity") == "error")
    warning_count = sum(1 for item in warnings if item.get("severity") == "warning")
    info_count = sum(1 for item in warnings if item.get("severity") == "info")
    schema_ok = schema.get("checked") is True and schema.get("valid") is True
    parsers_ok = all(
        result.get("available") is True and result.get("parsed") is True
        for result in parser_checks.values()
    )
    status_ok = (
        error_count == 0
        and warning_count == 0
        and summary["core_music_hash_preserved"]
        and schema_ok
        and parsers_ok
    )
    report: dict[str, Any] = {
        "engine": "ScoreFlow MusicXML QA",
        "engine_version": "2.1.0",
        "source_file": source.name,
        "source_member": source_member,
        "output_file": output.name,
        "summary": summary,
        "source_notation_overrides": source_overrides,
        "timing_analysis": {
            "allowed_partial_measures": sorted(allowed_partial_set),
            "section_start_measures": sorted(section_start_set),
            "partial_measures": partial_records,
            "split_measure_candidates": split_candidates,
            "split_measure_merges": split_merges,
            "source_omr_system_map_available": bool(omr_json_path and measure_systems is not None),
            "policy": "No rests are ever inserted to fill an incomplete measure. Split-measure auto-merge is opt-in and defaults off; use explicit manual pairs for deliberate repairs.",
        },
        "schema_validation": schema,
        "independent_parsers": parser_checks,
        "status": "PASS" if status_ok else "REVIEW",
        "counts": {
            "errors": error_count,
            "warnings": warning_count,
            "information": info_count,
        },
        "repairs": repairs,
        "warnings": warnings,
        "principles": [
            "No note or rest is inserted to fill an incomplete measure.",
            "Pitch, duration, voice, ties and lyrics are never automatically changed.",
            "No rests are inserted to fill an underfull measure.",
            "Adjacent fragments are merged only when one-voice durations add exactly to a bar and no section boundary/hidden spacer/backup/explicit barline blocks the operation.",
            "Intentional section-boundary partial measures are marked implicit and never merged across that boundary.",
            "A missing or unsupported visual note type is repaired only when an exact conventional value is derivable from the existing duration and tuplet ratio.",
            "Pitch, duration and performed timing remain unchanged during note-type repairs; unrepresentable values are reported for human review, not rounded.",
            "Schema/parser warnings do not silently modify musical content.",
        ],
    }
    if report_path:
        report_file = Path(report_path)
        report_file.parent.mkdir(parents=True, exist_ok=True)
        report_file.write_text(
            json.dumps(report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return report
