"""Safe bridge from human-confirmed OMR candidates to canonical MusicXML.

The bridge refuses unresolved events, missing measure assignments, ambiguous
staff clefs, unreviewed score metadata and unsupported rhythmic relationships.
It never estimates missing pitches, durations, measure numbers or lyric anchors.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import Mapping, Sequence

from scoreflow.domain.models import (
    BeamGroup,
    ChordSymbol,
    Clef,
    KeySignature,
    LyricSpan,
    LyricSyllable,
    Measure,
    NoteEvent,
    ScoreDocument,
    TimeSignature,
)
from scoreflow.domain.musicxml import export_musicxml
from scoreflow.recognition.contracts import MusicRecognitionArtifact, RecognitionStatus
from scoreflow.domain.validation import validate_score


class MusicXMLBridgeError(ValueError):
    """Reviewed OMR data is not complete enough for safe MusicXML generation."""


@dataclass(frozen=True, slots=True)
class LyricAnchor:
    text: str
    verse_number: int
    event_ids: tuple[str, ...]
    syllabic: str = "single"
    source_confidence: float | None = None


@dataclass(frozen=True, slots=True)
class ChordAnchor:
    text: str
    event_id: str
    source_order: int = 0


def build_score_from_reviewed_music(
    artifact: MusicRecognitionArtifact,
    *,
    title: str,
    part_name: str,
    clefs: Mapping[int, Clef],
    composer: str | None = None,
    time_signature: TimeSignature | None = None,
    key_signature: KeySignature | None = None,
    time_signature_reviewed: bool = False,
    key_signature_reviewed: bool = False,
    lyric_anchors: Sequence[LyricAnchor] = (),
    chord_anchors: Sequence[ChordAnchor] = (),
    lyrics_reviewed: bool = False,
    chords_reviewed: bool = False,
    source_name: str | None = None,
    reviewer_id: str = "",
) -> ScoreDocument:
    """Create one-part canonical score from reviewed candidates.

    Time and key signatures are treated as score-wide defaults and written to
    the first measure only. Mid-score changes must be supplied through reviewed
    MusicXML rather than inferred by this bridge.
    """
    if not title.strip():
        raise MusicXMLBridgeError("Cần nhập tên bản nhạc trước khi tạo MusicXML.")
    if not part_name.strip():
        raise MusicXMLBridgeError("Cần nhập tên bè/part trước khi tạo MusicXML.")
    if not reviewer_id.strip():
        raise MusicXMLBridgeError("Cần mã người kiểm duyệt OMR.")
    if not time_signature_reviewed:
        raise MusicXMLBridgeError("Cần xác nhận nhịp hoặc xác nhận bản nguồn không ghi nhịp.")
    if not key_signature_reviewed:
        raise MusicXMLBridgeError("Cần xác nhận hóa biểu hoặc xác nhận không có hóa biểu.")
    if not lyrics_reviewed:
        raise MusicXMLBridgeError("Cần xác nhận đã đối chiếu và gắn lời ca, hoặc nguồn không có lời.")
    if not chords_reviewed:
        raise MusicXMLBridgeError("Cần xác nhận đã đối chiếu và gắn hợp âm, hoặc nguồn không có hợp âm.")
    blocking_warnings = [
        warning for warning in artifact.warnings
        if warning.startswith("UNSUPPORTED_SEMANTIC:")
        or warning.startswith("OMR_INCOMPLETE:")
    ]
    if blocking_warnings:
        raise MusicXMLBridgeError(
            "OMR chứa ký hiệu không được hỗ trợ hoặc event bị bỏ qua; "
            "không tạo MusicXML để tránh mất nội dung: "
            + " | ".join(blocking_warnings[:8])
        )

    if not artifact.candidates:
        raise MusicXMLBridgeError("OMR chưa tạo ứng viên nốt/rest nào.")

    unresolved = [
        item.event_id for item in artifact.candidates
        if item.status is RecognitionStatus.REVIEW
    ]
    if unresolved:
        raise MusicXMLBridgeError(
            f"Còn {len(unresolved)} ứng viên ở trạng thái REVIEW; hãy xác nhận hoặc loại bỏ từng ứng viên."
        )
    confirmed = [
        item for item in artifact.candidates
        if item.status is RecognitionStatus.CONFIRMED
    ]
    rejected = [
        item for item in artifact.candidates
        if item.status is RecognitionStatus.REJECTED
    ]
    if not confirmed:
        raise MusicXMLBridgeError("Không còn sự kiện âm nhạc nào được xác nhận.")

    missing_measure = [item.event_id for item in confirmed if not (item.measure_number or "").strip()]
    if missing_measure:
        raise MusicXMLBridgeError(
            f"Cần gán số ô nhịp cho {len(missing_measure)} sự kiện đã xác nhận."
        )
    missing_clefs = sorted({item.staff_index for item in confirmed} - set(clefs))
    if missing_clefs:
        raise MusicXMLBridgeError(
            "Chưa xác định khóa nhạc cho khuông: " + ", ".join(map(str, missing_clefs))
        )
    if any(not isinstance(clefs[staff], Clef) for staff in {item.staff_index for item in confirmed}):
        raise MusicXMLBridgeError("Dữ liệu clef không hợp lệ.")

    ids = {item.event_id for item in confirmed}
    for anchor in lyric_anchors:
        if not anchor.text.strip() or anchor.verse_number < 1 or not anchor.event_ids:
            raise MusicXMLBridgeError("Mỗi âm tiết lời ca cần nội dung, phiên khúc và ít nhất một event anchor.")
        unknown = set(anchor.event_ids) - ids
        if unknown:
            raise MusicXMLBridgeError("Lời ca tham chiếu event chưa CONFIRMED: " + ", ".join(sorted(unknown)))
    for anchor in chord_anchors:
        if not anchor.text.strip() or anchor.event_id not in ids:
            raise MusicXMLBridgeError("Mỗi hợp âm cần nội dung và một event anchor đã CONFIRMED.")

    by_measure: dict[str, list] = defaultdict(list)
    measure_first_seen: dict[str, tuple[int, int]] = {}
    measure_pages: dict[str, set[int]] = defaultdict(set)
    for candidate in confirmed:
        measure_number = str(candidate.measure_number).strip()
        measure_pages[measure_number].add(candidate.evidence.page_index)
        by_measure[measure_number].append(candidate)
        order = (candidate.evidence.page_index, candidate.source_order)
        measure_first_seen[measure_number] = min(measure_first_seen.get(measure_number, order), order)

    reused_measure_numbers = [
        number for number, pages in measure_pages.items() if len(pages) > 1
    ]
    if reused_measure_numbers:
        raise MusicXMLBridgeError(
            "Số ô nhịp bị lặp qua nhiều trang: "
            + ", ".join(sorted(reused_measure_numbers))
            + ". Hãy gán số ô nhịp duy nhất cho từng ô trước khi tạo MusicXML."
        )

    ordered_measure_numbers = sorted(by_measure, key=lambda value: measure_first_seen[value])
    lyrics_by_event: dict[str, list[LyricSyllable]] = defaultdict(list)
    lyric_spans: list[LyricSpan] = []
    for index, anchor in enumerate(lyric_anchors, start=1):
        if len(anchor.event_ids) == 1:
            lyrics_by_event[anchor.event_ids[0]].append(
                LyricSyllable(
                    anchor.text,
                    anchor.verse_number,
                    anchor.syllabic,
                    source_confidence=anchor.source_confidence,
                )
            )
        else:
            lyric_spans.append(
                LyricSpan(
                    f"omr-lyric-span-{index}",
                    anchor.text,
                    anchor.verse_number,
                    tuple(anchor.event_ids),
                    anchor.syllabic,
                    source_confidence=anchor.source_confidence,
                )
            )

    for event_id, values in lyrics_by_event.items():
        verses = [item.verse_number for item in values]
        if len(verses) != len(set(verses)):
            raise MusicXMLBridgeError(
                f"Event {event_id} has more than one lyric syllable for the same verse."
            )

    chord_lookup: dict[str, list[ChordSymbol]] = defaultdict(list)
    for index, anchor in enumerate(chord_anchors, start=1):
        chord_lookup[anchor.event_id].append(
            ChordSymbol(f"omr-chord-{index}", anchor.text, anchor.event_id, anchor.source_order)
        )

    measures: list[Measure] = []
    for measure_index, measure_number in enumerate(ordered_measure_numbers):
        candidates = sorted(
            by_measure[measure_number],
            key=lambda item: (
                item.evidence.page_index, item.onset,
                item.staff_index, item.voice, item.source_order,
            ),
        )
        events: list[NoteEvent] = []
        for candidate in candidates:
            if candidate.duration is None:
                raise MusicXMLBridgeError(f"{candidate.event_id}: thiếu trường độ chính xác.")
            if not candidate.is_rest and candidate.pitch is None:
                raise MusicXMLBridgeError(f"{candidate.event_id}: thiếu cao độ đã xác nhận.")
            if candidate.beam_group_id and not candidate.beams:
                raise MusicXMLBridgeError(
                    f"{candidate.event_id}: OMR có beam_group_id nhưng thiếu trạng thái beam; không thể xuất an toàn."
                )
            events.append(
                NoteEvent(
                    event_id=candidate.event_id,
                    duration=candidate.duration,
                    pitch=candidate.pitch,
                    is_rest=candidate.is_rest,
                    voice=candidate.voice,
                    staff=candidate.staff_index,
                    tie_start=candidate.tie_start,
                    tie_stop=candidate.tie_stop,
                    lyrics=tuple(lyrics_by_event[candidate.event_id]),
                    accidental=candidate.accidental,
                    onset=candidate.onset,
                    notated_type=candidate.notated_type,
                    dots=candidate.dots,
                    chord_tone=candidate.chord_tone,
                )
            )

        event_position = {event.event_id: index for index, event in enumerate(events)}
        beam_members: dict[tuple[str, int], list[tuple[int, str, str]]] = defaultdict(list)
        for candidate in candidates:
            for group_id, level, state in candidate.beams:
                beam_members[(group_id, level)].append(
                    (event_position[candidate.event_id], candidate.event_id, state)
                )
        beams = []
        for (group_id, level), members in sorted(beam_members.items()):
            members.sort()
            states = tuple(state for _, _, state in members)
            if states[0] not in {"begin", "forward hook", "backward hook"}:
                raise MusicXMLBridgeError(
                    f"Beam {group_id} must begin with a begin marker or a single-note hook."
                )
            if states[0] in {"forward hook", "backward hook"} and len(states) != 1:
                raise MusicXMLBridgeError(f"Beam hook {group_id} must attach to exactly one event.")
            if states[0] == "begin" and (
                len(states) < 2 or states[-1] != "end"
                or any(state != "continue" for state in states[1:-1])
            ):
                raise MusicXMLBridgeError(
                    f"Beam {group_id} has incomplete or inconsistent begin/continue/end markers."
                )
            beams.append(
                BeamGroup(
                    group_id,
                    tuple(event_id for _, event_id, _ in members),
                    level,
                    states,
                )
            )

        measures.append(
            Measure(
                measure_id=f"omr-measure-{measure_index + 1}",
                source_number=measure_number,
                events=tuple(events),
                time_signature=time_signature if measure_index == 0 else None,
                key_signature=key_signature if measure_index == 0 else None,
                beams=tuple(beams),
                chords=tuple(
                    chord
                    for event in events
                    for chord in chord_lookup[event.event_id]
                ),
            )
        )

    score = ScoreDocument(
        title=title.strip(),
        composer=(composer.strip() or None) if composer is not None else None,
        part_id="P1",
        part_name=part_name.strip(),
        source_uri=source_name,
        source_sha256=artifact.source_sha256,
        measures=tuple(measures),
        clefs={staff: clefs[staff] for staff in sorted({item.staff_index for item in confirmed})},
        lyric_spans=tuple(lyric_spans),
        metadata={
            "recognition_producer": artifact.producer_id,
            "recognition_reviewed_by": reviewer_id.strip(),
            "confirmed_event_count": str(len(confirmed)),
            "rejected_event_count": str(len(rejected)),
            "lyric_anchor_count": str(len(lyric_anchors)),
            "chord_anchor_count": str(len(chord_anchors)),
            "measure_signature_scope": "score-wide-default-only",
        },
    )

    report = validate_score(score)
    if report.status == "FAIL":
        raise MusicXMLBridgeError(
            "Canonical score không vượt qua Semantic QA: "
            + "; ".join(issue.message for issue in report.issues)
        )
    try:
        # Validate codec representability before handing the score to Streamlit.
        export_musicxml(score)
    except (ValueError, TypeError) as exc:
        raise MusicXMLBridgeError(f"Score chưa thể biểu diễn chính xác bằng MusicXML: {exc}") from exc
    return score
