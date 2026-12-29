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


_IMG_POS = re.compile(r"imgpos:\\s*(-?\\d+)\\s*,\\s*(-?\\d+)")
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

    def __post_init__(self) -> None:
        if not self.executable.strip():
            raise ValueError("HOMR executable must not be empty")
        if self.timeout_seconds < 1:
            raise ValueError("timeout_seconds must be positive")
        if self.attention_radius_px < 1:
            raise ValueError("attention_radius_px must be positive")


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

    observations: list[MusicSymbolObservation] = []
    warnings = [
        "HOMR does not provide calibrated per-symbol confidence; confidence=0.0 is an unknown sentinel.",
        "HOMR imgpos values are approximate attention points, not pixel-exact notehead geometry.",
        "MusicXML features not represented by the ScoreFlow observation contract are not inferred.",
    ]
    source_order = 0
    parts = [node for node in root if _tag(node) == "part"]
    if not parts:
        raise HomrExecutionError("HOMR MusicXML contains no part")

    for part in parts:
        for measure in (node for node in part if _tag(node) == "measure"):
            divisions = 1
            attributes = next((node for node in measure if _tag(node) == "attributes"), None)
            if attributes is not None:
                divisions_text = _child_text(attributes, "divisions", "1")
                divisions = int(divisions_text or "1")
                if divisions <= 0:
                    raise HomrExecutionError("MusicXML divisions must be positive")

            cursors: dict[tuple[str, str], Fraction] = {}
            last_onset: dict[tuple[str, str], Fraction] = {}
            pending_position: tuple[int, int] | None = None
            for item in measure:
                if item.tag is ET.Comment:
                    match = _IMG_POS.search(item.text or "")
                    if match:
                        pending_position = (int(match.group(1)), int(match.group(2)))
                    continue

                kind = _tag(item)
                if kind in {"backup", "forward"}:
                    amount = _child_text(item, "duration", "0")
                    delta = Fraction(int(amount or "0"), divisions)
                    # Backup/forward affects MusicXML's shared measure cursor.
                    # Preserve conservative per-voice onset tracking by adjusting
                    # all currently active voice cursors equally.
                    for key in tuple(cursors):
                        cursors[key] = max(Fraction(0), cursors[key] + (delta if kind == "forward" else -delta))
                    continue
                if kind != "note":
                    continue

                staff = _child_text(item, "staff", "1") or "1"
                voice = _child_text(item, "voice", "1") or "1"
                key = (staff, voice)
                is_chord = any(_tag(child) == "chord" for child in item)
                onset = last_onset.get(key, cursors.get(key, Fraction(0))) if is_chord else cursors.get(key, Fraction(0))
                duration_text = _child_text(item, "duration")
                duration = (
                    Duration(Fraction(int(duration_text), divisions))
                    if duration_text is not None else None
                )
                if duration is not None and not is_chord:
                    cursors[key] = onset + duration.quarter_units
                if not is_chord:
                    last_onset[key] = onset

                rest = any(_tag(child) == "rest" for child in item)
                pitch_node = next((node for node in item if _tag(node) == "pitch"), None)
                pitch = None
                if pitch_node is not None:
                    step = _child_text(pitch_node, "step")
                    octave = _child_text(pitch_node, "octave")
                    alter = _child_text(pitch_node, "alter", "0")
                    if step and octave is not None:
                        pitch = Pitch(step, int(octave), _fraction_text(alter or "0", "pitch alter"))
                if rest and duration is None:
                    warnings.append(f"Skipped duration-less rest in measure {measure.get('number', '?')}.")
                    pending_position = None
                    continue
                if not rest and pitch is None and duration is None:
                    pending_position = None
                    continue

                if pending_position is None:
                    warnings.append(
                        f"Skipped event without HOMR imgpos in measure {measure.get('number', '?')}."
                    )
                    continue
                bbox = _normalized_point_box(*pending_position, page, radius)
                accidental_name = _child_text(item, "accidental")
                accidental = _ACCIDENTALS.get(accidental_name or "")
                ties = [node.get("type") for node in item if _tag(node) == "tie"]
                beam = next((node.text for node in item if _tag(node) == "beam" and node.text), None)
                notated_type = _child_text(item, "type")
                dots = sum(1 for node in item if _tag(node) == "dot")
                observations.append(MusicSymbolObservation(
                    page_index=page.page_index,
                    bbox=bbox,
                    confidence=0.0,
                    staff_index=max(1, int(staff)),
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
                    beam_group_id=(f"staff-{staff}-voice-{voice}-measure-{measure.get('number', '?')}" if beam else None),
                    measure_number=measure.get("number"),
                ))
                source_order += 1
                pending_position = None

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
        self.engine_id = f"homr-cli:{Path(self.config.executable).name}"

    def recognize_page(self, page: PageAnalysis) -> MusicPageObservations:
        executable = shutil.which(self.config.executable)
        if executable is None:
            raise HomrExecutionError(
                f"HOMR executable {self.config.executable!r} was not found. "
                "Install HOMR in a separate Python 3.11/3.12 environment and configure its executable path."
            )
        with tempfile.TemporaryDirectory(prefix="scoreflow-homr-") as temporary:
            workspace = Path(temporary)
            image_path = workspace / f"page-{page.page_index + 1}.png"
            image_path.write_bytes(page.png_bytes)
            try:
                completed = subprocess.run(
                    [executable, str(image_path)],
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
