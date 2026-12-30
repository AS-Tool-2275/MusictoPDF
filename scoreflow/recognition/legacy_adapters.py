"""Optional legacy OCR adapter that emits review-first artifacts.

The adapter uses the archive workflow's Tesseract TSV approach but writes into
current ScoreFlow contracts. It does not edit MusicXML, confirm OCR, or feed
unreviewed masks into an OMR engine.
"""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Callable

from PIL import Image

from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence
from scoreflow.recognition.contracts import (
    RecognitionStatus, TextRecognitionArtifact, TextRole, TextSpan,
)


_CHORD = re.compile(
    r"^[A-G](?:#|b)?(?:maj7|M7|m7b5|dim7|sus2|sus4|min7|m7|min|m|dim|aug|7|6|maj|M)?"
    r"(?:/[A-G](?:#|b)?)?$"
)


class LegacyRecognitionUnavailable(RuntimeError):
    """Optional Tesseract executable is unavailable or failed."""


def _tesseract_tsv(
    image: Image.Image,
    *,
    language: str,
    executable: str,
    runner: Callable[..., Any] = subprocess.run,
) -> list[dict[str, Any]]:
    if not shutil.which(executable):
        raise LegacyRecognitionUnavailable(f"Tesseract executable not found: {executable}")
    with tempfile.TemporaryDirectory(prefix="scoreflow_tesseract_") as temp_dir:
        path = Path(temp_dir) / "page.png"
        image.convert("RGB").save(path, format="PNG")
        try:
            process = runner(
                [executable, str(path), "stdout", "-l", language, "--psm", "6", "tsv"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise LegacyRecognitionUnavailable(f"Tesseract could not complete: {exc}") from exc
    if process.returncode:
        raise LegacyRecognitionUnavailable(process.stderr.strip() or "Tesseract returned a non-zero exit status.")
    lines = process.stdout.splitlines()
    if not lines:
        return []
    headers = lines[0].split("\t")
    positions = {name: index for index, name in enumerate(headers)}
    required = {"level", "left", "top", "width", "height", "conf", "text"}
    if not required.issubset(positions):
        raise LegacyRecognitionUnavailable("Unexpected Tesseract TSV schema.")
    output = []
    for line in lines[1:]:
        cells = line.split("\t")
        if len(cells) < len(headers):
            continue
        try:
            if int(cells[positions["level"]]) != 5:
                continue
            value = cells[positions["text"]].strip()
            confidence = float(cells[positions["conf"]])
            left, top = int(cells[positions["left"]]), int(cells[positions["top"]])
            width, height = int(cells[positions["width"]]), int(cells[positions["height"]])
        except (ValueError, IndexError):
            continue
        if value and confidence >= 12 and width > 0 and height > 0:
            output.append({
                "text": value, "confidence": max(0.0, min(1.0, confidence / 100.0)),
                "left": left, "top": top, "width": width, "height": height,
            })
    return output


def _classify_box(box: dict[str, Any], page: Any) -> tuple[TextRole, float, int | None, str]:
    center_y = float(box["top"]) + float(box["height"]) / 2.0
    groups = sorted(page.staff_groups, key=lambda item: min(item.line_y_positions))
    for index, group in enumerate(groups):
        top = float(min(group.line_y_positions))
        bottom = float(max(group.line_y_positions))
        spacing = float(group.spacing_px)
        text = str(box["text"]).strip()
        if top - 3.0 * spacing <= center_y <= top - 0.65 * spacing:
            if _CHORD.fullmatch(text):
                return TextRole.CHORD, 0.65, group.staff_index, "above_staff_chord_lane"
            return TextRole.UNKNOWN, 0.35, group.staff_index, "above_staff_unclassified"
        lane_top = bottom + 1.5 * spacing
        lane_bottom = (
            float(min(groups[index + 1].line_y_positions)) - 4.0 * spacing
            if index + 1 < len(groups)
            else min(float(page.pixel_height), bottom + 8.0 * spacing)
        )
        if lane_top <= center_y <= lane_bottom:
            return TextRole.LYRIC, 0.60, group.staff_index, "below_staff_lyric_lane"
    if center_y <= page.pixel_height * 0.12:
        return TextRole.TITLE, 0.50, None, "upper_page_title_candidate"
    return TextRole.UNKNOWN, 0.25, None, "outside_confident_text_lane"


def recognize_text_with_legacy_tesseract(
    source: Any,
    *,
    language: str = "vie+eng",
    executable: str = "tesseract",
    runner: Callable[..., Any] = subprocess.run,
) -> TextRecognitionArtifact:
    """Recognize text on untouched source rasters and return REVIEW-only spans."""
    spans: list[TextSpan] = []
    order = 0
    for page in source.pages:
        with Image.open(BytesIO(page.png_bytes)) as image:
            boxes = _tesseract_tsv(image, language=language, executable=executable, runner=runner)
        for box in boxes:
            left = max(0, min(page.pixel_width - 1, int(box["left"])))
            top = max(0, min(page.pixel_height - 1, int(box["top"])))
            right = max(left + 1, min(page.pixel_width, int(box["left"] + box["width"])))
            bottom = max(top + 1, min(page.pixel_height, int(box["top"] + box["height"])))
            role, role_confidence, staff_index, reason = _classify_box(box, page)
            bbox = NormalizedBoundingBox(
                x=left / page.pixel_width, y=top / page.pixel_height,
                width=(right - left) / page.pixel_width,
                height=(bottom - top) / page.pixel_height,
            )
            evidence = SourceEvidence(
                source_sha256=source.source_sha256,
                page_image_sha256=page.image_sha256,
                page_index=page.page_index,
                bbox=bbox,
                region_label=reason,
                polygon=(
                    (bbox.x, bbox.y),
                    (bbox.x + bbox.width, bbox.y),
                    (bbox.x + bbox.width, bbox.y + bbox.height),
                    (bbox.x, bbox.y + bbox.height),
                ),
            )
            order += 1
            spans.append(TextSpan(
                span_id=f"legacy-tesseract-p{page.source_page_number}-w{order}",
                text=str(box["text"]),
                role=role,
                confidence=float(box["confidence"]),
                status=RecognitionStatus.REVIEW,
                evidence=evidence,
                source_order=order - 1,
                staff_index=staff_index,
                role_confidence=role_confidence,
                classification_method="legacy_tesseract_tsv_geometry",
                classification_reasons=(reason, "Human review required; no automatic lyric/chord anchoring."),
            ))
    return TextRecognitionArtifact(
        source_sha256=source.source_sha256,
        producer_id="legacy-tesseract-review-adapter",
        spans=tuple(spans),
    )


def propose_omr_masked_pages(
    source: Any,
    text_artifact: TextRecognitionArtifact,
    *,
    minimum_confidence: float = 0.80,
) -> tuple[tuple[bytes, ...], dict[str, Any]]:
    """Create preview-only OMR copies with high-confidence lyric-lane boxes masked.

    These copies are not fed to an OMR engine by this function. The untouched
    source remains authoritative and every mask is reported for human review.
    """
    if source.source_sha256 != text_artifact.source_sha256:
        raise ValueError("Source and Tesseract artifact hashes do not match.")
    masks_by_page: dict[int, list[Any]] = {}
    for span in text_artifact.spans:
        if span.role is not TextRole.LYRIC or span.confidence < minimum_confidence:
            continue
        masks_by_page.setdefault(span.evidence.page_index, []).append(span.evidence.bbox)
    outputs: list[bytes] = []
    page_reports = []
    from PIL import ImageDraw
    for page in source.pages:
        with Image.open(BytesIO(page.png_bytes)) as original:
            image = original.convert("RGB")
        draw = ImageDraw.Draw(image)
        mask_boxes = masks_by_page.get(page.page_index, [])
        for bbox in mask_boxes:
            draw.rectangle((
                int(bbox.x * page.pixel_width), int(bbox.y * page.pixel_height),
                int((bbox.x + bbox.width) * page.pixel_width),
                int((bbox.y + bbox.height) * page.pixel_height),
            ), fill="white")
        buffer = BytesIO()
        image.save(buffer, format="PNG", optimize=True)
        outputs.append(buffer.getvalue())
        page_reports.append({
            "page_index": page.page_index,
            "source_page_number": page.source_page_number,
            "source_image_sha256": page.image_sha256,
            "mask_count": len(mask_boxes),
            "omr_preview_sha256": sha256(buffer.getvalue()).hexdigest(),
            "source_unchanged": True,
            "status": "REVIEW" if mask_boxes else "NO_MASKS_PROPOSED",
        })
    report = {
        "engine": "ScoreFlow Legacy Tesseract OMR Mask Proposal",
        "status": "REVIEW",
        "minimum_ocr_confidence": minimum_confidence,
        "pages": page_reports,
        "safe_use": "Preview copies only; human review required before an external OMR engine consumes them.",
    }
    return tuple(outputs), report
