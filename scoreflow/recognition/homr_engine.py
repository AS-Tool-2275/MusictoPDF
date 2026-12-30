"""Isolated subprocess adapter for the HOMR command-line OMR backend.

HOMR is deliberately not a core dependency. Install it in a separate Python
environment and point ScoreFlow at that environment's executable. HOMR's
MusicXML imgpos comments are approximate attention points, not notehead boxes;
the adapter labels them as such and never auto-confirms a candidate.
"""
from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from scoreflow.domain.models import Accidental, Duration, Pitch
from scoreflow.evidence import NormalizedBoundingBox
from scoreflow.recognition.music_agent import (
    MusicPageObservations,
    MusicSymbolObservation,
)
from scoreflow.source.models import PageAnalysis


_IMG_POS = re.compile(r"imgpos:\s*(-?\d+)\s*,\s*(-?\d+)")
_ACCIDENTALS = {
    "sharp": Accidental.SHARP,
    "flat": Accidental.FLAT,
    "natural": Accidental.NATURAL,
    "double-sharp": Accidental.DOUBLE_SHARP,
    "flat-flat": Accidental.DOUBLE_FLAT,
}


class HomrExecutionError(RuntimeError):
    """HOMR could not be executed or its MusicXML could not be interpreted."""


@dataclass(frozen=True, slots=True)
class HomrConfig:
    executable: str = "homr"
    timeout_seconds: int = 900
    attention_radius_px: int = 5
    uv_python: str = "3.12"
    uv_package_spec: str = "homr[cpu]==1.0.0"

    def __post_init__(self) -> None:
        if not self.executable.strip():
            raise ValueError("HOMR executable must not be empty")
        if self.timeout_seconds < 1:
            raise ValueError("timeout_seconds must be positive")
        if self.attention_radius_px < 1:
            raise ValueError("attention_radius_px must be positive")
        if not self.uv_python.strip():
            raise ValueError("uv_python must not be empty")
        if not self.uv_package_spec.strip():
            raise ValueError("uv_package_spec must not be empty")


def _tag(element: ET.Element) -> str:
    return element.tag.rsplit("}", 1)[-1] if isinstance(element.tag, str) else ""


def _child_text(element: ET.Element, name: str, default: str | None = None) -> str | None:
    child = next((item for item in element if _tag(item) == name), None)
    return child.text.strip() if child is not None and child.text else default


def _fraction_text(value: str, field: str) -> Fraction:
    try:
        result = Fraction(value)
    except (ValueError, ZeroDivisionError) as exc:
        raise HomrExecutionError(f"Invalid MusicXML {field}: {value!r}") from exc
    return result


def _normalized_point_box(x: int, y: int, page: PageAnalysis, radius: int) -> NormalizedBoundingBox:
    if not (0 <= x < page.pixel_width and 0 <= y < page.pixel_height):
        raise HomrExecutionError("HOMR imgpos point falls outside the source page raster")
    left = max(0, x - radius)
    top = max(0, y - radius)
    right = min(page.pixel_width, x + radius + 1)
    bottom = min(page.pixel_height, y + radius + 1)
    return NormalizedBoundingBox(
        left / page.pixel_width,
        top / page.pixel_height,
        (right - left) / page.pixel_width,
        (bottom - top) / page.pixel_height,
    )


