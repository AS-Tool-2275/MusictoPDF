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
    return etree.QName(element).localname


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
                        part_id, measure_no, pitch_value, rest is not None, duration,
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
        import xmlschema

        xsd_resource = resources.files("partitura").joinpath("assets/musicxml.xsd")
        with tempfile.TemporaryDirectory(prefix="scoreflow_xsd_") as temp_dir:
            local_dir = Path(temp_dir)
            xml_schema_path = local_dir / "xml.xsd"
            xlink_schema_path = local_dir / "xlink.xsd"
            xml_schema_path.write_text(_XML_NAMESPACE_SCHEMA, encoding="utf-8")
            xlink_schema_path.write_text(_XLINK_NAMESPACE_SCHEMA, encoding="utf-8")

            with resources.as_file(xsd_resource) as xsd_path:
                schema = xmlschema.XMLSchema(
                    str(xsd_path),
                    locations={
                        "http://www.w3.org/XML/1998/namespace": str(xml_schema_path),
                        "http://www.w3.org/1999/xlink": str(xlink_schema_path),
                    },
                    allow="local",
                    defuse="always",
                )
                result["checked"] = True
                result["valid"] = bool(schema.is_valid(tree.getroot()))
                if not result["valid"]:
                    result["errors"] = [
                        str(error)
                        for _, error in zip(range(20), schema.iter_errors(tree.getroot()))
                    ]
    except Exception as exc:
        result["errors"] = [
            f"Schema validation unavailable: {type(exc).__name__}: {exc}"
        ]
    return result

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


def _validate_measure_cursors(root: etree._Element) -> list[dict[str, Any]]:
    """Check measure cursor overflow against the current time signature."""
    issues: list[dict[str, Any]] = []
    for part_index, part in enumerate(
        node for node in root if _local(node) == "part"
    ):
        part_id = part.get("id", str(part_index))
        divisions: float | None = None
        beats, beat_type = 4.0, 4.0
        for measure in (node for node in part if _local(node) == "measure"):
            measure_no = measure.get("number", "")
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
                        beat_type = float(
                            _text(_first(time_node, "beat-type"), "4")
                        )
                    except ValueError:
                        pass
            if divisions is None or divisions <= 0:
                continue
            cursor = 0.0
            maximum = 0.0
            for node in measure:
                name = _local(node)
                if name == "note":
                    if _first(node, "grace") is not None or _first(node, "chord") is not None:
                        continue
                    duration = _text(_first(node, "duration"))
                    if duration:
                        try:
                            cursor += float(duration)
                            maximum = max(maximum, cursor)
                        except ValueError:
                            pass
                elif name in {"backup", "forward"}:
                    duration = _text(_first(node, "duration"))
                    if duration:
                        try:
                            amount = float(duration)
                            cursor += amount if name == "forward" else -amount
                            if cursor < -1e-6:
                                issues.append(
                                    {
                                        "code": "negative-measure-cursor",
                                        "part": part_id,
                                        "measure": measure_no,
                                        "message": "MusicXML backup moves the cursor before the start of the measure.",
                                    }
                                )
                                cursor = 0.0
                            maximum = max(maximum, cursor)
                        except ValueError:
                            pass
            if measure.get("implicit") == "yes" or beat_type <= 0:
                continue
            expected = beats * 4.0 / beat_type * divisions
            if abs(maximum - expected) > max(1.0, expected * 0.005):
                issues.append(
                    {
                        "code": "measure-cursor-mismatch",
                        "part": part_id,
                        "measure": measure_no,
                        "cursor_divisions": round(maximum, 4),
                        "expected_divisions": round(expected, 4),
                        "message": "The furthest measure cursor does not match the time signature.",
                    }
                )
    return issues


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
) -> dict[str, Any]:
    """Validate MusicXML and apply only safe, visual note-type repairs.

    All pitch and duration values are preserved byte-for-byte at the XML text
    level. Repairs are limited to adding a missing <type> and its <dot>
    children when the existing duration is an exact conventional value.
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

    original_hash = _event_signature(root)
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
        "duration_type_mismatches": 0,
        "safe_repairs": 0,
        "unrepresentable_missing_type": 0,
        "tie_issues": 0,
        "measure_cursor_issues": 0,
    }
    warnings: list[dict[str, Any]] = []
    repairs: list[dict[str, Any]] = []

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
                        warnings.append(
                            {
                                "code": "hidden-rest-missing-type",
                                "severity": "info",
                                **location,
                                "duration": duration_text,
                                "message": "Invisible rest is used as a timing spacer; retained unchanged.",
                            }
                        )
                        continue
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
                                "code": "inferred-note-type",
                                **location,
                                "type": inferred_type,
                                "dots": inferred_dots,
                                "duration_preserved": duration_text,
                            }
                        )
                    else:
                        summary["unrepresentable_missing_type"] += 1
                        warnings.append(
                            {
                                "code": "missing-type-not-safely-inferable",
                                "severity": "warning",
                                **location,
                                "duration": duration_text,
                                "message": "No exact conventional note value matches the existing duration; no automatic change was made.",
                            }
                        )
                    continue

                if note_type not in _NOTE_TYPE_QUARTERS:
                    warnings.append(
                        {
                            "code": "unknown-note-type",
                            "severity": "error",
                            **location,
                            "value": note_type,
                            "message": "Unsupported MusicXML note type.",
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

    tie_issues = _validate_ties(root)
    summary["tie_issues"] = len(tie_issues)
    for issue in tie_issues:
        warnings.append({"severity": "warning", **issue})

    cursor_issues = _validate_measure_cursors(root)
    summary["measure_cursor_issues"] = len(cursor_issues)
    for issue in cursor_issues:
        warnings.append({"severity": "warning", **issue})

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
            "Pitch, duration, voice, ties and lyrics are never automatically changed.",
            "Only a missing visual note type is added when an exact conventional value is derivable from the existing duration.",
            "Unrepresentable durations are reported for human review, not rounded.",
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
