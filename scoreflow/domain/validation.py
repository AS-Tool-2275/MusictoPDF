"""Read-only semantic validation for canonical scores.

Validation never repairs notation. It reports issues for an explicit review
or rejection decision by the orchestrator.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from .models import ScoreDocument

ValidationStatus = Literal["PASS", "REVIEW", "FAIL"]


@dataclass(frozen=True, slots=True)
class ValidationIssue:
    code: str
    message: str
    severity: Literal["REVIEW", "FAIL"]
    event_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ScoreValidationReport:
    status: ValidationStatus
    issues: tuple[ValidationIssue, ...]

    @property
    def passed(self) -> bool:
        return self.status == "PASS"


def validate_score(score: ScoreDocument) -> ScoreValidationReport:
    """Validate cross-measure event semantics without changing the score."""
    issues: list[ValidationIssue] = []
    event_map = {
        event.event_id: (measure_index, event_index, measure, event)
        for measure_index, measure in enumerate(score.measures)
        for event_index, event in enumerate(measure.events)
    }
    pending_ties: dict[tuple[str, int], list[tuple[str, object]]] = {}
    ordered_events = sorted(
        (
            (measure_index, event_index, measure, event)
            for measure_index, measure in enumerate(score.measures)
            for event_index, event in enumerate(measure.events)
        ),
        key=lambda item: (item[0], item[3].onset, item[3].staff, item[3].voice, item[1]),
    )
    for _measure_index, _event_index, _measure, event in ordered_events:
        key = (event.voice, event.staff)
        active = pending_ties.setdefault(key, [])
        if event.tie_stop:
            matching_index = next(
                (index for index, (_start_id, start_event) in enumerate(active)
                 if start_event.pitch == event.pitch),
                None,
            )
            if matching_index is not None:
                active.pop(matching_index)
            elif active:
                start_id, start_event = active.pop(0)
                issues.append(ValidationIssue(
                    "TIE_PITCH_MISMATCH",
                    f"Tie '{start_id}' to '{event.event_id}' connects different pitches.",
                    "FAIL", (start_id, event.event_id),
                ))
            else:
                issues.append(ValidationIssue(
                    "TIE_WITHOUT_START",
                    f"Tie stop '{event.event_id}' has no preceding tie start in the same voice/staff.",
                    "REVIEW", (event.event_id,),
                ))
        if event.tie_start:
            active.append((event.event_id, event))

    for (voice, staff), starts in pending_ties.items():
        for event_id, _event in starts:
            issues.append(ValidationIssue(
                "TIE_WITHOUT_STOP",
                f"Tie start '{event_id}' in voice {voice}, staff {staff} has no following tie stop.",
                "REVIEW", (event_id,),
            ))

    for span in score.lyric_spans:
        anchors = [event_map[event_id] for event_id in span.event_ids]
        positions = [(item[0], item[3].onset, item[1]) for item in anchors]
        if positions != sorted(positions):
            issues.append(ValidationIssue(
                "LYRIC_SPAN_ORDER",
                f"Lyric span '{span.span_id}' has anchors outside musical onset order.",
                "REVIEW", span.event_ids,
            ))
        lanes = {(item[3].voice, item[3].staff) for item in anchors}
        if len(lanes) != 1:
            issues.append(ValidationIssue(
                "LYRIC_SPAN_CROSSES_VOICES",
                f"Lyric span '{span.span_id}' crosses voices or staves.",
                "REVIEW", span.event_ids,
            ))
        rests = tuple(item[3].event_id for item in anchors if item[3].is_rest)
        if rests:
            issues.append(ValidationIssue(
                "LYRIC_ANCHORED_TO_REST",
                f"Lyric span '{span.span_id}' is anchored to rest events.",
                "REVIEW", rests,
            ))

    all_slurs = list(score.slurs)
    for measure in score.measures:
        all_slurs.extend(measure.slurs)
    for slur in all_slurs:
        start = event_map[slur.start_event_id]
        end = event_map[slur.end_event_id]
        if (end[0], end[3].onset, end[1]) <= (start[0], start[3].onset, start[1]):
            issues.append(ValidationIssue(
                "SLUR_ORDER", f"Slur '{slur.slur_id}' does not end after it starts.",
                "REVIEW", (slur.start_event_id, slur.end_event_id),
            ))

    if any(issue.severity == "FAIL" for issue in issues):
        status: ValidationStatus = "FAIL"
    elif issues:
        status = "REVIEW"
    else:
        status = "PASS"
    return ScoreValidationReport(status, tuple(issues))
