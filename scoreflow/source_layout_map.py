"""Conservative mapping from source staff-system geometry to canonical measures.

This module does not infer pitches, durations, measure boundaries, or staff
groupings from musical content. It maps already-reviewed measure events to
detected source staff bands using page provenance and geometric evidence.
Any incomplete or conflicting mapping remains REVIEW and is not attached.
"""
from __future__ import annotations

from dataclasses import dataclass
from dataclasses import replace
from statistics import median
from typing import Any

from scoreflow.domain.models import ScoreDocument, StaffSystem
from scoreflow.recognition.contracts import MusicRecognitionArtifact, RecognitionStatus


@dataclass(frozen=True, slots=True)
class SourceSystemRegion:
    system_id: str
    page_index: int
    source_page_number: int
    source_order: int
    top: float
    bottom: float
    staff_indexes: tuple[int, ...]
    staff_count: int
    confidence: float


@dataclass(frozen=True, slots=True)
class SourceLayoutMap:
    status: str
    source_sha256: str
    systems: tuple[SourceSystemRegion, ...]
    measure_to_system: tuple[tuple[str, str], ...]
    confidence: float
    blockers: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "source_sha256": self.source_sha256,
            "confidence": round(self.confidence, 4),
            "systems": [
                {
                    "system_id": item.system_id,
                    "page_index": item.page_index,
                    "source_page_number": item.source_page_number,
                    "source_order": item.source_order,
                    "top": round(item.top, 2),
                    "bottom": round(item.bottom, 2),
                    "staff_indexes": list(item.staff_indexes),
                    "staff_count": item.staff_count,
                    "confidence": round(item.confidence, 4),
                }
                for item in self.systems
            ],
            "measure_to_system": dict(self.measure_to_system),
            "blockers": list(self.blockers),
        }


def _group_staff_regions(source: Any) -> tuple[SourceSystemRegion, ...]:
    systems: list[SourceSystemRegion] = []
    for page in source.pages:
        groups = sorted(page.staff_groups, key=lambda item: min(item.line_y_positions))
        if not groups:
            continue
        spacings = [float(item.spacing_px) for item in groups if item.spacing_px > 0]
        base_spacing = median(spacings) if spacings else 0.0
        if base_spacing <= 0:
            continue
        clusters: list[list[Any]] = []
        for group in groups:
            top = float(min(group.line_y_positions))
            bottom = float(max(group.line_y_positions))
            if not clusters:
                clusters.append([group])
                continue
            prior = clusters[-1][-1]
            prior_bottom = float(max(prior.line_y_positions))
            gap = top - prior_bottom
            # Close staff bands may be staves of one grand staff/system.
            # A large or borderline gap starts a new system; the algorithm
            # intentionally does not guess across uncertain gaps.
            if gap <= 3.5 * base_spacing:
                clusters[-1].append(group)
            else:
                clusters.append([group])
        for order, cluster in enumerate(clusters):
            tops = [float(min(item.line_y_positions)) for item in cluster]
            bottoms = [float(max(item.line_y_positions)) for item in cluster]
            systems.append(SourceSystemRegion(
                system_id=f"src-p{page.source_page_number}-s{order + 1}",
                page_index=page.page_index,
                source_page_number=page.source_page_number,
                source_order=order,
                top=min(tops) - 1.5 * base_spacing,
                bottom=max(bottoms) + 1.5 * base_spacing,
                staff_indexes=tuple(int(item.staff_index) for item in cluster),
                staff_count=len(cluster),
                confidence=sum(float(item.confidence) for item in cluster) / len(cluster),
            ))
    return tuple(systems)