def _parse_musicxml(xml_path: Path, page: PageAnalysis, radius: int) -> MusicPageObservations:
    parser = ET.XMLParser(target=ET.TreeBuilder(insert_comments=True))
    try:
        root = ET.parse(xml_path, parser=parser).getroot()
    except (ET.ParseError, OSError) as exc:
        raise HomrExecutionError(f"Cannot parse HOMR MusicXML: {exc}") from exc
    if _tag(root) != "score-partwise":
        raise HomrExecutionError("HOMR output must be MusicXML score-partwise")

    parts = [node for node in root if _tag(node) == "part"]
    if not parts:
        raise HomrExecutionError("HOMR MusicXML contains no part")
    if len(parts) != 1:
        raise HomrExecutionError(
            "HOMR MusicXML contains multiple parts; the current ScoreFlow observation "
            "contract cannot preserve part identity, so the result is rejected."
        )

    observations: list[MusicSymbolObservation] = []
    warnings = [
        "HOMR does not provide calibrated per-symbol confidence; confidence=0.0 is an unknown sentinel.",
        "HOMR imgpos values are approximate attention points, not pixel-exact notehead geometry.",
        "MusicXML features not represented by the ScoreFlow observation contract are not inferred.",
    ]
    source_order = 0
    beam_group_counter = 0
    unsupported_semantics: set[str] = set()
    score_attribute_baseline: dict[tuple[str, str], str] = {}

    # MusicXML divisions is part-scoped and remains in force until changed.
    # The musical cursor itself is represented in quarter-note units, so a
    # divisions change does not retroactively alter the current cursor.
    current_divisions = 1
    for measure_index, measure in enumerate(
        node for node in parts[0] if _tag(node) == "measure"
    ):
        measure_cursor = Fraction(0)
        last_onset_by_lane: dict[tuple[str, str], Fraction] = {}
        pending_position: tuple[int, int] | None = None
        open_beams: dict[tuple[str, str, int], str] = {}

        for item in measure:
            if item.tag is ET.Comment:
                match = _IMG_POS.search(item.text or "")
                if match:
                    if pending_position is not None:
                        warnings.append(
                            f"OMR_INCOMPLETE: Multiple HOMR imgpos comments appeared before a note in "
                            f"measure {measure.get('number', '?')}; the last point was used."
                        )
                    pending_position = (int(match.group(1)), int(match.group(2)))
                continue

            kind = _tag(item)
            if kind == "attributes":
                divisions_text = _child_text(item, "divisions")
                if divisions_text is not None:
                    try:
                        new_divisions = int(divisions_text)
                    except ValueError as exc:
                        raise HomrExecutionError(
                            f"Invalid MusicXML divisions: {divisions_text!r}"
                        ) from exc
                    if new_divisions <= 0:
                        raise HomrExecutionError("MusicXML divisions must be positive")
                    current_divisions = new_divisions
                for attribute in item:
                    attribute_tag = _tag(attribute)
                    if attribute_tag == "divisions":
                        continue
                    if attribute_tag == "staves":
                        try:
                            declared_staves = int((attribute.text or "").strip())
                        except ValueError as exc:
                            raise HomrExecutionError("Invalid MusicXML staves count") from exc
                        if declared_staves < 1:
                            raise HomrExecutionError("MusicXML staves count must be positive")
                        continue
                    if attribute_tag in {"key", "time", "clef"}:
                        number = attribute.get("number", "1") if attribute_tag == "clef" else ""
                        attribute_key = (attribute_tag, number)
                        serialized = ET.tostring(attribute, encoding="unicode")
                        previous = score_attribute_baseline.get(attribute_key)
                        if previous is None:
                            score_attribute_baseline[attribute_key] = serialized
                            if measure_index > 0:
                                unsupported_semantics.add(
                                    "UNSUPPORTED_SEMANTIC: A key/time/clef attribute first appears "
                                    f"after measure 1 ({attribute_tag} {number})."
                                )
                        elif previous != serialized:
                            unsupported_semantics.add(
                                "UNSUPPORTED_SEMANTIC: Mid-score key/time/clef changes are not "
                                f"represented by the OMR bridge ({attribute_tag} {number})."
                            )
                    else:
                        unsupported_semantics.add(
                            "UNSUPPORTED_SEMANTIC: MusicXML attributes child "
                            f"<{attribute_tag}> is not represented by the OMR bridge."
                        )
                continue

            if kind in {"backup", "forward"}:
                amount_text = _child_text(item, "duration")
                if amount_text is None:
                    raise HomrExecutionError(
                        f"MusicXML {kind} has no duration in measure {measure.get('number', '?')}."
                    )
                try:
                    amount = int(amount_text)
                except ValueError as exc:
                    raise HomrExecutionError(
                        f"Invalid MusicXML {kind} duration: {amount_text!r}"
                    ) from exc
                if amount <= 0:
                    raise HomrExecutionError(f"MusicXML {kind} duration must be positive")
                delta = Fraction(amount, current_divisions)
                if kind == "backup":
                    if delta > measure_cursor:
                        raise HomrExecutionError(
                            f"MusicXML backup crosses the beginning of measure "
                            f"{measure.get('number', '?')}."
                        )
                    measure_cursor -= delta
                else:
                    measure_cursor += delta
                # A chord marker must follow its base note directly in score
                # order; cursor movement invalidates the previous chord anchor.
                last_onset_by_lane.clear()
                continue

            if kind == "barline":
                has_repeat = any(_tag(child) in {"repeat", "ending"} for child in item)
                bar_style = _child_text(item, "bar-style", "regular") or "regular"
                if has_repeat or bar_style != "regular":
                    unsupported_semantics.add(
                        "UNSUPPORTED_SEMANTIC: Repeats, endings or non-regular barlines "
                        f"in measure {measure.get('number', '?')} are not represented by the OMR bridge."
                    )
                continue

            if kind != "note":
                unsupported_semantics.add(
                    "UNSUPPORTED_SEMANTIC: MusicXML measure element "
                    f"<{kind}> is not represented by the OMR bridge in measure "
                    f"{measure.get('number', '?')}."
                )
                continue

            supported_note_children = {
                "chord", "rest", "pitch", "duration", "voice", "staff", "tie",
                "type", "dot", "accidental", "beam",
            }
            notation_ties: list[str | None] = []
            for note_child in item:
                child_tag = _tag(note_child)
                if child_tag == "notations":
                    for notation in note_child:
                        notation_tag = _tag(notation)
                        if notation_tag == "tied":
                            notation_ties.append(notation.get("type"))
                        else:
                            unsupported_semantics.add(
                                "UNSUPPORTED_SEMANTIC: MusicXML notation "
                                f"<{notation_tag}> is not represented by the OMR bridge."
                            )
                elif child_tag not in supported_note_children:
                    unsupported_semantics.add(
                        "UNSUPPORTED_SEMANTIC: MusicXML note child "
                        f"<{child_tag}> is not represented by the OMR bridge."
                    )

            staff = _child_text(item, "staff", "1") or "1"
            voice = _child_text(item, "voice", "1") or "1"
            try:
                staff_index = int(staff)
            except ValueError as exc:
                raise HomrExecutionError(f"Invalid MusicXML staff number: {staff!r}") from exc
            if staff_index < 1:
                raise HomrExecutionError("MusicXML staff number must be positive")

            lane = (staff, voice)
            is_chord = any(_tag(child) == "chord" for child in item)
            if is_chord:
                onset = last_onset_by_lane.get(lane)
                if onset is None:
                    warnings.append(
                        f"OMR_INCOMPLETE: Skipped orphan chord note in measure {measure.get('number', '?')}."
                    )
                    pending_position = None
                    continue
            else:
                onset = measure_cursor
                last_onset_by_lane[lane] = onset

            duration_text = _child_text(item, "duration")
            duration = None
            if duration_text is not None:
                try:
                    duration_divisions = int(duration_text)
                except ValueError as exc:
                    raise HomrExecutionError(
                        f"Invalid MusicXML note duration: {duration_text!r}"
                    ) from exc
                if duration_divisions <= 0:
                    raise HomrExecutionError("MusicXML note duration must be positive")
                duration = Duration(Fraction(duration_divisions, current_divisions))
            if duration is not None and not is_chord:
                measure_cursor += duration.quarter_units

            rest = any(_tag(child) == "rest" for child in item)
            pitch_node = next((node for node in item if _tag(node) == "pitch"), None)
            pitch = None
            if pitch_node is not None:
                step = _child_text(pitch_node, "step")
                octave = _child_text(pitch_node, "octave")
                alter = _child_text(pitch_node, "alter", "0")
                if step and octave is not None:
                    try:
                        pitch = Pitch(step, int(octave), _fraction_text(alter or "0", "pitch alter"))
                    except (TypeError, ValueError) as exc:
                        raise HomrExecutionError(
                            f"Invalid MusicXML pitch in measure {measure.get('number', '?')}: {exc}"
                        ) from exc

            if rest and duration is None:
                warnings.append(f"OMR_INCOMPLETE: Skipped duration-less rest in measure {measure.get('number', '?')}.")
                pending_position = None
                continue
            if not rest and pitch is None and duration is None:
                unsupported_semantics.add(
                    "OMR_INCOMPLETE: A note without pitch and duration was skipped in "
                    f"measure {measure.get('number', '?')}."
                )
                pending_position = None
                continue

            if pending_position is None:
                warnings.append(
                    f"OMR_INCOMPLETE: Skipped event without HOMR imgpos in measure {measure.get('number', '?')}."
                )
                continue

            bbox = _normalized_point_box(*pending_position, page, radius)
            accidental_name = _child_text(item, "accidental")
            accidental = _ACCIDENTALS.get(accidental_name or "")
            if accidental_name and accidental is None:
                warnings.append(
                    f"UNSUPPORTED_SEMANTIC: Unsupported accidental glyph {accidental_name!r} in "
                    f"measure {measure.get('number', '?')}; candidate remains REVIEW."
                )
            ties = [node.get("type") for node in item if _tag(node) == "tie"]
            ties.extend(notation_ties)
            notated_type = _child_text(item, "type")
            dots = sum(1 for node in item if _tag(node) == "dot")
            beam_observations = []
            for beam_node in (node for node in item if _tag(node) == "beam"):
                try:
                    level = int(beam_node.get("number", "1"))
                except ValueError as exc:
                    raise HomrExecutionError("Invalid MusicXML beam number") from exc
                state = (beam_node.text or "").strip()
                beam_lane = (staff, voice, level)
                group_id = open_beams.get(beam_lane)
                if state == "begin":
                    if group_id is not None:
                        warnings.append(
                            f"OMR_INCOMPLETE: Nested/unclosed beam at measure {measure.get('number', '?')}; "
                            "the affected beam remains review-only."
                        )
                        group_id = None
                    beam_group_counter += 1
                    group_id = (
                        f"m{measure.get('number', '?')}-s{staff}-v{voice}-"
                        f"l{level}-b{beam_group_counter}"
                    )
                    open_beams[beam_lane] = group_id
                elif state in {"continue", "end"}:
                    if group_id is None:
                        warnings.append(
                            f"OMR_INCOMPLETE: Beam {state} without begin in measure {measure.get('number', '?')}."
                        )
                        continue
                    if state == "end":
                        del open_beams[beam_lane]
                elif state in {"forward hook", "backward hook"}:
                    beam_group_counter += 1
                    group_id = (
                        f"m{measure.get('number', '?')}-s{staff}-v{voice}-"
                        f"l{level}-b{beam_group_counter}"
                    )
                else:
                    warnings.append(
                        f"OMR_INCOMPLETE: Unsupported beam state {state!r} in measure {measure.get('number', '?')}."
                    )
                    continue
                beam_observations.append((group_id, level, state))
            observations.append(MusicSymbolObservation(
                page_index=page.page_index,
                bbox=bbox,
                confidence=0.0,
                staff_index=staff_index,
                source_order=source_order,
                pitch=pitch,
                duration=duration,
                is_rest=rest,
                voice=voice,
                onset=onset,
                accidental=accidental,
                notated_type=notated_type,
                dots=dots,
                tie_start="start" in ties,
                tie_stop="stop" in ties,
                beam_group_id=None,
                beams=tuple(beam_observations),
                chord_tone=is_chord,
                measure_number=measure.get("number"),
            ))
            source_order += 1
            pending_position = None

        for (staff, voice, level), group_id in open_beams.items():
            warnings.append(
                f"OMR_INCOMPLETE: Beam {group_id} in measure {measure.get('number', '?')} has no end marker; "
                "vector export will require manual correction."
            )

    warnings.extend(sorted(unsupported_semantics))
    return MusicPageObservations(
        page_index=page.page_index,
        page_image_sha256=page.image_sha256,
        symbols=tuple(observations),
        measures=(),
        warnings=tuple(warnings),
    )


