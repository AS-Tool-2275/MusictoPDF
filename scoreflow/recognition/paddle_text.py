"""PaddleOCR adapter for evidence-backed Vietnamese text candidates.

The heavy OCR runtime is optional. The adapter is testable with an injected
pipeline so core CI does not download model weights.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
import json
import re
from io import BytesIO
from typing import Any

import numpy as np
from PIL import Image

from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence
from scoreflow.recognition.contracts import (
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
    TextSpan,
)
from scoreflow.source.models import SourceAnalysis


@dataclass(frozen=True, slots=True)
class PaddleTextOCRConfig:
    language: str = "vi"
    ocr_version: str = "PP-OCRv6"
    device: str = "cpu"
    producer_id: str = "paddleocr-3.8.0-ppocrv6-vi"

    def __post_init__(self) -> None:
        if not self.language.strip():
            raise ValueError("language must not be empty")
        if self.device != "cpu" and re.fullmatch(r"gpu(?::\d+)?", self.device) is None:
            raise ValueError("device must be cpu, gpu, or gpu:<index>")
        if not self.producer_id.strip():
            raise ValueError("producer_id must not be empty")


def _as_mapping(result: Any) -> Mapping[str, Any]:
    if isinstance(result, Mapping):
        payload: Any = result
    else:
        payload = getattr(result, "json", None)
        if callable(payload):
            payload = payload()
        if isinstance(payload, str):
            payload = json.loads(payload)
    if not isinstance(payload, Mapping):
        raise ValueError("PaddleOCR returned an unsupported result object")
    nested = payload.get("res")
    return nested if isinstance(nested, Mapping) else payload


class PaddleTextRecognitionEngine:
    """Run Vietnamese OCR and retain every non-empty span for later review.

    OCR only supplies text and geometry. It deliberately does not guess whether
    a span is a title, chord, lyric, verse marker, or credit; raw spans stay
    UNKNOWN/REVIEW until a separate semantic classifier provides evidence.
    """

    def __init__(
        self,
        pipeline: Any | None = None,
        *,
        config: PaddleTextOCRConfig | None = None,
    ) -> None:
        self.config = config or PaddleTextOCRConfig()
        self._pipeline = pipeline if pipeline is not None else self._build_pipeline()

    def _build_pipeline(self) -> Any:
        try:
            from paddleocr import PaddleOCR
        except ImportError as exc:
            raise RuntimeError(
                "Vietnamese OCR is optional. Install PaddlePaddle 3.2.0 from its "
                "official CPU wheel index and then install requirements-recognition.txt."
            ) from exc

        return PaddleOCR(
            lang=self.config.language,
            ocr_version=self.config.ocr_version,
            device=self.config.device,
            engine="paddle",
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )

    @staticmethod
    def _image_array(page_png: bytes) -> np.ndarray:
        with Image.open(BytesIO(page_png)) as image:
            rgb = np.asarray(image.convert("RGB"), dtype=np.uint8)
        # PaddleOCR's image input follows the OpenCV BGR convention.
        return np.ascontiguousarray(rgb[:, :, ::-1])

    @staticmethod
    def _result_items(result: Any) -> list[Any]:
        if result is None:
            return []
        if isinstance(result, Mapping) or hasattr(result, "json"):
            return [result]
        return list(result)

    def recognize(self, source: SourceAnalysis) -> TextRecognitionArtifact:
        if source.status != "PASS":
            raise ValueError("Text recognition requires an accepted SourceAnalysis")
        spans: list[TextSpan] = []
        source_order = 0

        for page in source.pages:
            image_array = self._image_array(page.png_bytes)
            raw_results = self._pipeline.predict(image_array)
            for raw_result in self._result_items(raw_results):
                data = _as_mapping(raw_result)
                raw_texts = data.get("rec_texts")
                raw_scores = data.get("rec_scores")
                raw_polygons = data.get("rec_polys")
                if raw_polygons is None:
                    raw_polygons = data.get("dt_polys")

                texts = [] if raw_texts is None else list(raw_texts)
                scores = [] if raw_scores is None else list(raw_scores)
                if raw_polygons is None:
                    if texts:
                        raise ValueError("PaddleOCR text results do not include source polygons")
                    continue
                polygons = list(raw_polygons)
                if len(texts) != len(polygons):
                    raise ValueError("PaddleOCR text and polygon counts do not match")
                if scores and len(scores) != len(texts):
                    raise ValueError("PaddleOCR text and confidence counts do not match")

                page_order: list[tuple[float, float, int, str, float, float, float, tuple[tuple[float, float], ...]]] = []
                for index, (text, polygon) in enumerate(zip(texts, polygons)):
                    value = str(text).strip()
                    if not value:
                        continue
                    score = float(scores[index]) if scores else 0.0
                    if not np.isfinite(score) or not 0.0 <= score <= 1.0:
                        raise ValueError("PaddleOCR returned an invalid confidence score")
                    points = np.asarray(polygon, dtype=float)
                    if points.ndim != 2 or points.shape[1] != 2 or points.shape[0] < 4:
                        raise ValueError("PaddleOCR returned an invalid text polygon")
                    if not np.isfinite(points).all():
                        raise ValueError("PaddleOCR returned non-finite polygon coordinates")
                    clipped_points = np.clip(
                        points,
                        (0.0, 0.0),
                        (float(page.pixel_width), float(page.pixel_height)),
                    )
                    left = float(np.min(clipped_points[:, 0]))
                    top = float(np.min(clipped_points[:, 1]))
                    right = float(np.max(clipped_points[:, 0]))
                    bottom = float(np.max(clipped_points[:, 1]))
                    if right <= left or bottom <= top:
                        continue
                    polygon_points = tuple(
                        (float(point[0]), float(point[1])) for point in clipped_points
                    )
                    page_order.append((top, left, index, value, score, right, bottom, polygon_points))

                page_order.sort(key=lambda item: (item[0], item[1], item[2]))
                for top, left, _index, value, score, right, bottom, polygon_points in page_order:
                    if page.pixel_width <= 0 or page.pixel_height <= 0:
                        raise ValueError("Source page dimensions must be positive for OCR geometry")
                    bbox = NormalizedBoundingBox(
                        x=left / page.pixel_width,
                        y=top / page.pixel_height,
                        width=(right - left) / page.pixel_width,
                        height=(bottom - top) / page.pixel_height,
                    )
                    normalized_polygon = tuple(
                        (
                            float(point[0]) / page.pixel_width,
                            float(point[1]) / page.pixel_height,
                        )
                        for point in polygon_points
                    )
                    evidence = SourceEvidence(
                        source_sha256=source.source_sha256,
                        page_image_sha256=page.image_sha256,
                        page_index=page.page_index,
                        bbox=bbox,
                        region_label="paddleocr-unclassified-text",
                        polygon=normalized_polygon,
                    )
                    spans.append(
                        TextSpan(
                            span_id=f"page-{page.page_index:04d}-text-{source_order:06d}",
                            text=value,
                            role=TextRole.UNKNOWN,
                            confidence=score,
                            status=RecognitionStatus.REVIEW,
                            evidence=evidence,
                            source_order=source_order,
                        )
                    )
                    source_order += 1

        return TextRecognitionArtifact(
            source_sha256=source.source_sha256,
            producer_id=self.config.producer_id,
            spans=tuple(spans),
        )
