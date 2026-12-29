"""Human-reference evaluation for music symbol recognition."""
from __future__ import annotations

from dataclasses import dataclass

from scoreflow.recognition.contracts import MusicRecognitionArtifact, NoteCandidate, RecognitionStatus


@dataclass(frozen=True, slots=True)
class MusicRecognitionEvaluation:
    true_positive: int
    false_positive: int
    false_negative: int
    precision: float
    recall: float
    f1: float
    matched_events: int
    pitch_accuracy: float | None
    duration_accuracy: float | None
    rest_accuracy: float | None
    unmatched_reference_ids: tuple[str, ...]
    unmatched_prediction_ids: tuple[str, ...]


def _iou(first, second) -> float:
    ax1, ay1 = first.x, first.y
    ax2, ay2 = ax1 + first.width, ay1 + first.height
    bx1, by1 = second.x, second.y
    bx2, by2 = bx1 + second.width, by1 + second.height
    width = max(0.0, min(ax2, bx2) - max(ax1, bx1))
    height = max(0.0, min(ay2, by2) - max(ay1, by1))
    intersection = width * height
    union = first.width * first.height + second.width * second.height - intersection
    return intersection / union if union > 0 else 0.0


def evaluate_music_recognition(
    reference: MusicRecognitionArtifact,
    predicted: MusicRecognitionArtifact,
    *,
    iou_threshold: float = 0.5,
) -> MusicRecognitionEvaluation:
    """Match events by page/staff and geometry, then score symbolic semantics."""
    if reference.source_sha256 != predicted.source_sha256:
        raise ValueError("reference and prediction must share the same source SHA-256")
    if not 0.0 < iou_threshold <= 1.0:
        raise ValueError("iou_threshold must be in (0, 1]")
    if any(item.status is not RecognitionStatus.CONFIRMED for item in reference.candidates):
        raise ValueError("all reference music events must be human-confirmed")

    refs = list(reference.candidates)
    preds = list(predicted.candidates)
    pairs: list[tuple[NoteCandidate, NoteCandidate]] = []
    used: set[int] = set()
    for ref in refs:
        options = [
            (_iou(ref.evidence.bbox, pred.evidence.bbox), index, pred)
            for index, pred in enumerate(preds)
            if index not in used
            and ref.evidence.page_index == pred.evidence.page_index
            and ref.staff_index == pred.staff_index
        ]
        if not options:
            continue
        score, index, pred = max(options, key=lambda item: item[0])
        if score >= iou_threshold:
            used.add(index)
            pairs.append((ref, pred))

    tp = len(pairs)
    fp = len(preds) - tp
    fn = len(refs) - tp
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    pitch_scores = [
        ref.pitch == pred.pitch
        for ref, pred in pairs
        if not ref.is_rest and not pred.is_rest and ref.pitch is not None and pred.pitch is not None
    ]
    duration_scores = [
        ref.duration == pred.duration
        for ref, pred in pairs
        if ref.duration is not None and pred.duration is not None
    ]
    rest_scores = [ref.is_rest == pred.is_rest for ref, pred in pairs]
    return MusicRecognitionEvaluation(
        true_positive=tp,
        false_positive=fp,
        false_negative=fn,
        precision=precision,
        recall=recall,
        f1=f1,
        matched_events=tp,
        pitch_accuracy=(sum(pitch_scores) / len(pitch_scores)) if pitch_scores else None,
        duration_accuracy=(sum(duration_scores) / len(duration_scores)) if duration_scores else None,
        rest_accuracy=(sum(rest_scores) / len(rest_scores)) if rest_scores else None,
        unmatched_reference_ids=tuple(ref.event_id for ref in refs if not any(ref is pair[0] for pair in pairs)),
        unmatched_prediction_ids=tuple(preds[index].event_id for index in range(len(preds)) if index not in used),
    )