class HomrMusicRecognitionEngine:
    """Run an externally installed HOMR CLI in a temporary, isolated workspace.

    The executable must come from a dedicated HOMR virtual environment (or
    equivalent isolated installation), never from ScoreFlow's core environment.
    """

    def __init__(self, config: HomrConfig | None = None) -> None:
        self.config = config or HomrConfig()
        launcher = Path(self.config.executable).name.lower()
        if launcher in {"uv", "uv.exe", "uvx", "uvx.exe"}:
            self.engine_id = f"homr-isolated:{self.config.uv_package_spec}"
        else:
            self.engine_id = f"homr-cli:{Path(self.config.executable).name}"

    @property
    def uses_uv(self) -> bool:
        return Path(self.config.executable).name.lower() in {"uv", "uv.exe"}

    @property
    def uses_uvx(self) -> bool:
        return Path(self.config.executable).name.lower() in {"uvx", "uvx.exe"}

    def resolve_executable(self) -> str | None:
        """Return the configured HOMR, uv or uvx launcher when it is available."""
        return shutil.which(self.config.executable)

    def build_command(self, executable: str, image_path: Path) -> list[str]:
        """Build a shell-free command for either direct HOMR or isolated CPU HOMR."""
        if self.uses_uv:
            return [
                executable,
                "tool", "run",
                "--python", self.config.uv_python,
                "--from", self.config.uv_package_spec,
                "--isolated",
                "homr",
                str(image_path),
            ]
        if self.uses_uvx:
            return [
                executable,
                "--python", self.config.uv_python,
                "--from", self.config.uv_package_spec,
                "--isolated",
                "homr",
                str(image_path),
            ]
        return [executable, str(image_path)]

    def recognize_page(self, page: PageAnalysis) -> MusicPageObservations:
        executable = self.resolve_executable()
        if executable is None:
            raise HomrExecutionError(
                f"HOMR launcher {self.config.executable!r} was not found. "
                "Install uv in the ScoreFlow runtime for isolated CPU mode, or configure "
                "SCOREFLOW_HOMR_EXECUTABLE to a dedicated HOMR/uv launcher."
            )
        with tempfile.TemporaryDirectory(prefix="scoreflow-homr-") as temporary:
            workspace = Path(temporary)
            image_path = workspace / f"page-{page.page_index + 1}.png"
            image_path.write_bytes(page.png_bytes)
            try:
                completed = subprocess.run(
                    self.build_command(executable, image_path),
                    cwd=workspace,
                    capture_output=True,
                    text=True,
                    timeout=self.config.timeout_seconds,
                    check=False,
                )
            except subprocess.TimeoutExpired as exc:
                raise HomrExecutionError(
                    f"HOMR exceeded the {self.config.timeout_seconds}s page timeout"
                ) from exc
            except OSError as exc:
                raise HomrExecutionError(f"Could not start HOMR: {exc}") from exc
            if completed.returncode != 0:
                detail = (completed.stderr or completed.stdout or "no diagnostic output").strip()
                raise HomrExecutionError(f"HOMR exited with code {completed.returncode}: {detail[-2000:]}")
            outputs = sorted(workspace.glob("*.musicxml")) + sorted(workspace.glob("*.xml"))
            if len(outputs) != 1:
                raise HomrExecutionError(
                    f"Expected exactly one HOMR MusicXML output, found {len(outputs)}"
                )
            return _parse_musicxml(outputs[0], page, self.config.attention_radius_px)
