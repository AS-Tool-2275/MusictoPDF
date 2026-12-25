#!/usr/bin/env python3
"""Bootstrap the ScoreFlow Cloud UI from its pinned runtime bundle."""
from __future__ import annotations

import base64
import hashlib
import io
import os
import runpy
import shutil
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

from runtime_imports import load_runtime_module

UI_SOURCE = ROOT / "scoreflow_ui.py"
QA_SOURCE = ROOT / "musicxml_qa.py"
SOURCE_PREPROCESSOR = ROOT / "source_preprocessor.py"
LYRICS_OCR = ROOT / "lyrics_ocr.py"
PDF_VISUAL_QA = ROOT / "pdf_visual_qa.py"
CHORD_OCR = ROOT / "chord_ocr.py"
SOURCE_METADATA = ROOT / "source_metadata.py"
SPACING_OPTIMIZER = ROOT / "scoreflow_spacing_optimizer.py"
MANUAL_MERGE = ROOT / "scoreflow_manual_merge.py"
DIRECT_VEROVIO = ROOT / "scoreflow_direct_verovio.py"
OMR_REST_RECONCILE = ROOT / "omr_rest_reconcile.py"
OMR_LAYOUT_PRESERVE = ROOT / "omr_layout_preserve.py"
MUSICXML_THEORY_QA = ROOT / "musicxml_theory_qa.py"
SCORE_LAYOUT_CONTROLLER = ROOT / "scoreflow_layout_controller.py"
PARTS = [ROOT / ".runtime_bundle" / f"part{i:02d}.txt" for i in range(12)]

try:
    if not UI_SOURCE.is_file():
        raise FileNotFoundError("scoreflow_ui.py is missing.")
    if not QA_SOURCE.is_file():
        raise FileNotFoundError("musicxml_qa.py is missing.")
    for required in (SOURCE_PREPROCESSOR, LYRICS_OCR, PDF_VISUAL_QA, CHORD_OCR, SOURCE_METADATA, SPACING_OPTIMIZER, MANUAL_MERGE, DIRECT_VEROVIO, OMR_REST_RECONCILE, OMR_LAYOUT_PRESERVE, MUSICXML_THEORY_QA, SCORE_LAYOUT_CONTROLLER):
        if not required.is_file():
            raise FileNotFoundError(f"{required.name} is missing.")
    missing = [p.name for p in PARTS if not p.is_file()]
    if missing:
        raise FileNotFoundError(f"Runtime bundle parts are missing: {', '.join(missing)}")

    encoded = "".join(p.read_text(encoding="ascii").strip() for p in PARTS)
    archive_bytes = base64.b64decode(encoded, validate=True)
    digest = hashlib.sha256(archive_bytes).hexdigest()[:20]

    cache_root = Path(tempfile.gettempdir()) / f"scoreflow_runtime_{digest}"
    package_root = cache_root / "ScoreFlow_CommunityCloud_1_6_0"
    sentinel = package_root / "core" / "score_reader_omr.py"

    if not sentinel.is_file():
        staging = Path(tempfile.mkdtemp(prefix="scoreflow_unpack_"))
        try:
            with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
                for name in archive.namelist():
                    member = Path(name)
                    if member.is_absolute() or ".." in member.parts:
                        raise ValueError(f"Unsafe path in runtime bundle: {name}")
                archive.extractall(staging)
            extracted = staging / "ScoreFlow_CommunityCloud_1_6_0"
            if not (extracted / "core" / "score_reader_omr.py").is_file():
                raise RuntimeError("Runtime bundle is incomplete.")
            cache_root.mkdir(parents=True, exist_ok=True)
            if package_root.exists():
                shutil.rmtree(package_root)
            os.replace(extracted, package_root)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    runtime_ui = package_root / "scoreflow_ui.py"
    shutil.copyfile(UI_SOURCE, runtime_ui)
    shutil.copyfile(QA_SOURCE, package_root / "musicxml_qa.py")
    shutil.copyfile(SOURCE_PREPROCESSOR, package_root / "source_preprocessor.py")
    shutil.copyfile(LYRICS_OCR, package_root / "lyrics_ocr.py")
    shutil.copyfile(PDF_VISUAL_QA, package_root / "pdf_visual_qa.py")
    shutil.copyfile(CHORD_OCR, package_root / "chord_ocr.py")
    shutil.copyfile(SOURCE_METADATA, package_root / "source_metadata.py")
    shutil.copyfile(SPACING_OPTIMIZER, package_root / "scoreflow_spacing_optimizer.py")
    shutil.copyfile(MANUAL_MERGE, package_root / "scoreflow_manual_merge.py")
    shutil.copyfile(DIRECT_VEROVIO, package_root / "scoreflow_direct_verovio.py")
    shutil.copyfile(OMR_REST_RECONCILE, package_root / "omr_rest_reconcile.py")
    shutil.copyfile(OMR_LAYOUT_PRESERVE, package_root / "omr_layout_preserve.py")
    shutil.copyfile(MUSICXML_THEORY_QA, package_root / "musicxml_theory_qa.py")
    shutil.copyfile(SCORE_LAYOUT_CONTROLLER, package_root / "scoreflow_layout_controller.py")
    sys.path.insert(0, str(package_root / "core"))
    sys.path.insert(0, str(package_root))

    # Streamlit reruns this bootstrap in a persistent interpreter. Evict every
    # copied ScoreFlow module so imports cannot resolve to an older cached
    # module left over from a previous run/deployment.
    runtime_module_names = (
        "musicxml_qa",
        "source_preprocessor",
        "lyrics_ocr",
        "pdf_visual_qa",
        "chord_ocr",
        "source_metadata",
        "scoreflow_spacing_optimizer",
        "scoreflow_manual_merge",
        "scoreflow_direct_verovio",
        "omr_rest_reconcile",
        "omr_layout_preserve",
        "musicxml_theory_qa",
        "scoreflow_layout_controller",
    )
    for module_name in runtime_module_names:
        sys.modules.pop(module_name, None)

    # Preload source_preprocessor explicitly before chord_ocr imports it.
    # Dataclasses evaluates postponed annotations by looking up the defining
    # module in sys.modules; this guarantees the module is registered before
    # its @dataclass classes execute in the extracted runtime bundle.
    load_runtime_module(
        "source_preprocessor",
        package_root / "source_preprocessor.py",
        required_symbols=("detect_staff_bands", "preprocess_inputs_for_omr"),
    )

    # Load the chord module from the exact just-copied file and validate the
    # API imported by scoreflow_ui.py before rendering the application.
    load_runtime_module(
        "chord_ocr",
        package_root / "chord_ocr.py",
        required_symbols=(
            "recover_chords_from_source",
            "normalize_musicxml_chord_display",
        ),
    )
    runpy.run_path(str(runtime_ui), run_name="__main__")
except Exception as exc:
    st.error("ScoreFlow could not start. Check the runtime bundle and installed dependencies.")
    st.exception(exc)
    st.stop()
