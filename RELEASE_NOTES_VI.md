# ScoreFlow Python-native — Release Notes

## Unreleased — user-facing presentation and vector workflows

- Add two Step 3 presentation modes: preserve each original source page or split by detected staff systems into separate 16:9 slides.
- Add a review-first bridge from source-bound OMR candidates to one-part MusicXML 4.0. Require exact pitch/duration/onset, measure, staff/voice/clef, explicit meter/key confirmation and explicit lyric/chord event anchors.
- Preserve chord-tone and beam evidence and allow human correction of pitch, duration, onset, staff, voice, measure, note type, dots, accidentals and ties.
- Reject unresolved REVIEW events, skipped OMR events, incomplete beams, unsupported notation, repeated measure labels across pages and unsupported semantic changes instead of silently dropping musical content.
- Connect generated MusicXML directly to the existing semantic QA and Python-native vector engraving workflow; expose MusicXML, vector PDF and engraving QA report downloads.
- Add pinned uv-based isolated HOMR CPU execution as a fallback when a direct HOMR CLI is not configured or installed. HOMR remains optional and is downloaded at runtime only when the user starts OMR.
- Extend source evidence preview with OMR event-ID overlays and add regression coverage for presentation, bridge and Streamlit workflows.

Acceptance boundary: automated OMR accuracy and Streamlit Community Cloud resource/live smoke tests remain outstanding. OMR output remains human-review-first; this release does not claim arbitrary PDF-to-release-ready-MusicXML conversion without review.

## 0.6.0 — Parallel recognition orchestration

- Define TextRecognitionAgent and MusicRecognitionAgent protocols.
- Run the two recognition agents concurrently by default, with a sequential
  mode for controlled resource environments.
- Isolate failures: one agent's exception does not discard the successful
  result from the other agent.
- Validate agent return types and require each artifact to match the active
  source SHA-256.
- Create RecognitionBundle only when both agents complete successfully.
- Add deterministic tests for parallel execution, failure isolation,
  source-mismatch rejection, and sequential mode.

## 0.5.0 — Geometric system candidates and text-lane tags

- Group detected five-line staves into conservative system candidates using
  horizontal overlap, spacing similarity, and inter-staff vertical distance.
- Expose per-page staff-system candidate inventory in the source analysis report
  and Streamlit UI.
- Add a geometry-based text lane classifier for chord, lyric, and verse-marker
  candidates.
- Keep every automatically tagged text span in REVIEW; do not assert title,
  composer, or semantic accuracy from geometry alone.
- Add tests for aligned staff grouping, separated systems, chord/lyric lanes,
  verse markers, and ambiguous header text.

## 0.4.0 — Optional Vietnamese text OCR adapter

- Add a PaddleOCR 3.8.0 / PP-OCRv6 adapter configured for Vietnamese.
- Keep the OCR inference runtime separate from core dependencies.
- Convert detected text polygons into normalized, source-linked evidence boxes.
- Preserve OCR confidence and reading order.
- Leave raw OCR results as UNKNOWN/REVIEW until semantic classification.
- Test the adapter with an injected fake pipeline without claiming live-model accuracy.
- Record OMR candidate and license assessment in the engine-selection decision record.

## 0.3.0 — Independent recognition contracts

- Add normalized bounding boxes and source-page evidence references.
- Add separate Text Recognition and Music Recognition artifact contracts.
- Require source SHA-256 consistency between every artifact and its evidence.
- Require matching source SHA-256 before combining independent artifacts.
- Add explicit CONFIRMED, REVIEW, and REJECTED recognition states.
- Require exact duration for confirmed music events and pitch for confirmed pitched events.
- Preserve uncertain candidates for review without inventing missing pitch/duration.

## Deliberately not released yet

- Live PaddleOCR inference and Vietnamese score-corpus acceptance.
- Production music-note recognition and pitch/duration recovery.
- Fully verified semantic reconciliation between the independent agents.
- Text-First Engraving and note allocation.
- Native vector engraving and PDF generation.
- End-to-end musical equivalence or production deployment.
