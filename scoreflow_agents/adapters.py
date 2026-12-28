"""Runtime adapters connecting ScoreFlow DAG stages to existing processing modules.

The adapters are deliberately UI-independent. They receive paths/settings through
AgentContext and return JSON-safe artifact manifests. OMR is injected because the
current source-notation wrapper lives in the Streamlit layer.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Callable, Mapping

from .contracts import AgentContext


def _xml_local_name(node: Any) -> str:
    """Return a local XML name without failing on comments or processing instructions."""
    tag = getattr(node, "tag", None)
    if isinstance(tag, str):
        return tag.rsplit("}", 1)[-1]
    node_type = type(node).__name__
    if node_type == "_Comment":
        return "#comment"
    if node_type == "_ProcessingInstruction":
        return "#processing-instruction"
    return "#non-element"


_REPORT_NAME = {
    "source_metadata": "source_metadata.json",
    "source_preprocess": "source_preprocess.json",
    "omr": "omr.json",
    "lyrics_ocr": "lyrics_ocr.json",
    "omr_rest_reconciliation": "omr_rest_reconciliation.json",
    "section_lyric_normalization": "section_lyric_normalization.json",
    "source_metadata_apply": "source_metadata_apply.json",
    "chord_ocr": "chord_ocr.json",
    "typography_resolution": "typography_resolution.json",
    "layout": "layout.json",
    "musicxml_qa": "musicxml_qa.json",
    "musicxml_theory_qa": "musicxml_theory_qa.json",
    "musicxml_integrity_qa": "musicxml_integrity_qa.json",
    "render_pdf": "render_pdf.json",
    "pdf_visual_qa": "pdf_visual_qa.json",
    "independent_validator": "independent_validator.json",
    "knowledge_research": "knowledge_research.json",
    "knowledge_curator": "knowledge_curator.json",
}


def _config(context: AgentContext) -> dict[str, Any]:
    value = context.inputs.get("scoreflow")
    if not isinstance(value, Mapping):
        raise ValueError("AgentContext.inputs['scoreflow'] must be a mapping.")
    cfg = dict(value)
    from .knowledge import default_knowledge_store_path, load_verified_knowledge
    store_path = cfg.get("knowledge_store_path") or default_knowledge_store_path()
    cfg["knowledge_store_path"] = str(store_path)
    try:
        cfg["verified_knowledge"] = load_verified_knowledge(store_path)
        cfg["knowledge_context_state"] = "LOADED"
    except Exception as exc:
        # A damaged knowledge store must be visible but must not alter score content.
        cfg["verified_knowledge"] = []
        cfg["knowledge_context_state"] = "ERROR"
        cfg["knowledge_context_error"] = f"{type(exc).__name__}: {exc}"
    return cfg


def _workdir(config: Mapping[str, Any]) -> Path:
    raw = config.get("workdir")
    if not raw:
        raise ValueError("scoreflow.workdir is required.")
    path = Path(str(raw)).expanduser().resolve()
    path.mkdir(parents=True, exist_ok=True)
    return path


def _sources(config: Mapping[str, Any]) -> list[Path]:
    raw = config.get("source_paths")
    if isinstance(raw, (str, Path)):
        raw = [raw]
    if not raw:
        raise ValueError("scoreflow.source_paths must contain at least one input file.")
    paths = [Path(str(item)).expanduser().resolve() for item in raw]
    missing = [str(path) for path in paths if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Input source file(s) do not exist: {missing}")
    return paths


def _is_musicxml(config: Mapping[str, Any], sources: list[Path]) -> bool:
    suffix = sources[0].suffix.casefold()
    if suffix == ".mxl":
        raise ValueError(
            "Compressed .mxl input must be unpacked to score-partwise MusicXML "
            "before this adapter pipeline; refusing to pass a ZIP container to XML stages."
        )
    explicit = config.get("input_kind")
    if explicit:
        return str(explicit).casefold() in {"musicxml", "xml"}
    return suffix in {".musicxml", ".xml"}


def _status(report: Any, default: str = "REVIEW") -> str:
    if isinstance(report, Mapping):
        return str(report.get("status", default)).upper()
    return default


def _write_json(path: Path, payload: Mapping[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    temporary.replace(path)
    return str(path)


def _manifest(stage: str, *, status: str = "PASS", report: Any = None,
              artifacts: Mapping[str, Any] | None = None,
              warnings: list[str] | None = None) -> dict[str, Any]:
    return {
        "stage": stage,
        "status": status,
        "report": report if isinstance(report, (dict, list, str, int, float, bool)) or report is None else str(report),
        "artifacts": dict(artifacts or {}),
        "warnings": list(warnings or []),
    }


def _dep(context: AgentContext, task: str) -> dict[str, Any]:
    value = context.dependencies.get(task)
    if not isinstance(value, Mapping):
        raise ValueError(f"Dependency {task!r} did not return an artifact manifest.")
    if str(value.get("status", "")).upper() in {"FAIL", "BLOCKED"}:
        raise RuntimeError(f"Dependency {task!r} did not pass.")
    return dict(value)


def _qa_gate_states(
    dependencies: Mapping[str, Any],
    stage_names: tuple[str, ...] = (
        "omr_rest_reconciliation",
        "lyrics_ocr",
        "section_lyric_normalization",
        "source_metadata_apply",
        "chord_ocr",
        "typography_resolution",
        "layout",
        "musicxml_qa",
        "musicxml_theory_qa",
        "musicxml_integrity_qa",
        "render_pdf",
        "pdf_visual_qa",
    ),
) -> tuple[list[str], list[str]]:
    """Return failed and review QA stages, ignoring explicitly skipped stages."""
    failed: list[str] = []
    review: list[str] = []
    for name in stage_names:
        manifest = dependencies.get(name)
        if not isinstance(manifest, Mapping):
            continue
        stage_status = str(manifest.get("status", "")).upper()
        report = manifest.get("report")
        report_status = (
            str(report.get("status", "")).upper()
            if isinstance(report, Mapping) else ""
        )
        statuses = {value for value in (stage_status, report_status) if value}
        if "FAIL" in statuses or "BLOCKED" in statuses:
            failed.append(name)
        elif "REVIEW" in statuses:
            review.append(name)
        # PASS and SKIPPED are not blockers. Optional stages are allowed to skip.

    return failed, review


def _artifact(manifest: Mapping[str, Any], key: str) -> Path:
    value = manifest.get("artifacts", {}).get(key)
    if not value:
        raise ValueError(f"Required artifact {key!r} is missing.")
    path = Path(str(value))
    if not path.is_file():
        raise FileNotFoundError(f"Required artifact {key!r} does not exist: {path}")
    return path



def _musicxml_integrity_report(source_path: str | Path, candidate_path: str | Path, *,
    allow_partial_measure_flags: list[str] | tuple[str, ...] = ()) -> dict[str, Any]:
    """Compare musical structure; only duration-derived note type/dot markup may differ."""
    import copy
    import hashlib
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    allowed = {str(v).strip() for v in allow_partial_measure_flags if str(v).strip()}
    flag_names = {"implicit", "non-controlling"}

    def canonical(node: Any) -> str:
        return etree.tostring(node, method="c14n", exclusive=True, with_comments=False).decode("utf-8")

    def snapshot(path: Path) -> tuple[Any, dict[tuple[str, str], dict[str, str]]]:
        root = etree.parse(str(path), parser).getroot()
        if _xml_local_name(root) != "score-partwise":
            raise ValueError("MusicXML integrity QA supports score-partwise documents only.")
        header = [canonical(n) for n in root if _xml_local_name(n) != "part"]
        parts, flags = [], {}
        for pi, part in enumerate(n for n in root if _xml_local_name(n) == "part"):
            pid = part.get("id", str(pi + 1))
            measures = []
            for mi, measure in enumerate(n for n in part if _xml_local_name(n) == "measure"):
                number = measure.get("number", str(mi + 1))
                key = (pid, number)
                flags[key] = {f: measure.get(f) for f in flag_names if measure.get(f) is not None}
                attrs = dict(measure.attrib)
                if number in allowed:
                    for flag in flag_names:
                        attrs.pop(flag, None)
                children = []
                for child in measure:
                    local = _xml_local_name(child)
                    if local == "note":
                        clone = copy.deepcopy(child)
                        for item in list(clone):
                            if _xml_local_name(item) in {"type", "dot"}:
                                clone.remove(item)
                        children.append((local, canonical(clone)))
                    else:
                        children.append((local, canonical(child)))
                measures.append((number, tuple(sorted(attrs.items())), tuple(children)))
            parts.append((pid, tuple(measures)))
        return (_xml_local_name(root), tuple(sorted(root.attrib.items())),
                tuple(header), tuple(parts)), flags

    before, before_flags = snapshot(Path(source_path))
    after, after_flags = snapshot(Path(candidate_path))
    flag_issues = []
    for key in sorted(set(before_flags) | set(after_flags)):
        old, new = before_flags.get(key, {}), after_flags.get(key, {})
        for flag, value in old.items():
            if new.get(flag) != value:
                flag_issues.append({"code":"PICKUP_MEASURE_FLAG_CHANGED","part":key[0],
                    "measure":key[1],"flag":flag,"source":value,"candidate":new.get(flag)})
        for flag, value in new.items():
            if flag not in old and not (key[1] in allowed and flag in flag_names and value == "yes"):
                flag_issues.append({"code":"UNEXPECTED_MEASURE_FLAG_ADDED","part":key[0],
                    "measure":key[1],"flag":flag,"candidate":value})

    before_json = json.dumps(before, ensure_ascii=False, separators=(",", ":"))
    after_json = json.dumps(after, ensure_ascii=False, separators=(",", ":"))
    same = before == after and not flag_issues
    return {
        "engine":"ScoreFlow MusicXML Semantic Integrity QA",
        "status":"PASS" if same else "FAIL",
        "source_signature":hashlib.sha256(before_json.encode()).hexdigest(),
        "candidate_signature":hashlib.sha256(after_json.encode()).hexdigest(),
        "structural_signature_preserved":before == after,
        "pickup_flags_preserved":not flag_issues,
        "allowed_partial_measure_flags":sorted(allowed),
        "issues":flag_issues + ([] if before == after else [{"code":"MUSICXML_SEMANTIC_STRUCTURE_CHANGED"}]),
        "checked_invariants":["note/rest count and order","pitch and duration","voice and staff",
            "ties and slurs","accidentals","lyrics and melisma extenders","key/time/clef",
            "repeats and endings","measure boundaries and pickup flags"],
        "permitted_differences":["direct note-level <type>/<dot> when duration is unchanged",
            "implicit/non-controlling=yes only for user-declared partial measures"],
    }



def _protected_music_event_signature(path: str | Path) -> tuple[Any, ...]:
    """Capture musical structure that OCR/layout stages are not allowed to change.

    Lyrics, chord/harmony annotations, print/layout directives and text directions
    are intentionally excluded because dedicated stages may add or reposition
    them. Measure attributes, cursor movement, rests, pitched events, accidentals,
    ties, slurs, tuplets, beams and barline repeat/ending structures are retained.
    """
    import copy
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.parse(str(path), parser).getroot()

    def local(node: Any) -> str:
        return _xml_local_name(node)

    def canonical(node: Any) -> str:
        clone = copy.deepcopy(node)
        display_attributes = {
            "default-x", "default-y", "relative-x", "relative-y",
            "font-family", "font-size", "font-style", "font-weight",
            "color", "underline", "overline", "line-through", "enclosure",
            "placement", "justify", "print-object", "print-spacing",
        }
        for element in clone.iter():
            for attribute in list(element.attrib):
                if attribute.rsplit("}", 1)[-1] in display_attributes:
                    del element.attrib[attribute]
        return etree.tostring(
            clone, method="c14n", exclusive=True, with_comments=False
        ).decode("utf-8")

    protected_note_children = {
        "pitch", "rest", "unpitched", "duration", "voice", "staff",
        "instrument", "accidental", "tie", "notations", "beam", "stem",
        "chord", "grace", "cue", "time-modification", "notehead", "play",
        "listen",
    }
    protected_measure_children = {"attributes", "backup", "forward", "barline"}
    result = []
    for part_index, part in enumerate(
        node for node in root if local(node) == "part"
    ):
        part_id = part.get("id", str(part_index + 1))
        measures = []
        for measure_index, measure in enumerate(
            node for node in part if local(node) == "measure"
        ):
            events = []
            for child in measure:
                name = local(child)
                if name in protected_measure_children:
                    events.append((name, canonical(child)))
                elif name == "note":
                    protected_children = tuple(
                        (local(note_child), canonical(note_child))
                        for note_child in child
                        if local(note_child) in protected_note_children
                    )
                    events.append(("note", protected_children))
            measures.append((
                measure.get("number", str(measure_index + 1)),
                tuple(events),
            ))
        result.append((part_id, tuple(measures)))
    return tuple(result)


def _engraving_annotation_signature(path: str | Path) -> tuple[Any, ...]:
    """Capture source directions and harmony while ignoring engraving coordinates.

    Baseline is taken after chord OCR/typography, so legitimate source chord
    recognition is included. Coordinates and font styling may move during
    engraving; words, dynamics, tempo, harmony identity, degrees and offsets
    remain protected.
    """
    import copy
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.parse(str(path), parser).getroot()

    def local(node: Any) -> str:
        return _xml_local_name(node)

    def canonical(node: Any) -> str:
        return etree.tostring(
            node, method="c14n", exclusive=True, with_comments=False
        ).decode("utf-8")

    layout_attributes = {
        "default-x", "default-y", "relative-x", "relative-y",
        "font-family", "font-size", "font-style", "font-weight",
        "color", "underline", "overline", "line-through", "enclosure",
        "placement", "justify", "print-object", "print-spacing",
        "page", "halign", "valign", "rotation",
    }
    part_list = next((node for node in root if local(node) == "part-list"), None)
    part_list_signature = canonical(part_list) if part_list is not None else None
    metadata_signature = []
    for node in root:
        name = local(node)
        if name in {"work", "movement-title", "credit"}:
            clone = copy.deepcopy(node)
            for element in clone.iter():
                for attribute in list(element.attrib):
                    if local_attribute(attribute) in layout_attributes:
                        del element.attrib[attribute]
            metadata_signature.append((name, canonical(clone)))
        elif name == "identification":
            identity_fields = [
                child for child in node
                if local(child) in {"creator", "rights", "source", "relation", "miscellaneous"}
            ]
            metadata_signature.append((
                "identification",
                tuple((local(child), canonical(child)) for child in identity_fields),
            ))
    result = []
    for part_index, part in enumerate(node for node in root if local(node) == "part"):
        part_id = part.get("id", str(part_index + 1))
        measures = []
        for measure_index, measure in enumerate(
            node for node in part if local(node) == "measure"
        ):
            events = []
            for child in measure:
                if local(child) not in {"direction", "harmony", "figured-bass", "sound"}:
                    continue
                clone = copy.deepcopy(child)
                for element in clone.iter():
                    for attribute in list(element.attrib):
                        if local_attribute(attribute) in layout_attributes:
                            del element.attrib[attribute]
                events.append((local(child), canonical(clone)))
            measures.append((
                measure.get("number", str(measure_index + 1)),
                tuple(events),
            ))
        result.append((part_id, tuple(measures)))
    return (tuple(metadata_signature), part_list_signature, tuple(result))


def _lyric_assignment_signature(path: str | Path) -> tuple[Any, ...]:
    """Capture verse text/syllabification/extenders attached to each note.

    The signature is built after lyric OCR/section normalization and before
    engraving. Display coordinates and font styling are ignored; note order,
    lyric verse/number, text, syllabic state and melisma extender are retained.
    """
    import copy
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.parse(str(path), parser).getroot()

    def local(node: Any) -> str:
        return _xml_local_name(node)

    def canonical(node: Any) -> str:
        return etree.tostring(
            node, method="c14n", exclusive=True, with_comments=False
        ).decode("utf-8")

    layout_attributes = {
        "default-x", "default-y", "relative-x", "relative-y",
        "font-family", "font-size", "font-style", "font-weight",
        "color", "underline", "overline", "line-through", "enclosure",
        "placement", "justify", "print-object", "print-spacing",
    }
    result = []
    for part_index, part in enumerate(node for node in root if local(node) == "part"):
        part_id = part.get("id", str(part_index + 1))
        measures = []
        for measure_index, measure in enumerate(
            node for node in part if local(node) == "measure"
        ):
            note_events = []
            for note_index, note in enumerate(
                node for node in measure if local(node) == "note"
            ):
                lyric_signatures = []
                for lyric in (node for node in note if local(node) == "lyric"):
                    clone = copy.deepcopy(lyric)
                    for element in clone.iter():
                        for attribute in list(element.attrib):
                            if local_attribute(attribute) in layout_attributes:
                                del element.attrib[attribute]
                    lyric_signatures.append(canonical(clone))
                note_events.append((note_index, tuple(lyric_signatures)))
            measures.append((
                measure.get("number", str(measure_index + 1)),
                tuple(note_events),
            ))
        result.append((part_id, tuple(measures)))
    return tuple(result)


def local_attribute(name: str) -> str:
    """Return an attribute local name, including namespaced attributes."""
    return name.rsplit("}", 1)[-1]




def _music_model_tree_signature(path: str | Path) -> tuple[Any, ...]:
    """Build a complete normalized XML-tree signature through typed model nodes."""
    from scoreflow_music_model import parse_musicxml

    score = parse_musicxml(Path(path))
    if score.semantic_data is None:
        raise ValueError("Music Model did not expose a structured score semantic tree.")

    def visit(node: Any) -> tuple[Any, ...]:
        return (
            node.kind,
            node.namespace,
            node.attributes,
            node.text,
            node.tail,
            node.target,
            tuple(visit(child) for child in node.children),
        )

    return visit(score.semantic_data)


def _raw_musicxml_tree_signature(path: str | Path) -> tuple[Any, ...]:
    """Build the equivalent signature directly from lxml, independently of Music Model."""
    from lxml import etree

    parser = etree.XMLParser(
        resolve_entities=False, no_network=True, recover=False,
        remove_blank_text=False, huge_tree=False,
    )
    root = etree.parse(str(path), parser).getroot()

    def visit(node: Any) -> tuple[Any, ...]:
        is_element = isinstance(node.tag, str)
        namespace = etree.QName(node).namespace if is_element else None
        if is_element:
            kind = etree.QName(node).localname
        elif isinstance(node, etree._Comment):
            kind = "#comment"
        elif isinstance(node, etree._ProcessingInstruction):
            kind = "#processing-instruction"
        else:
            kind = "#non-element"
        target = node.target if isinstance(node, etree._ProcessingInstruction) else None
        attributes = tuple(sorted((str(key), str(value)) for key, value in node.attrib.items()))
        return (
            kind,
            namespace,
            attributes,
            (node.text or "").strip() or None,
            (node.tail or "").strip() or None,
            target,
            tuple(visit(child) for child in node),
        )

    return visit(root)



def _music_model_note_anchor_signature(path: str | Path) -> tuple[Any, ...]:
    """Index every note/rest using typed fields plus its structured note subtree.

    Lyric children are intentionally excluded because OCR/normalization stages
    may add or change them. Harmony and direction events are outside the note
    index. All other note children and attributes, including unknown MusicXML
    extensions, remain protected.
    """
    from scoreflow_music_model import parse_musicxml

    score = parse_musicxml(Path(path))
    if score.semantic_data is None:
        raise ValueError("Music Model semantic tree is required for note anchoring.")

    layout_attributes = {
        "default-x", "default-y", "relative-x", "relative-y",
        "font-family", "font-size", "font-style", "font-weight",
        "color", "underline", "overline", "line-through", "enclosure",
        "placement", "justify", "print-object", "print-spacing",
        "page", "halign", "valign", "rotation",
    }

    def tree_signature(node: Any, *, is_lyric_child: bool = False) -> tuple[Any, ...]:
        attributes = tuple(
            (key, value) for key, value in node.attributes
            if local_attribute(key) not in layout_attributes
        )
        children = tuple(
            tree_signature(child, is_lyric_child=(child.kind == "lyric"))
            for child in node.children
            if child.kind != "lyric"
        )
        return (
            node.kind,
            node.namespace,
            attributes,
            node.text,
            node.tail,
            node.target,
            children,
        )

    root = score.semantic_data
    part_nodes = [node for node in root.children if node.kind == "part"]
    if len(part_nodes) != len(score.parts):
        raise ValueError("Structured Music Model part tree does not match typed parts.")

    result = []
    for part, part_node in zip(score.parts, part_nodes):
        measure_nodes = [node for node in part_node.children if node.kind == "measure"]
        if len(measure_nodes) != len(part.measures):
            raise ValueError(f"Structured Music Model measure tree mismatch in part {part.part_id}.")
        measures = []
        for measure, measure_node in zip(part.measures, measure_nodes):
            note_nodes = [node for node in measure_node.children if node.kind == "note"]
            note_events = [event.note for event in measure.events if event.kind == "note"]
            if len(note_nodes) != len(note_events):
                raise ValueError(
                    f"Structured Music Model note tree mismatch in part {part.part_id}, "
                    f"measure {measure.number}."
                )
            notes = []
            for note_index, (note, note_node) in enumerate(zip(note_events, note_nodes)):
                if note is None:
                    raise ValueError("A note event is missing its typed NoteData.")
                pitch = None if note.pitch is None else (
                    note.pitch.step,
                    note.pitch.alter if note.pitch.alter is not None else "0",
                    note.pitch.octave,
                )
                notes.append((
                    note_index,
                    pitch,
                    note.is_rest,
                    note.duration,
                    note.voice or "1",
                    note.staff or "1",
                    tree_signature(note_node),
                ))
            measures.append((measure.number, measure.implicit, tuple(notes)))
        result.append((part.part_id, tuple(measures)))
    return tuple(result)


def _music_model_note_anchor_guard(
    stage: str, source_path: str | Path, candidate_path: str | Path,
) -> dict[str, Any]:
    """Fail closed when a mapping/layout stage changes protected note semantics."""
    try:
        before = _music_model_note_anchor_signature(source_path)
        after = _music_model_note_anchor_signature(candidate_path)
    except Exception as exc:
        return {
            "engine": "ScoreFlow Typed Music Model Note Anchor Guard",
            "status": "FAIL",
            "stage": stage,
            "code": "SEMANTIC_NOTE_ANCHOR_PARSE_ERROR",
            "error": f"{type(exc).__name__}: {exc}",
            "music_content_modified": None,
        }

    before_map = {
        (part_id, measure_number, note_index): signature
        for part_id, measures in before
        for measure_number, _, notes in measures
        for note_index, signature in notes
    }
    after_map = {
        (part_id, measure_number, note_index): signature
        for part_id, measures in after
        for measure_number, _, notes in measures
        for note_index, signature in notes
    }
    all_keys = sorted(set(before_map) | set(after_map))
    first_difference = next(
        (key for key in all_keys if before_map.get(key) != after_map.get(key)),
        None,
    )
    changed = before != after
    return {
        "engine": "ScoreFlow Typed Music Model Note Anchor Guard",
        "status": "FAIL" if changed else "PASS",
        "stage": stage,
        "source_note_count": len(before_map),
        "candidate_note_count": len(after_map),
        "measure_structure_preserved": tuple(
            (pid, tuple((mno, implicit) for mno, implicit, _ in measures))
            for pid, measures in before
        ) == tuple(
            (pid, tuple((mno, implicit) for mno, implicit, _ in measures))
            for pid, measures in after
        ),
        "note_order_and_semantics_preserved": not changed,
        "first_difference": (
            {"part": first_difference[0], "measure": first_difference[1],
             "note_index": first_difference[2]}
            if first_difference is not None else None
        ),
        "protected_fields": [
            "pitch and pitch alteration", "unpitched/rest identity and measure-rest",
            "duration/type/dots", "voice/staff and note/chord order",
            "accidental glyph/attributes", "tie/tied/slur/tuplet notation",
            "beams, grace-note timing and notehead style",
            "instrument and playback attributes",
        ],
        "allowed_stage_changes": [
            "lyric OCR and normalization", "harmony/chord insertion and typography",
            "direction words/tempo/dynamics annotations",
            "layout coordinates outside protected note semantics",
        ],
        "music_content_modified": changed,
    }


def _attach_note_anchor_guard(
    report: Any, stage: str, source_path: str | Path, candidate_path: str | Path,
) -> tuple[dict[str, Any], str]:
    payload = dict(report) if isinstance(report, Mapping) else {"stage_result": report}
    guard = _music_model_note_anchor_guard(stage, source_path, candidate_path)
    payload["music_model_note_anchor_guard"] = guard
    status = "FAIL" if guard["status"] != "PASS" else _status(report)
    return payload, status


def _music_model_lyric_mapping_index(path: str | Path) -> dict[str, Any]:
    """Index lyrics against stable typed note positions after lyric mapping."""
    from scoreflow_music_model import parse_musicxml

    score = parse_musicxml(Path(path))
    mappings = []
    block_count = 0
    multi_lyric_notes = 0
    for part in score.parts:
        for measure in part.measures:
            for note_index, event in enumerate(
                (item for item in measure.events if item.kind == "note"), 1
            ):
                note = event.note
                if note is None or not note.lyrics:
                    continue
                pitch = None if note.pitch is None else {
                    "step": note.pitch.step,
                    "alter": note.pitch.alter if note.pitch.alter is not None else "0",
                    "octave": note.pitch.octave,
                }
                lyrics = [{
                    "number": lyric.verse_number,
                    "name": lyric.name,
                    "time_only": lyric.time_only,
                    "text": lyric.text,
                    "syllabics": list(lyric.syllabics),
                    "extend_type": lyric.extend_type,
                    "elision_count": sum(item.kind == "elision" for item in lyric.elements),
                } for lyric in note.lyrics]
                block_count += len(lyrics)
                multi_lyric_notes += len(lyrics) > 1
                mappings.append({
                    "part": part.part_id,
                    "measure": measure.number,
                    "note_index": note_index,
                    "voice": note.voice or "1",
                    "staff": note.staff or "1",
                    "pitch": pitch,
                    "duration": note.duration,
                    "lyrics": lyrics,
                })
    return {
        "source": str(path),
        "part_count": len(score.parts),
        "mapped_note_count": len(mappings),
        "lyric_block_count": block_count,
        "notes_with_multiple_lyric_blocks": multi_lyric_notes,
        "mappings": mappings,
    }


def _music_model_chord_mapping_index(path: str | Path) -> dict[str, Any]:
    """Index typed harmony events separately from display/direction words."""
    from scoreflow_music_model import parse_musicxml

    score = parse_musicxml(Path(path))
    mappings = []
    for part in score.parts:
        for measure in part.measures:
            for event_index, event in enumerate(measure.events):
                harmony = event.harmony
                if harmony is None:
                    continue
                mappings.append({
                    "part": part.part_id,
                    "measure": measure.number,
                    "event_index": event_index,
                    "root_step": harmony.root_step,
                    "root_alter": harmony.root_alter,
                    "quality": harmony.kind,
                    "display_text": harmony.kind_text,
                    "bass_step": harmony.bass_step,
                    "bass_alter": harmony.bass_alter,
                    "inversion": harmony.inversion,
                    "offset": harmony.offset,
                    "staff": harmony.staff,
                    "placement": harmony.placement,
                    "print_object": harmony.print_object,
                    "degrees": [
                        {
                            "value": next((c.text for c in comp.children if c.kind == "degree-value"), None),
                            "alter": next((c.text for c in comp.children if c.kind == "degree-alter"), None),
                            "type": next((c.text for c in comp.children if c.kind == "degree-type"), None),
                        }
                        for comp in harmony.components if comp.kind == "degree"
                    ],
                })
    return {
        "source": str(path),
        "part_count": len(score.parts),
        "harmony_count": len(mappings),
        "mappings": mappings,
    }


def _music_model_harmony_identity_signature(path: str | Path) -> tuple[Any, ...]:
    """Return chord identities excluding the display-only kind@text label."""
    from scoreflow_music_model import parse_musicxml

    score = parse_musicxml(Path(path))

    def component_signature(component: Any) -> tuple[Any, ...]:
        attributes = tuple(
            (key, value) for key, value in component.attributes
            if not (component.kind == "kind" and key == "text")
        )
        return (
            component.kind,
            attributes,
            component.text,
            tuple(component_signature(child) for child in component.children),
        )

    signature = []
    for part in score.parts:
        for measure in part.measures:
            for event_index, event in enumerate(measure.events):
                harmony = event.harmony
                if harmony is None:
                    continue
                signature.append((
                    part.part_id,
                    measure.number,
                    event_index,
                    harmony.root_step,
                    harmony.root_alter,
                    harmony.kind,
                    harmony.bass_step,
                    harmony.bass_alter,
                    harmony.inversion,
                    harmony.offset,
                    harmony.staff,
                    tuple(component_signature(c) for c in harmony.components),
                ))
    return tuple(signature)



def _music_model_pitched_signature(path: str | Path) -> list[tuple[str, str, str, str, str, str]]:
    """Read pitched events through the typed model in the same stable order as XML."""
    from scoreflow_music_model import parse_musicxml

    score = parse_musicxml(Path(path))
    signature = []
    for part in score.parts:
        for measure in part.measures:
            for event in measure.events:
                note = event.note
                if note is None or note.pitch is None:
                    continue
                signature.append((
                    note.pitch.step,
                    note.pitch.alter if note.pitch.alter is not None else "0",
                    str(note.pitch.octave),
                    note.duration or "",
                    note.voice or "1",
                    note.staff or "1",
                ))
    return signature



def _music_model_annotation_signature(path: str | Path) -> tuple[Any, ...]:
    """Rebuild the engraving-annotation signature from typed event snapshots."""
    from lxml import etree
    from scoreflow_music_model import parse_musicxml

    score = parse_musicxml(Path(path))
    layout_attributes = {
        "default-x", "default-y", "relative-x", "relative-y",
        "font-family", "font-size", "font-style", "font-weight",
        "color", "underline", "overline", "line-through", "enclosure",
        "placement", "justify", "print-object", "print-spacing",
        "page", "halign", "valign", "rotation",
    }

    def canonical_source(source_xml: str) -> str:
        node = etree.fromstring(source_xml.encode("utf-8"))
        for element in node.iter():
            for attribute in list(element.attrib):
                if local_attribute(attribute) in layout_attributes:
                    del element.attrib[attribute]
        return etree.tostring(
            node, method="c14n", exclusive=True, with_comments=False
        ).decode("utf-8")

    result = []
    for part in score.parts:
        measures = []
        for measure in part.measures:
            events = []
            for event in measure.events:
                if event.kind in {"direction", "harmony", "figured-bass", "sound"}:
                    events.append((event.kind, canonical_source(event.source_xml)))
            measures.append((measure.number, tuple(events)))
        result.append((part.part_id, tuple(measures)))
    return tuple(result)


def _music_model_lyric_assignment_signature(path: str | Path) -> tuple[Any, ...]:
    """Rebuild the note-to-lyric signature from typed Music Model lyric snapshots."""
    from lxml import etree
    from scoreflow_music_model import parse_musicxml

    score = parse_musicxml(Path(path))
    layout_attributes = {
        "default-x", "default-y", "relative-x", "relative-y",
        "font-family", "font-size", "font-style", "font-weight",
        "color", "underline", "overline", "line-through", "enclosure",
        "placement", "justify", "print-object", "print-spacing",
    }
    result = []
    for part in score.parts:
        measures = []
        for measure in part.measures:
            note_events = []
            note_index = 0
            for event in measure.events:
                if event.kind != "note" or event.note is None:
                    continue
                lyric_signatures = []
                for lyric in event.note.lyrics:
                    node = etree.fromstring(lyric.source_xml.encode("utf-8"))
                    for element in node.iter():
                        for attribute in list(element.attrib):
                            if local_attribute(attribute) in layout_attributes:
                                del element.attrib[attribute]
                    lyric_signatures.append(etree.tostring(
                        node, method="c14n", exclusive=True, with_comments=False
                    ).decode("utf-8"))
                note_events.append((note_index, tuple(lyric_signatures)))
                note_index += 1
            measures.append((measure.number, tuple(note_events)))
        result.append((part.part_id, tuple(measures)))
    return tuple(result)


def _raw_musicxml_pitched_signature(path: str | Path) -> list[tuple[str, str, str, str, str, str]]:
    """Build a normalized semantic signature directly from XML for cross-checking."""
    from lxml import etree

    parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=False)
    root = etree.parse(str(path), parser).getroot()

    def local(node: Any) -> str:
        return _xml_local_name(node)

    def child(node: Any, name: str) -> Any:
        return next((x for x in node if local(x) == name), None)

    def value(node: Any, name: str, default: str = "") -> str:
        found = child(node, name)
        return (found.text or "").strip() if found is not None else default

    signature = []
    for part in (x for x in root if local(x) == "part"):
        for measure in (x for x in part if local(x) == "measure"):
            for note in (x for x in measure if local(x) == "note"):
                pitch = child(note, "pitch")
                if pitch is None:
                    continue
                signature.append((
                    value(pitch, "step"),
                    value(pitch, "alter", "0"),
                    value(pitch, "octave"),
                    value(note, "duration"),
                    value(note, "voice", "1"),
                    value(note, "staff", "1"),
                ))
    return signature


def _resolve_confirmed_musicxml_baseline(
    config: Mapping[str, Any], sources: list[Path], omr_baseline: Path,
) -> tuple[Path, bool, str]:
    """Resolve a confirmed pitch/duration baseline without inferring correctness."""
    explicit = config.get("confirmed_source_musicxml_path")
    if explicit:
        path = Path(str(explicit)).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Confirmed source MusicXML does not exist: {path}")
        return path, True, "explicit_confirmed_musicxml_reference"
    if _is_musicxml(config, sources):
        return sources[0], True, "uploaded_musicxml_source"
    if config.get("source_music_content_confirmed") is True:
        return omr_baseline, True, "user_attested_omr_recognition"
    return omr_baseline, False, "unconfirmed_omr_provisional_baseline"



def _apply_tv_layout_contract(options: Mapping[str, Any]) -> dict[str, Any]:
    """Enforce 16:9 projection geometry and the confirmed lyric auto-fit rule."""
    resolved = dict(options)
    base_size = float(resolved.get("lyric_font_size_pt", 32.95))
    if base_size <= 0:
        raise ValueError("layout_options.lyric_font_size_pt must be positive.")
    resolved["page_width_mm"] = 406.4
    resolved["page_height_mm"] = 228.6
    resolved["lyric_font_size_pt"] = base_size
    resolved["auto_fit_lyric_size"] = True
    resolved["minimum_lyric_font_size_pt"] = round(base_size * 0.85, 2)
    resolved["automation_mode"] = "automatic"
    return resolved


def _load_modules() -> dict[str, Any]:
    # Lazy imports keep importing the orchestration package independent of the
    # Streamlit runtime and optional OMR/renderer dependencies.
    import source_preprocessor
    import source_metadata
    import lyrics_ocr
    import omr_rest_reconcile
    import scoreflow_spacing_optimizer
    import chord_ocr
    import scoreflow_layout_controller
    import musicxml_qa
    import musicxml_theory_qa
    import scoreflow_direct_verovio
    import pdf_visual_qa

    return locals()


def build_runtime_handlers(
    *,
    omr_runner: Callable[..., Mapping[str, Any]] | None,
    knowledge_researcher: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
) -> dict[str, Callable[[AgentContext], dict[str, Any]]]:
    """Build all 18 stage handlers; research provider is injected and auditable.

    Required context input:
      scoreflow = {
        source_paths, workdir,
        layout_options, render_options,
        optional input_kind, selected_pdf_pages, language, dpi,
        optional omr_options, qa_options, pdf_qa_options,
        optional partial_measures, section_start_measures,
        optional auto_merge_split_measures
      }

    omr_runner signature mirrors scoreflow_ui._recognize_with_source_notation:
      omr_runner(input_paths, output_path, *, page_layout, pages, json_output,
                 progress_callback, source_meter, source_key_fifths)
    """
    def source_metadata(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        sources = _sources(cfg)
        if _is_musicxml(cfg, sources):
            return _manifest("source_metadata", status="SKIPPED")
        modules = _load_modules()
        work = _workdir(cfg)
        report_path = work / _REPORT_NAME["source_metadata"]
        report = modules["source_metadata"].extract_source_metadata(
            sources, report_path,
            selected_pdf_pages=cfg.get("selected_pdf_pages"),
            language=str(cfg.get("language", "vie+eng")),
            dpi=int(cfg.get("dpi", 300)),
        )
        return _manifest("source_metadata", status=_status(report),
                         report=report, artifacts={"report": str(report_path)})

    def source_preprocess(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        sources = _sources(cfg)
        if _is_musicxml(cfg, sources):
            return _manifest("source_preprocess", status="SKIPPED",
                             artifacts={"source_paths": [str(x) for x in sources]})
        modules = _load_modules()
        work = _workdir(cfg) / "source_preprocessed"
        report = modules["source_preprocessor"].preprocess_inputs_for_omr(
            sources, work,
            selected_pdf_pages=cfg.get("selected_pdf_pages"),
            dpi=int(cfg.get("dpi", 300)),
            language=str(cfg.get("language", "vie+eng")),
        )
        report_path = _workdir(cfg) / _REPORT_NAME["source_preprocess"]
        _write_json(report_path, report)
        artifacts = {
            "report": str(report_path),
            "omr_input_paths": list(report.get("omr_input_paths", [])),
            "lyric_source_paths": list(report.get("lyric_source_paths", [])),
            "lyric_source_pdf_pages": report.get("lyric_source_pdf_pages"),
        }
        if _status(report) == "PASS" and not artifacts["omr_input_paths"]:
            return _manifest("source_preprocess", status="FAIL", report=report,
                             artifacts=artifacts,
                             warnings=["Preprocessing passed but produced no OMR inputs."])
        return _manifest("source_preprocess", status=_status(report),
                         report=report, artifacts=artifacts)

    def omr(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        sources = _sources(cfg)
        work = _workdir(cfg)
        xml_path = work / "score.omr.musicxml"
        json_path = work / "score.omr.json"
        if _is_musicxml(cfg, sources):
            shutil.copy2(sources[0], xml_path)
            return _manifest("omr", status="SKIPPED",
                             artifacts={"musicxml": str(xml_path), "omr_json": None})
        if omr_runner is None:
            raise RuntimeError("An explicit omr_runner is required for image/PDF inputs.")
        prep = _dep(context, "source_preprocess")
        input_paths = [Path(x) for x in prep.get("artifacts", {}).get("omr_input_paths", [])]
        if not input_paths:
            raise ValueError("Source preprocessing did not provide OMR input paths.")
        options = dict(cfg.get("omr_options") or {})
        report = omr_runner(
            input_paths, xml_path,
            page_layout=options.get("page_layout", cfg.get("page_layout", "auto")),
            pages=options.get("pages"),
            json_output=json_path,
            progress_callback=options.get("progress_callback"),
            source_meter=options.get("source_meter"),
            source_key_fifths=options.get("source_key_fifths"),
        )
        if not xml_path.is_file():
            raise RuntimeError("OMR runner returned without creating its MusicXML output.")
        if not json_path.is_file():
            raise RuntimeError("OMR runner returned without creating its OMR JSON evidence.")
        report_path = work / _REPORT_NAME["omr"]
        _write_json(report_path, report if isinstance(report, Mapping) else {"result": str(report)})
        return _manifest("omr", status=_status(report),
                         report=report if isinstance(report, Mapping) else {"result": str(report)},
                         artifacts={"musicxml": str(xml_path), "omr_json": str(json_path),
                                    "report": str(report_path)})

    def lyrics_ocr(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        sources = _sources(cfg)
        omr_result = _dep(context, "omr")
        if _is_musicxml(cfg, sources):
            return _manifest("lyrics_ocr", status="SKIPPED",
                             artifacts={"musicxml": str(_artifact(omr_result, "musicxml")),
                                        "report": None})
        prep = _dep(context, "source_preprocess")
        modules = _load_modules()
        work = _workdir(cfg)
        output = work / "score.lyrics.musicxml"
        source_paths = prep.get("artifacts", {}).get("lyric_source_paths") or [str(x) for x in sources]
        report = modules["lyrics_ocr"].recover_lyrics_from_source(
            source_paths, _artifact(omr_result, "omr_json"),
            _artifact(omr_result, "musicxml"), output,
            selected_pdf_pages=prep.get("artifacts", {}).get("lyric_source_pdf_pages"),
            language=str(cfg.get("language", "vie+eng")),
            dpi=int(cfg.get("dpi", 300)),
        )
        report_path = work / _REPORT_NAME["lyrics_ocr"]
        source_xml = _artifact(omr_result, "musicxml")
        candidate_xml = output if output.is_file() else source_xml
        report, stage_status = _attach_note_anchor_guard(
            report, "lyrics_ocr", source_xml, candidate_xml
        )
        report["music_model_lyric_mapping_index"] = _music_model_lyric_mapping_index(candidate_xml)
        _write_json(report_path, report)
        return _manifest("lyrics_ocr", status=stage_status, report=report,
                         artifacts={"musicxml": str(candidate_xml),
                                    "report": str(report_path)})

    def omr_rest_reconciliation(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        sources = _sources(cfg)
        lyrics = _dep(context, "lyrics_ocr")
        omr_result = _dep(context, "omr")
        if _is_musicxml(cfg, sources):
            return _manifest("omr_rest_reconciliation", status="SKIPPED",
                             artifacts={"musicxml": str(_artifact(lyrics, "musicxml"))})
        modules = _load_modules()
        work = _workdir(cfg)
        output = work / "score.rest_reconciled.musicxml"
        report = modules["omr_rest_reconcile"].reconcile_unbacked_omr_rests(
            _artifact(lyrics, "musicxml"), _artifact(omr_result, "omr_json"), output,
            partial_measures=cfg.get("partial_measures", ()),
        )
        if not output.is_file() or not report.get("pitched_event_signature_preserved", False):
            return _manifest("omr_rest_reconciliation", status="FAIL", report=report,
                             artifacts={"musicxml": str(output)})
        report_path = work / _REPORT_NAME["omr_rest_reconciliation"]
        _write_json(report_path, report)
        return _manifest("omr_rest_reconciliation", status=_status(report),
                         report=report, artifacts={"musicxml": str(output), "report": str(report_path)})

    def section_lyric_normalization(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        lyrics = _dep(context, "lyrics_ocr")
        reconciled = _dep(context, "omr_rest_reconciliation")
        lyric_report = lyrics.get("report") or {}
        sections = lyric_report.get("sections", []) if isinstance(lyric_report, Mapping) else []
        source = _artifact(reconciled, "musicxml")
        if not sections:
            return _manifest("section_lyric_normalization", status="SKIPPED",
                             artifacts={"musicxml": str(source), "report": None})
        modules = _load_modules()
        work = _workdir(cfg)
        output = work / "score.section_lyrics.musicxml"
        report = modules["scoreflow_spacing_optimizer"].normalize_section_lyric_numbers(
            source, output, sections,
            section_id=str(cfg.get("section_id", "chorus")),
            display_lyric_number=str(cfg.get("display_lyric_number", "1")),
        )
        report_path = work / _REPORT_NAME["section_lyric_normalization"]
        candidate = output if output.is_file() else source
        report, stage_status = _attach_note_anchor_guard(
            report, "section_lyric_normalization", source, candidate
        )
        report["music_model_lyric_mapping_index"] = _music_model_lyric_mapping_index(candidate)
        _write_json(report_path, report)
        passed = stage_status == "PASS" and output.is_file()
        return _manifest("section_lyric_normalization",
                         status="PASS" if passed else stage_status,
                         report=report,
                         artifacts={"musicxml": str(candidate),
                                    "report": str(report_path)})

    def source_metadata_apply(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        sources = _sources(cfg)
        sections = _dep(context, "section_lyric_normalization")
        metadata = _dep(context, "source_metadata")
        source = _artifact(sections, "musicxml")
        report = metadata.get("report")
        if _is_musicxml(cfg, sources) or not isinstance(report, Mapping):
            return _manifest("source_metadata_apply", status="SKIPPED",
                             artifacts={"musicxml": str(source)})
        modules = _load_modules()
        output = _workdir(cfg) / "score.metadata.musicxml"
        metadata_report = dict(report)
        result = modules["source_metadata"].apply_source_metadata_to_musicxml(source, output, metadata_report)
        source_metadata_report_path = metadata.get("artifacts", {}).get("report")
        if source_metadata_report_path:
            _write_json(Path(source_metadata_report_path), metadata_report)
        if not output.is_file():
            return _manifest("source_metadata_apply", status="FAIL", report=result,
                             artifacts={"musicxml": str(output)})
        report_path = _workdir(cfg) / _REPORT_NAME["source_metadata_apply"]
        result, stage_status = _attach_note_anchor_guard(
            result, "source_metadata_apply", source, output
        )
        _write_json(report_path, result)
        return _manifest("source_metadata_apply", status=stage_status, report=result,
                         artifacts={"musicxml": str(output), "report": str(report_path)})

    def chord_ocr(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        sources = _sources(cfg)
        metadata = _dep(context, "source_metadata_apply")
        omr_result = _dep(context, "omr")
        source = _artifact(metadata, "musicxml")
        if _is_musicxml(cfg, sources):
            return _manifest("chord_ocr", status="SKIPPED", artifacts={"musicxml": str(source)})
        prep = _dep(context, "source_preprocess")
        modules = _load_modules()
        work = _workdir(cfg)
        output = work / "score.chords.musicxml"
        report_path = work / _REPORT_NAME["chord_ocr"]
        report = modules["chord_ocr"].recover_chords_from_source(
            prep.get("artifacts", {}).get("lyric_source_paths") or [str(x) for x in sources],
            _artifact(omr_result, "omr_json"), source, output, report_path,
            selected_pdf_pages=prep.get("artifacts", {}).get("lyric_source_pdf_pages"),
            language=str(cfg.get("language", "vie+eng")), dpi=int(cfg.get("dpi", 300)),
        )
        candidate = output if output.is_file() else source
        report, stage_status = _attach_note_anchor_guard(
            report, "chord_ocr", source, candidate
        )
        report["music_model_chord_mapping_index"] = _music_model_chord_mapping_index(candidate)
        _write_json(report_path, report)
        return _manifest("chord_ocr", status=stage_status, report=report,
                         artifacts={"musicxml": str(candidate),
                                    "report": str(report_path)})

    def typography_resolution(context: AgentContext) -> dict[str, Any]:
        chord = _dep(context, "chord_ocr")
        source = _artifact(chord, "musicxml")
        modules = _load_modules()
        output = _workdir(_config(context)) / "score.unicode_chords.musicxml"
        report = modules["chord_ocr"].normalize_musicxml_chord_display(source, output)
        if not output.is_file():
            return _manifest("typography_resolution", status="FAIL", report=report,
                             artifacts={"musicxml": str(output)})
        report_path = _workdir(_config(context)) / _REPORT_NAME["typography_resolution"]
        report, stage_status = _attach_note_anchor_guard(
            report, "typography_resolution", source, output
        )
        harmony_identity_preserved = (
            _music_model_harmony_identity_signature(source)
            == _music_model_harmony_identity_signature(output)
        )
        report["music_model_harmony_identity_preserved"] = harmony_identity_preserved
        report["music_model_chord_mapping_index"] = _music_model_chord_mapping_index(output)
        if not harmony_identity_preserved:
            stage_status = "FAIL"
            report["music_model_harmony_identity_issue"] = {
                "code": "HARMONY_IDENTITY_CHANGED_DURING_TYPOGRAPHY",
                "message": "Chord root, quality, bass, inversion, offset or degree semantics changed.",
            }
        _write_json(report_path, report)
        return _manifest("typography_resolution", status=stage_status, report=report,
                         artifacts={"musicxml": str(output), "report": str(report_path)})

    def layout(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        typography = _dep(context, "typography_resolution")
        source = _artifact(typography, "musicxml")
        options = dict(cfg.get("layout_options") or {})
        if not options:
            raise ValueError("scoreflow.layout_options must define the selected page and lyric typography profile.")
        options = _apply_tv_layout_contract(options)
        # The OMR evidence path is owned by the pipeline, never by caller config.
        options.pop("omr_json_path", None)
        omr_result = _dep(context, "omr")
        omr_json = omr_result.get("artifacts", {}).get("omr_json")
        if _is_musicxml(cfg, _sources(cfg)):
            omr_json = None
        modules = _load_modules()
        output = _workdir(cfg) / "score.layout.musicxml"
        report = modules["scoreflow_layout_controller"].apply_unified_score_layout(
            source, output, omr_json_path=omr_json, **options
        )
        if not output.is_file():
            return _manifest("layout", status="FAIL", report=report,
                             artifacts={"musicxml": str(output)})
        report_path = _workdir(cfg) / _REPORT_NAME["layout"]
        report, stage_status = _attach_note_anchor_guard(
            report, "layout", source, output
        )
        _write_json(report_path, report)
        return _manifest("layout", status=stage_status, report=report,
                         artifacts={"musicxml": str(output), "report": str(report_path)})

    def musicxml_qa(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        layout_result = _dep(context, "layout")
        source = _artifact(layout_result, "musicxml")
        omr_result = _dep(context, "omr")
        options = dict(cfg.get("qa_options") or {})
        options.setdefault("allowed_partial_measures", cfg.get("partial_measures"))
        options.setdefault("section_start_measures", cfg.get("section_start_measures"))
        options.setdefault("auto_merge_split_measures", bool(cfg.get("auto_merge_split_measures", False)))
        options.setdefault("omr_json_path", omr_result.get("artifacts", {}).get("omr_json"))
        output = _workdir(cfg) / "score.qa.musicxml"
        report_path = _workdir(cfg) / _REPORT_NAME["musicxml_qa"]
        modules = _load_modules()
        report = modules["musicxml_qa"].validate_and_repair_musicxml(
            source, output, report_path, **options
        )
        if not output.is_file():
            return _manifest("musicxml_qa", status="FAIL", report=report,
                             artifacts={"report": str(report_path)})
        return _manifest("musicxml_qa", status=_status(report), report=report,
                         artifacts={"musicxml": str(output), "report": str(report_path)})

    def musicxml_theory_qa(context: AgentContext) -> dict[str, Any]:
        # Inspect the exact immutable MusicXML artifact that will be rendered.
        qa = _dep(context, "musicxml_qa")
        source = _artifact(qa, "musicxml")
        modules = _load_modules()
        report = modules["musicxml_theory_qa"].analyze_musicxml_theory(source)
        report_path = _workdir(_config(context)) / _REPORT_NAME["musicxml_theory_qa"]
        _write_json(report_path, report)
        return _manifest("musicxml_theory_qa", status=_status(report), report=report,
                         artifacts={"musicxml": str(source), "report": str(report_path)})

    def musicxml_integrity_qa(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        layout = _dep(context, "layout")
        qa = _dep(context, "musicxml_qa")
        source = _artifact(layout, "musicxml")
        candidate = _artifact(qa, "musicxml")
        allowed = {str(v).strip() for v in (cfg.get("partial_measures") or ())}
        for value in (cfg.get("section_start_measures") or ()):
            text_value = str(value).strip()
            if text_value:
                allowed.add(text_value)
                if text_value.isdigit() and int(text_value) > 1:
                    allowed.add(str(int(text_value) - 1))
        report = _musicxml_integrity_report(source, candidate,
                                            allow_partial_measure_flags=sorted(allowed))
        report_path = _workdir(cfg) / _REPORT_NAME["musicxml_integrity_qa"]
        _write_json(report_path, report)
        return _manifest("musicxml_integrity_qa", status=report["status"], report=report,
                         artifacts={"musicxml":str(candidate),"report":str(report_path)})

    def render_pdf(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        qa = _dep(context, "musicxml_qa")
        theory = _dep(context, "musicxml_theory_qa")
        integrity = _dep(context, "musicxml_integrity_qa")
        if _status(theory.get("report")) == "FAIL":
            raise RuntimeError("Music theory QA failed; PDF rendering is blocked.")
        if _status(integrity.get("report")) != "PASS":
            raise RuntimeError("MusicXML semantic integrity QA did not PASS; PDF rendering is blocked.")
        source = _artifact(qa, "musicxml")
        options = dict(cfg.get("render_options") or {})
        if not options:
            raise ValueError("scoreflow.render_options must define the PDF rendering profile.")
        options["page_width_mm"] = 406.4
        options["page_height_mm"] = 228.6
        options.pop("report_path", None)
        modules = _load_modules()
        output = _workdir(cfg) / "score.final.pdf"
        report_path = _workdir(cfg) / _REPORT_NAME["render_pdf"]
        report = modules["scoreflow_direct_verovio"].render_musicxml_to_pdf(
            source, output, report_path=report_path, **options
        )
        if not output.is_file():
            return _manifest("render_pdf", status="FAIL", report=report,
                             artifacts={"report": str(report_path)})
        return _manifest("render_pdf", status=_status(report), report=report,
                         artifacts={"pdf": str(output), "report": str(report_path)})

    def pdf_visual_qa(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        render = _dep(context, "render_pdf")
        qa = _dep(context, "musicxml_qa")
        pdf = _artifact(render, "pdf")
        musicxml = _artifact(qa, "musicxml")
        modules = _load_modules()
        lyric_tokens = modules["scoreflow_direct_verovio"]._musicxml_lyric_texts(musicxml)
        lyric_word_sequences = modules["pdf_visual_qa"].musicxml_lyric_word_sequences(musicxml)
        chord_tokens = modules["pdf_visual_qa"].musicxml_chord_tokens(musicxml)
        options = dict(cfg.get("pdf_qa_options") or {})
        options.pop("lyric_tokens", None)
        options.pop("chord_tokens", None)
        options.pop("lyric_word_sequences", None)
        options["expected_page_size_mm"] = modules["pdf_visual_qa"].TARGET_PAGE_SIZE_MM
        layout_result = _dep(context, "layout")
        layout_report = layout_result.get("report") or {}
        expected_system_count = (
            layout_report.get("system_count")
            or layout_report.get("source_system_count")
            if isinstance(layout_report, Mapping) else None
        )
        expected_distribution = (
            layout_report.get("systems_per_page_actual")
            if isinstance(layout_report, Mapping) else None
        )
        if not expected_system_count:
            prep = context.dependencies.get("source_preprocess", {})
            prep_report = prep.get("report", {}) if isinstance(prep, Mapping) else {}
            pages = prep_report.get("pages", []) if isinstance(prep_report, Mapping) else []
            counts = [
                int(page.get("staff_systems", 0))
                for page in pages
                if isinstance(page, Mapping) and page.get("status") != "SKIPPED"
            ]
            expected_system_count = sum(counts) or None
        if expected_system_count and not expected_distribution:
            systems_per_page = max(
                1, int((cfg.get("layout_options") or {}).get("systems_per_page", 4))
            )
            page_count = max(1, (
                int(expected_system_count) + systems_per_page - 1
            ) // systems_per_page)
            base, extra = divmod(int(expected_system_count), page_count)
            expected_distribution = [
                base + (1 if index < extra else 0) for index in range(page_count)
            ]
        options.setdefault("expected_system_count", expected_system_count)
        options.setdefault("expected_systems_per_page", expected_distribution)
        report = modules["pdf_visual_qa"].inspect_pdf_layout(
            pdf,
            lyric_tokens=lyric_tokens,
            chord_tokens=chord_tokens,
            lyric_word_sequences=lyric_word_sequences,
            **options,
        )
        report_path = _workdir(cfg) / _REPORT_NAME["pdf_visual_qa"]
        _write_json(report_path, report)
        return _manifest("pdf_visual_qa", status=_status(report), report=report,
                         artifacts={"pdf": str(pdf), "report": str(report_path)})

    def independent_validator(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context)
        sources = _sources(cfg)
        reconciled = _dep(context, "omr_rest_reconciliation")
        typography = _dep(context, "typography_resolution")
        qa = _dep(context, "musicxml_qa")
        theory = _dep(context, "musicxml_theory_qa")
        integrity = _dep(context, "musicxml_integrity_qa")
        render = _dep(context, "render_pdf")
        pdfqa = _dep(context, "pdf_visual_qa")
        final_xml = _artifact(qa, "musicxml")
        final_pdf = _artifact(pdfqa, "pdf")
        # Rest reconciliation is the accepted semantic baseline: it removes
        # only source-unbacked boundary rests before later lyric/chord/layout work.
        reconciled_baseline = _artifact(reconciled, "musicxml")
        baseline, source_confirmed, confirmation_method = _resolve_confirmed_musicxml_baseline(
            cfg, sources, reconciled_baseline
        )
        # Compare pitched events only: the approved rest-reconciliation stage
        # may remove unsupported boundary rests, but must not alter pitches or
        # durations of sounding notes.
        from lxml import etree

        before = _raw_musicxml_pitched_signature(baseline)
        after = _raw_musicxml_pitched_signature(final_xml)
        annotations_baseline = _artifact(typography, "musicxml")
        annotations_before = _engraving_annotation_signature(annotations_baseline)
        annotations_after = _engraving_annotation_signature(final_xml)
        lyrics_before = _lyric_assignment_signature(annotations_baseline)
        lyrics_after = _lyric_assignment_signature(final_xml)
        raw_tree_before = _raw_musicxml_tree_signature(baseline)
        raw_tree_after = _raw_musicxml_tree_signature(final_xml)
        model_tree_before: tuple[Any, ...] = ()
        model_tree_after: tuple[Any, ...] = ()
        model_before: list[tuple[str, str, str, str, str, str]] = []
        model_after: list[tuple[str, str, str, str, str, str]] = []
        model_annotations_before: tuple[Any, ...] = ()
        model_annotations_after: tuple[Any, ...] = ()
        model_lyrics_before: tuple[Any, ...] = ()
        model_lyrics_after: tuple[Any, ...] = ()
        model_parse_error = None
        try:
            model_tree_before = _music_model_tree_signature(baseline)
            model_tree_after = _music_model_tree_signature(final_xml)
            model_before = _music_model_pitched_signature(baseline)
            model_after = _music_model_pitched_signature(final_xml)
            model_annotations_before = _music_model_annotation_signature(annotations_baseline)
            model_annotations_after = _music_model_annotation_signature(final_xml)
            model_lyrics_before = _music_model_lyric_assignment_signature(annotations_baseline)
            model_lyrics_after = _music_model_lyric_assignment_signature(final_xml)
        except Exception as exc:
            # A malformed/unsupported score must not silently bypass the
            # independent typed-model comparison.
            model_parse_error = f"{type(exc).__name__}: {exc}"
        model_tree_matches_raw = (
            model_parse_error is None
            and model_tree_before == raw_tree_before
            and model_tree_after == raw_tree_after
        )
        model_pitch_matches_raw = (
            model_parse_error is None
            and model_before == before
            and model_after == after
        )
        model_annotations_match_raw = (
            model_parse_error is None
            and model_annotations_before == annotations_before[2]
            and model_annotations_after == annotations_after[2]
        )
        model_lyrics_match_raw = (
            model_parse_error is None
            and model_lyrics_before == lyrics_before
            and model_lyrics_after == lyrics_after
        )
        model_matches_raw = (
            model_tree_matches_raw
            and model_pitch_matches_raw
            and model_annotations_match_raw
            and model_lyrics_match_raw
        )
        protected_before = _protected_music_event_signature(baseline)
        protected_after = _protected_music_event_signature(final_xml)
        issues = []
        review_items = []
        if not source_confirmed:
            review_items.append({
                "code": "SOURCE_MUSIC_CONTENT_NOT_CONFIRMED",
                "message": (
                    "Pitch/duration match only the provisional OMR baseline. "
                    "A human-confirmed MusicXML source or explicit attestation is required for PASS."
                ),
            })
        if not model_matches_raw:
            issues.append({
                "code": "MUSIC_MODEL_SIGNATURE_DIVERGENCE",
                "model_parse_error": model_parse_error,
                "raw_baseline_count": len(before),
                "typed_baseline_count": len(model_before),
                "raw_final_count": len(after),
                "typed_final_count": len(model_after),
                "semantic_tree_signatures_match": model_tree_matches_raw,
                "annotation_signatures_match": model_annotations_match_raw,
                "lyric_signatures_match": model_lyrics_match_raw,
                "message": (
                    "The typed Music Model could not reproduce the raw XML "
                    "pitch, annotation or lyric semantic signatures; do not promote this score."
                ),
            })
        if before != after:
            issues.append({
                "code": "PITCHED_EVENT_SIGNATURE_CHANGED",
                "baseline_count": len(before),
                "final_count": len(after),
                "first_difference": next(
                    (i for i, pair in enumerate(zip(before, after)) if pair[0] != pair[1]),
                    min(len(before), len(after)),
                ),
            })
        if protected_before != protected_after:
            issues.append({
                "code": "PROTECTED_MUSIC_SEMANTICS_CHANGED",
                "message": (
                    "Measure attributes/cursor movement, rests, accidentals, ties, "
                    "slurs, tuplets, beams or barline repeat/ending data changed "
                    "between the accepted baseline and final MusicXML."
                ),
            })
        if lyrics_before != lyrics_after:
            issues.append({
                "code": "LYRIC_ASSIGNMENT_CHANGED",
                "message": (
                    "Lyric text, verse number, syllabification, melisma extender or "
                    "the note-to-lyric assignment changed after typography."
                ),
            })
        if annotations_before != annotations_after:
            issues.append({
                "code": "MUSIC_ANNOTATIONS_CHANGED",
                "message": (
                    "Source directions, words, tempo/dynamics, harmony or figured-bass "
                    "semantics changed after the typography stage."
                ),
            })
        if not final_pdf.is_file() or final_pdf.stat().st_size <= 0:
            issues.append({"code": "PDF_MISSING_OR_EMPTY"})
        failed_gate_stages, review_gate_stages = _qa_gate_states(context.dependencies)
        for name in failed_gate_stages:
            issues.append({"code": "UPSTREAM_QA_FAILED", "stage": name})
        for name in review_gate_stages:
            review_items.append({"code": "UPSTREAM_QA_REVIEW", "stage": name})
        upstream_review = bool(review_gate_stages)
        report = {
            "status": "FAIL" if issues else (
                "REVIEW" if review_items or upstream_review else "PASS"
            ),
            "source_content_confirmed": source_confirmed,
            "source_confirmation_method": confirmation_method,
            "pitch_duration_baseline": str(baseline),
            "pitched_event_count_before": len(before),
            "pitched_event_count_after": len(after),
            "pitched_event_signature_preserved": before == after,
            "music_model_signature_preserved": model_matches_raw and model_before == model_after,
            "music_model_full_tree_signature_matches_raw_xml": model_tree_matches_raw,
            "music_model_annotation_signature_preserved": model_annotations_match_raw and model_annotations_before == model_annotations_after,
            "music_model_lyric_signature_preserved": model_lyrics_match_raw and model_lyrics_before == model_lyrics_after,
            "music_model_baseline_event_count": len(model_before),
            "music_model_final_event_count": len(model_after),
            "music_model_baseline_annotation_count": sum(len(measure[1]) for part in model_annotations_before for measure in part[1]),
            "music_model_final_annotation_count": sum(len(measure[1]) for part in model_annotations_after for measure in part[1]),
            "music_model_baseline_lyric_note_count": sum(len(measure[1]) for part in model_lyrics_before for measure in part[1]),
            "music_model_final_lyric_note_count": sum(len(measure[1]) for part in model_lyrics_after for measure in part[1]),
            "music_model_parse_error": model_parse_error,
            "protected_music_semantics_preserved": protected_before == protected_after,
            "engraving_annotations_preserved": annotations_before == annotations_after,
            "lyric_assignment_preserved": lyrics_before == lyrics_after,
            "lyric_assignment_baseline": str(annotations_baseline),
            "lyric_assignment_scope": [
                "note-to-lyric association and note order",
                "verse/lyric number and name",
                "Vietnamese/other lyric text",
                "syllabification and melisma extender start/continue/stop",
            ],
            "engraving_annotation_baseline": str(annotations_baseline),
            "engraving_annotation_scope": [
                "source direction words and rehearsal text",
                "tempo and dynamics marks/sound events",
                "harmony roots, qualities and degrees",
                "figured-bass semantics and timing offsets",
            ],
            "protected_music_semantics_scope": [
                "measure attributes and divisions", "backup/forward cursor movement",
                "pitched note and rest sequence", "accidentals", "ties and slurs",
                "tuplets and beams", "barline repeats and endings",
            ],
            "pdf_bytes": final_pdf.stat().st_size if final_pdf.is_file() else 0,
            "issues": issues,
            "review_items": review_items,
        }
        report_path = _workdir(cfg) / _REPORT_NAME["independent_validator"]
        _write_json(report_path, report)
        return _manifest("independent_validator", status=report["status"], report=report,
                         artifacts={"musicxml": str(final_xml), "pdf": str(final_pdf),
                                    "report": str(report_path)})

    def knowledge_research(context: AgentContext) -> dict[str, Any]:
        cfg = _config(context); work = _workdir(cfg)
        report_path = work / _REPORT_NAME["knowledge_research"]
        from .knowledge import DEFAULT_TOPICS, TRUSTED_HOSTS
        if knowledge_researcher is None:
            report = {"research_state":"NO_PROVIDER",
                "message":"No research provider configured; no web research is fabricated.",
                "topics":list(cfg.get("knowledge_topics") or DEFAULT_TOPICS),
                "trusted_hosts":list(TRUSTED_HOSTS),"findings_received":0}
            _write_json(report_path,report)
            return _manifest("knowledge_research",status="SKIPPED",report=report,
                             artifacts={"report":str(report_path)})
        request={"topics":list(cfg.get("knowledge_topics") or DEFAULT_TOPICS),
            "trusted_hosts":list(TRUSTED_HOSTS),
            "existing_verified_knowledge":cfg.get("verified_knowledge", []),
            "source_catalog_path":str(Path(__file__).resolve().parents[1]/"knowledge"/"sources.json"),
            "rules":["Return claim, topic_key, source_title, source_urls, source_authority, evidence_type and evidence_excerpt.",
                "Do not assert verification; Knowledge Curator assesses evidence independently.",
                "Prefer standards and official documentation; record disagreements and uncertainty.",
                "Never recommend changing pitches, durations, ties, slurs, accidentals, repeats or lyrics without evidence."]}
        try:
            result=knowledge_researcher(request)
            if not isinstance(result,Mapping): raise TypeError("Research provider must return a mapping.")
            findings=result.get("findings",[])
            if not isinstance(findings,list): raise TypeError("Research provider findings must be a list.")
            report={"research_state":"COMPLETED","provider":str(result.get("provider","injected_provider")),
                    "findings":[dict(x) for x in findings[:50] if isinstance(x,Mapping)],
                    "findings_received":len(findings),"limitations":result.get("limitations",[])}
            _write_json(report_path,report)
            return _manifest("knowledge_research",status="PASS",report=report,
                             artifacts={"report":str(report_path)})
        except Exception as exc:
            report={"research_state":"ERROR","error":f"{type(exc).__name__}: {exc}",
                    "message":"Research failed safely; no unverified claim was promoted."}
            _write_json(report_path,report)
            return _manifest("knowledge_research",status="SKIPPED",report=report,
                             artifacts={"report":str(report_path)},
                             warnings=["Research provider failed; score processing continues."])

    def knowledge_curator(context: AgentContext) -> dict[str, Any]:
        cfg=_config(context)
        research=_dep(context,"knowledge_research")
        validator=_dep(context,"independent_validator")
        integrity=_dep(context,"musicxml_integrity_qa")
        research_report=research.get("report") if isinstance(research.get("report"),Mapping) else {}
        findings=research_report.get("findings",[]) if isinstance(research_report,Mapping) else []
        final_xml=validator.get("artifacts",{}).get("musicxml")
        store_path=Path(str(cfg.get("knowledge_store_path"))).expanduser().resolve()
        from .knowledge import curate_knowledge
        report=curate_knowledge(store_path,findings if isinstance(findings,list) else [],
            run_id=context.run_id,
            validator_report=validator.get("report") if isinstance(validator.get("report"),Mapping) else {},
            integrity_report=integrity.get("report") if isinstance(integrity.get("report"),Mapping) else {},
            experience_candidates=cfg.get("knowledge_experience_candidates") or [],
            final_musicxml_path=final_xml)
        report["research_state"]=research_report.get("research_state","UNKNOWN")
        report_path=_workdir(cfg)/_REPORT_NAME["knowledge_curator"]
        _write_json(report_path,report)
        return _manifest("knowledge_curator",status="PASS",report=report,
                         artifacts={"knowledge_base":str(store_path),"report":str(report_path)})

    return {
        "source_metadata": source_metadata,
        "source_preprocess": source_preprocess,
        "omr": omr,
        "lyrics_ocr": lyrics_ocr,
        "omr_rest_reconciliation": omr_rest_reconciliation,
        "section_lyric_normalization": section_lyric_normalization,
        "source_metadata_apply": source_metadata_apply,
        "chord_ocr": chord_ocr,
        "typography_resolution": typography_resolution,
        "layout": layout,
        "musicxml_qa": musicxml_qa,
        "musicxml_theory_qa": musicxml_theory_qa,
        "musicxml_integrity_qa": musicxml_integrity_qa,
        "render_pdf": render_pdf,
        "pdf_visual_qa": pdf_visual_qa,
        "independent_validator": independent_validator,
        "knowledge_research": knowledge_research,
        "knowledge_curator": knowledge_curator,
    }
