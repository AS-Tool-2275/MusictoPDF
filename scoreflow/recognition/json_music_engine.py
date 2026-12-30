"""Strict JSON interchange adapter for external OMR engines.

This is a transport adapter, not an OMR model. It allows a separately licensed
or hosted OMR engine to feed page-relative, source-bound observations into the
Python Music Recognition Agent without bypassing its contracts.
"""
from __future__ import annotations

from fractions import Fraction
import json
from typing import Any

from scoreflow.domain.models import (
    Accidental, Clef, ClefSign, Duration, KeySignature, Pitch, TimeSignature,
)
from scoreflow.evidence import NormalizedBoundingBox
from scoreflow.recognition.music_agent import (
    MusicMeasureObservation, MusicPageObservations, MusicSymbolObservation,
)


class MusicEnginePayloadError(ValueError):
    """External OMR JSON is malformed or incompatible with this contract."""


def _fraction(value: Any, field: str) -> Fraction:
    if not isinstance(value, dict) or set(value) != {"numerator", "denominator"}:
        raise MusicEnginePayloadError(f"{field} must contain numerator and denominator")
    numerator, denominator = value["numerator"], value["denominator"]
    if (
        isinstance(numerator, bool) or isinstance(denominator, bool)
        or not isinstance(numerator, int) or not isinstance(denominator, int)
    ):
        raise MusicEnginePayloadError(f"{field} numerator and denominator must be integers")
    try:
        return Fraction(numerator, denominator)
    except (ValueError, TypeError, ZeroDivisionError) as exc:
        raise MusicEnginePayloadError(f"invalid rational value for {field}") from exc


def _bbox(value: Any) -> NormalizedBoundingBox:
    if not isinstance(value, dict):
        raise MusicEnginePayloadError("bbox must be an object")
    try:
        return NormalizedBoundingBox(
            float(value["x"]), float(value["y"]),
            float(value["width"]), float(value["height"]),
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise MusicEnginePayloadError(f"invalid bbox: {exc}") from exc


def _pitch(value: Any) -> Pitch | None:
    if value is None:
        return None
    try:
        alter = _fraction(value.get("alter", {"numerator": 0, "denominator": 1}), "pitch.alter")
        return Pitch(str(value["step"]), int(value["octave"]), alter)
    except (KeyError, TypeError, ValueError) as exc:
        raise MusicEnginePayloadError(f"invalid pitch: {exc}") from exc


def _duration(value: Any) -> Duration | None:
    if value is None:
        return None
    return Duration(_fraction(value, "duration"))


class JSONMusicRecognitionEngine:
    """Validate a JSON OMR export and expose its page observations."""

    def __init__(self, payload: bytes | str, *, expected_source_sha256: str) -> None:
        try:
            raw = json.loads(payload)
        except (TypeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MusicEnginePayloadError(f"invalid JSON payload: {exc}") from exc
        if not isinstance(raw, dict) or raw.get("schema_version") != 1:
            raise MusicEnginePayloadError("schema_version must be 1")
        if raw.get("source_sha256") != expected_source_sha256:
            raise MusicEnginePayloadError("OMR payload belongs to a different source file")
        engine_id = raw.get("engine_id")
        if not isinstance(engine_id, str) or not engine_id.strip():
            raise MusicEnginePayloadError("engine_id is required")
        pages = raw.get("pages")
        if not isinstance(pages, list):
            raise MusicEnginePayloadError("pages must be an array")
        self.engine_id = f"json-bridge:{engine_id}"
        self._pages: dict[int, MusicPageObservations] = {}
        for page in pages:
            if not isinstance(page, dict):
                raise MusicEnginePayloadError("each page must be an object")
            try:
                page_index = int(page["page_index"])
                page_hash = str(page["page_image_sha256"])
                symbols = tuple(self._symbol(page_index, item) for item in page.get("symbols", []))
                measures = tuple(self._measure(page_index, item) for item in page.get("measures", []))
                observation = MusicPageObservations(
                    page_index, page_hash, symbols, measures,
                    tuple(str(item) for item in page.get("warnings", [])),
                )
            except (KeyError, TypeError, ValueError) as exc:
                if isinstance(exc, MusicEnginePayloadError):
                    raise
                raise MusicEnginePayloadError(f"invalid page observation: {exc}") from exc
            if page_index in self._pages:
                raise MusicEnginePayloadError("duplicate page_index")
            self._pages[page_index] = observation

    @staticmethod
    def _symbol(page_index: int, value: dict[str, Any]) -> MusicSymbolObservation:
        if not isinstance(value, dict):
            raise MusicEnginePayloadError("symbol must be an object")
        try:
            return MusicSymbolObservation(
                page_index=page_index,
                bbox=_bbox(value["bbox"]),
                polygon=tuple(tuple(map(float, point)) for point in value.get("polygon", [])),
                confidence=float(value["confidence"]),
                staff_index=int(value["staff_index"]),
                source_order=int(value["source_order"]),
                pitch=_pitch(value.get("pitch")),
                duration=_duration(value.get("duration")),
                is_rest=bool(value.get("is_rest", False)),
                voice=str(value.get("voice", "1")),
                onset=_fraction(value.get("onset", {"numerator": 0, "denominator": 1}), "onset"),
                accidental=(Accidental(value["accidental"]) if value.get("accidental") else None),
                notated_type=value.get("notated_type"),
                dots=int(value.get("dots", 0)),
                tie_start=bool(value.get("tie_start", False)),
                tie_stop=bool(value.get("tie_stop", False)),
                beam_group_id=value.get("beam_group_id"),
                beams=tuple((str(item["group_id"]), int(item.get("level", 1)), str(item["state"])) for item in value.get("beams", [])),
                chord_tone=bool(value.get("chord_tone", False)),
                measure_number=(str(value["measure_number"]) if value.get("measure_number") is not None else None),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise MusicEnginePayloadError(f"invalid music symbol: {exc}") from exc

    @staticmethod
    def _measure(page_index: int, value: dict[str, Any]) -> MusicMeasureObservation:
        if not isinstance(value, dict):
            raise MusicEnginePayloadError("measure must be an object")
        try:
            time = value.get("time_signature")
            key = value.get("key_signature")
            clef = value.get("clef")
            return MusicMeasureObservation(
                page_index=page_index,
                measure_number=str(value["measure_number"]),
                staff_index=int(value["staff_index"]),
                source_order=int(value["source_order"]),
                bbox=_bbox(value["bbox"]),
                confidence=float(value["confidence"]),
                time_signature=(TimeSignature(int(time["numerator"]), int(time["denominator"]), time.get("symbol")) if time else None),
                key_signature=(KeySignature(int(key["fifths"]), str(key.get("mode", "major"))) if key else None),
                clef=(Clef(ClefSign(clef["sign"]), int(clef["line"]), int(clef.get("octave_change", 0))) if clef else None),
                polygon=tuple(tuple(map(float, point)) for point in value.get("polygon", [])),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise MusicEnginePayloadError(f"invalid measure observation: {exc}") from exc

    def recognize_page(self, page):
        try:
            result = self._pages[page.page_index]
        except KeyError as exc:
            raise MusicEnginePayloadError(f"OMR payload has no page {page.page_index}") from exc
        return result
