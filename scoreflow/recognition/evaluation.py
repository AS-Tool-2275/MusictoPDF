"""Deterministic evaluation against human-confirmed text recognition artifacts."""
from __future__ import annotations

from dataclasses import dataclass
import unicodedata

from scoreflow.recognition.contracts import (
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
    TextSpan,
)


def _iou(left: TextSpan, right: TextSpan) -> float:
    a, b = left.evidence.bbox, right.evidence.bbox
    x1, y1 = max(a.x, b.x), max(a.y, b.y)
    x2, y2 = min(a.x + a.width, b.x + b.width), min(a.y + a.height, b.y + b.height)
    intersection = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = a.width * a.height + b.width * b.height - intersection
    return 0.0 if union <= 0 else intersection / union


def _text_key(value: str) -> str:
    # Canonical Unicode composition only. Do not autocorrect, remove accents,
    # normalize punctuation or change case during an accuracy evaluation.
    return unicodedata.normalize("NFC", value)


@dataclass(frozen=True, slots=True)
class TextRecognitionMatch:
    reference_span_id: str
    predicted_span_id: str
    bbox_iou: float
    text_exact: bool
    role_exact: bool


@dataclass(frozen=True, slots=True)
class TextRecognitionEvaluation:
    source_sha256: str
    reference_count: int
    predicted_count: int
    matches: tuple[TextRecognitionMatch, ...]
    unmatched_reference_ids: tuple[str, ...]
    unmatched_prediction_ids: tuple[str, ...]
    detection_precision: float
    detection_recall: float
    detection_f1: float
    text_exact_accuracy: float
    role_accuracy: float

    def to_dict(self) -> dict[str, object]:
        return {
            "source_sha256": self.source_sha256,
            "reference_count": self.reference_count,
            "predicted_count": self.predicted_count,
            "matched_count": len(self.matches),
            "unmatched_reference_ids": list(self.unmatched_reference_ids),
            "unmatched_prediction_ids": list(self.unmatched_prediction_ids),
            "detection_precision": self.detection_precision,
            "detection_recall": self.detection_recall,
            "detection_f1": self.detection_f1,
            "text_exact_accuracy": self.text_exact_accuracy,
            "role_accuracy": self.role_accuracy,
            "text_exact_count": sum(match.text_exact for match in self.matches),
            "role_exact_count": sum(match.role_exact for match in self.matches),
            "matches": [
                {
                    "reference_span_id": item.reference_span_id,
                    "predicted_span_id": item.predicted_span_id,
                    "bbox_iou": item.bbox_iou,
                    "text_exact": item.text_exact,
                    "role_exact": item.role_exact,
                }
                for item in self.matches
            ],
        }


def evaluate_text_recognition(
    reference: TextRecognitionArtifact,
    predicted: TextRecognitionArtifact,
    *,
    minimum_bbox_iou: float = 0.50,
) -> TextRecognitionEvaluation:
    """Evaluate one-to-one region matches, exact text and semantic role.

    Reference spans must be human-confirmed and semantically labelled. The
    matching is geometry-first and deterministic, so missed detections remain
    false negatives and extra detections remain false positives.
    """
    if reference.source_sha256 != predicted.source_sha256:
        raise ValueError("Reference and predicted artifacts must use the same source hash")
    reference_page_hashes = {
        span.evidence.page_index: span.evidence.page_image_sha256 for span in reference.spans
    }
    predicted_page_hashes = {
        span.evidence.page_index: span.evidence.page_image_sha256 for span in predicted.spans
    }
    for page_index in set(reference_page_hashes) & set(predicted_page_hashes):
        if reference_page_hashes[page_index] != predicted_page_hashes[page_index]:
            raise ValueError("Reference and predicted artifacts must use the same page-raster hash")
    if not 0.0 < minimum_bbox_iou <= 1.0:
        raise ValueError("minimum_bbox_iou must be in (0, 1]")
    for span in reference.spans:
        if span.status is not RecognitionStatus.CONFIRMED or span.role is TextRole.UNKNOWN:
            raise ValueError("Reference spans must be human-confirmed and have a known role")

    pairs = []
    for ref_index, ref_span in enumerate(reference.spans):
        for pred_index, pred_span in enumerate(predicted.spans):
            if ref_span.evidence.page_index != pred_span.evidence.page_index:
                continue
            score = _iou(ref_span, pred_span)
            if score >= minimum_bbox_iou:
                pairs.append((score, ref_index, pred_index))
    pairs.sort(key=lambda item: (-item[0], item[1], item[2]))

    used_refs: set[int] = set()
    used_predictions: set[int] = set()
    matches = []
    for score, ref_index, pred_index in pairs:
        if ref_index in used_refs or pred_index in used_predictions:
            continue
        ref_span, pred_span = reference.spans[ref_index], predicted.spans[pred_index]
        used_refs.add(ref_index)
        used_predictions.add(pred_index)
        matches.append(TextRecognitionMatch(
            reference_span_id=ref_span.span_id,
            predicted_span_id=pred_span.span_id,
            bbox_iou=score,
            text_exact=_text_key(ref_span.text) == _text_key(pred_span.text),
            role_exact=ref_span.role is pred_span.role,
        ))

    reference_count, predicted_count = len(reference.spans), len(predicted.spans)
    matched_count = len(matches)
    precision = matched_count / predicted_count if predicted_count else 0.0
    recall = matched_count / reference_count if reference_count else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    text_accuracy = (
        sum(item.text_exact for item in matches) / matched_count if matched_count else 0.0
    )
    role_accuracy = (
        sum(item.role_exact for item in matches) / matched_count if matched_count else 0.0
    )
    return TextRecognitionEvaluation(
        source_sha256=reference.source_sha256,
        reference_count=reference_count,
        predicted_count=predicted_count,
        matches=tuple(matches),
        unmatched_reference_ids=tuple(
            span.span_id for i, span in enumerate(reference.spans) if i not in used_refs
        ),
        unmatched_prediction_ids=tuple(
            span.span_id for i, span in enumerate(predicted.spans) if i not in used_predictions
        ),
        detection_precision=precision,
        detection_recall=recall,
        detection_f1=f1,
        text_exact_accuracy=text_accuracy,
        role_accuracy=role_accuracy,
    )
