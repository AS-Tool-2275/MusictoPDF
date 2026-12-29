"""Conservative five-line staff candidate detection using horizontal projections."""
from __future__ import annotations

import numpy as np
from PIL import Image

from .models import StaffGroupCandidate


def _runs(indices: np.ndarray) -> list[tuple[int, int]]:
    if indices.size == 0:
        return []
    runs: list[tuple[int, int]] = []
    start = previous = int(indices[0])
    for value in indices[1:]:
        current = int(value)
        if current > previous + 1:
            runs.append((start, previous))
            start = current
        previous = current
    runs.append((start, previous))
    return runs


def detect_staff_groups(
    image: Image.Image,
    *,
    threshold: int = 185,
    minimum_line_coverage: float = 0.18,
    spacing_min_px: float = 3.0,
    spacing_max_px: float = 80.0,
    spacing_tolerance: float = 0.18,
) -> tuple[StaffGroupCandidate, ...]:
    """Find clear, approximately equally spaced groups of five lines.

    This is a source-layout diagnostic, not optical music recognition. It does
    not infer pitches, note values, clefs, measures, voices, or musical content.
    """
    if not 0 <= threshold <= 255:
        raise ValueError("threshold must be between 0 and 255")
    if not 0 < minimum_line_coverage <= 1:
        raise ValueError("minimum_line_coverage must be between 0 and 1")

    gray = np.asarray(image.convert("L"), dtype=np.uint8)
    height, width = gray.shape
    if width < 80 or height < 80:
        return ()

    dark = gray < threshold
    row_support = np.count_nonzero(dark, axis=1)
    minimum_pixels = max(30, int(round(width * minimum_line_coverage)))
    active_rows = np.flatnonzero(row_support >= minimum_pixels)
    if active_rows.size < 5:
        return ()

    row_clusters: list[list[int]] = []
    for y_value in active_rows:
        y = int(y_value)
        if not row_clusters or y - row_clusters[-1][-1] > 2:
            row_clusters.append([y])
        else:
            row_clusters[-1].append(y)

    peaks: list[int] = []
    for cluster in row_clusters:
        weights = [int(row_support[y]) for y in cluster]
        weighted = sum(y * weight for y, weight in zip(cluster, weights)) / max(1, sum(weights))
        peaks.append(int(round(weighted)))

    candidates: list[tuple[float, StaffGroupCandidate]] = []
    for start in range(len(peaks) - 4):
        line_positions = peaks[start : start + 5]
        gaps = np.diff(np.asarray(line_positions, dtype=float))
        spacing = float(np.median(gaps))
        if spacing < spacing_min_px or spacing > spacing_max_px:
            continue
        deviation = float(np.max(np.abs(gaps - spacing)) / spacing)
        if deviation > spacing_tolerance:
            continue

        top = max(0, line_positions[0] - 1)
        bottom = min(height, line_positions[-1] + 2)
        column_support = np.count_nonzero(dark[top:bottom, :], axis=0)
        supported_columns = np.flatnonzero(column_support >= 3)
        long_runs = [
            run for run in _runs(supported_columns)
            if (run[1] - run[0] + 1) >= width * minimum_line_coverage
        ]
        if not long_runs:
            continue
        x_start, x_end = max(long_runs, key=lambda run: run[1] - run[0])
        line_coverage = min(
            float(row_support[max(0, y - 1) : min(height, y + 2)].max()) / width
            for y in line_positions
        )
        regularity_score = max(0.0, 1.0 - deviation / spacing_tolerance)
        coverage_score = min(1.0, line_coverage / 0.5)
        confidence = round(0.7 * regularity_score + 0.3 * coverage_score, 3)
        group = StaffGroupCandidate(
            staff_index=0,
            line_y_positions=tuple(line_positions),  # type: ignore[arg-type]
            x_start=int(x_start),
            x_end=int(x_end),
            spacing_px=round(spacing, 2),
            confidence=confidence,
        )
        candidates.append((confidence, group))

    # Prefer the strongest interpretation when sliding windows share at least
    # three lines. Never infer or manufacture a missing staff line.
    selected: list[StaffGroupCandidate] = []
    for _confidence, candidate in sorted(candidates, key=lambda item: item[0], reverse=True):
        current = set(candidate.line_y_positions)
        duplicate = False
        for existing in selected:
            overlap = sum(
                1 for y in current
                if any(abs(y - existing_y) <= 2 for existing_y in existing.line_y_positions)
            )
            if overlap >= 3:
                duplicate = True
                break
        if not duplicate:
            selected.append(candidate)

    selected.sort(key=lambda item: item.line_y_positions[0])
    return tuple(
        StaffGroupCandidate(
            staff_index=index,
            line_y_positions=item.line_y_positions,
            x_start=item.x_start,
            x_end=item.x_end,
            spacing_px=item.spacing_px,
            confidence=item.confidence,
        )
        for index, item in enumerate(selected, start=1)
    )
