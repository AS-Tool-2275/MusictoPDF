"""Bundled Bravura font and SMuFL metadata access for ScoreFlow."""
from __future__ import annotations

import base64
import json
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import ImageFont

_REPO_ROOT = Path(__file__).resolve().parents[2]
_FONT_B64 = _REPO_ROOT / "assets" / "fonts" / "Bravura.otf.base64"
_METADATA = _REPO_ROOT / "assets" / "fonts" / "Bravura.json"


class FontAssetError(RuntimeError):
    """Raised when bundled notation font assets are missing or invalid."""


@lru_cache(maxsize=1)
def load_default_font_bytes() -> bytes:
    if not _FONT_B64.is_file():
        raise FontAssetError(f"Bundled Bravura font asset is missing: {_FONT_B64}")
    try:
        # The base64 file may be wrapped across lines in the repository.
        encoded = "".join(_FONT_B64.read_text(encoding="ascii").split())
        raw = base64.b64decode(encoded, validate=True)
        ImageFont.truetype(BytesIO(raw), 32)
    except (OSError, ValueError) as exc:
        raise FontAssetError("Bundled Bravura font is invalid or unreadable.") from exc
    return raw


@lru_cache(maxsize=1)
def load_default_metadata() -> dict[str, Any]:
    if not _METADATA.is_file():
        raise FontAssetError(f"Bundled Bravura metadata is missing: {_METADATA}")
    try:
        metadata = json.loads(_METADATA.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise FontAssetError("Bundled Bravura metadata is invalid.") from exc
    if metadata.get("fontName") != "Bravura" or not isinstance(metadata.get("glyphsWithAnchors"), dict):
        raise FontAssetError("Bundled SMuFL metadata does not describe Bravura.")
    return metadata


def validate_font_assets() -> dict[str, Any]:
    """Load and cross-check the bundled font and metadata before rendering."""
    load_default_font_bytes()
    metadata = load_default_metadata()
    required = tuple(
        f"flag{suffix}{direction}"
        for suffix in ("8th", "16th", "32nd", "64th")
        for direction in ("Up", "Down")
    )
    missing = [name for name in required if name not in metadata["glyphsWithAnchors"]]
    if missing:
        raise FontAssetError("Bravura metadata is missing required flag anchors: " + ", ".join(missing))
    return metadata