def build_source_layout_map(source: Any, artifact: MusicRecognitionArtifact,
                            score: ScoreDocument) -> SourceLayoutMap:
    """Map every canonical measure to one detected source system or return REVIEW."""
    blockers: list[str] = []
    if source.source_sha256 != artifact.source_sha256:
        blockers.append("Source and recognition artifact hashes do not match.")
    if score.source_sha256 and score.source_sha256 != source.source_sha256:
        blockers.append("Canonical score and source hashes do not match.")
    source_systems = _group_staff_regions(source)
    if not source_systems:
        blockers.append("No source staff-system geometry is available.")

    page_hashes = {page.page_index: page.image_sha256 for page in source.pages}
    candidates = {
        item.event_id: item for item in artifact.candidates
        if item.status is RecognitionStatus.CONFIRMED
    }
    event_systems: dict[str, set[str]] = {}
    event_confidences: list[float] = []
    for measure in score.measures:
        for event in measure.events:
            candidate = candidates.get(event.event_id)
            if candidate is None:
                blockers.append(f"Missing CONFIRMED source evidence for event {event.event_id}.")
                continue
            evidence = candidate.evidence
            if evidence.source_sha256 != source.source_sha256:
                blockers.append(f"Source hash mismatch for event {event.event_id}.")
                continue
            if page_hashes.get(evidence.page_index) != evidence.page_image_sha256:
                blockers.append(f"Page-image hash mismatch for event {event.event_id}.")
                continue
            page_height = next(
                (page.pixel_height for page in source.pages if page.page_index == evidence.page_index),
                None,
            )
            if not page_height:
                blockers.append(f"Unknown source page for event {event.event_id}.")
                continue
            center_y = (evidence.bbox.y + evidence.bbox.height / 2.0) * page_height
            possible = [
                item for item in source_systems
                if item.page_index == evidence.page_index
                and item.top <= center_y <= item.bottom
            ]
            if len(possible) != 1:
                blockers.append(
                    f"Event {event.event_id} maps to {len(possible)} source systems; expected exactly one."
                )
                continue
            event_systems.setdefault(measure.measure_id, set()).add(possible[0].system_id)
            event_confidences.append(min(candidate.confidence, possible[0].confidence))

    measure_to_system: dict[str, str] = {}
    for measure in score.measures:
        assigned = event_systems.get(measure.measure_id, set())
        if len(assigned) != 1:
            blockers.append(
                f"Measure {measure.measure_id} maps to {len(assigned)} source systems; expected one."
            )
        else:
            measure_to_system[measure.measure_id] = next(iter(assigned))

    system_order = {item.system_id: (item.page_index, item.top) for item in source_systems}
    sequence = [measure_to_system.get(item.measure_id) for item in score.measures]
    if any(value is None for value in sequence):
        blockers.append("Not every canonical measure has a source-system mapping.")
    else:
        seen: set[str] = set()
        previous = None
        for value in sequence:
            if value != previous:
                if value in seen:
                    blockers.append("Source system membership is not contiguous in canonical measure order.")
                    break
                seen.add(value)
                previous = value
        ordered_systems = sorted(set(sequence), key=lambda key: system_order[key])
        observed_systems = list(dict.fromkeys(sequence))
        if observed_systems != ordered_systems:
            blockers.append("Canonical measure order conflicts with source page/system order.")
        all_source_systems = [
            item.system_id
            for item in sorted(source_systems, key=lambda item: (item.page_index, item.source_order))
        ]
        if observed_systems != all_source_systems:
            blockers.append(
                "Confirmed measures do not cover every detected source staff system in order."
            )

    confidence = sum(event_confidences) / len(event_confidences) if event_confidences else 0.0
    if confidence < 0.70:
        blockers.append("Average source-to-measure mapping confidence is below 0.70.")
    status = "PASS" if not blockers and len(measure_to_system) == len(score.measures) else "REVIEW"
    return SourceLayoutMap(
        status=status,
        source_sha256=source.source_sha256,
        systems=source_systems,
        measure_to_system=tuple(measure_to_system.items()),
        confidence=confidence,
        blockers=tuple(dict.fromkeys(blockers)),
    )


def attach_source_layout(score: ScoreDocument, mapping: SourceLayoutMap) -> ScoreDocument:
    """Attach only a complete PASS map; never partially attach guessed system breaks."""
    if mapping.status != "PASS":
        raise ValueError("A REVIEW source layout map cannot be attached to the canonical score.")
    lookup = dict(mapping.measure_to_system)
    if set(lookup) != {item.measure_id for item in score.measures}:
        raise ValueError("Source layout map does not cover the canonical measures exactly.")
    system_lookup = {item.system_id: item for item in mapping.systems}
    ordered_groups: dict[str, list[str]] = {}
    for measure in score.measures:
        system_id = lookup[measure.measure_id]
        ordered_groups.setdefault(system_id, []).append(measure.measure_id)
    source_systems = tuple(
        StaffSystem(
            system_id=system_id,
            measure_ids=tuple(measure_ids),
            source_page=system_lookup[system_id].source_page_number,
            source_order=system_lookup[system_id].source_order,
            staff_count=system_lookup[system_id].staff_count,
        )
        for system_id, measure_ids in sorted(
            ordered_groups.items(),
            key=lambda pair: (system_lookup[pair[0]].page_index, system_lookup[pair[0]].source_order),
        )
    )
    updated_measures = tuple(
        replace(item, source_system_id=lookup[item.measure_id])
        for item in score.measures
    )
    return replace(score, measures=updated_measures, systems=source_systems)
