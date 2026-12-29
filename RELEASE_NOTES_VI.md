# ScoreFlow Python-native — Release Notes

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
