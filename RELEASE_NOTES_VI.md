# ScoreFlow Python-native — Release Notes

## 0.4.0 — Optional Vietnamese text OCR adapter

- Add a PaddleOCR 3.8.0 / PP-OCRv6 adapter configured for Vietnamese.
- Keep the OCR inference runtime separate from core dependencies.
- Convert detected text polygons into normalized, source-linked evidence boxes.
- Preserve OCR confidence and reading order.
- Leave every raw OCR result as UNKNOWN/REVIEW until a semantic classifier
  determines whether the text is lyric, chord, title, verse marker, or credit.
- Add adapter tests with an injected deterministic fake pipeline; these tests do
  not download the model or claim live-model accuracy.
- Record OMR candidate and license assessment in the engine-selection decision record.

## 0.3.0 — Independent recognition contracts

- Add normalized bounding boxes and source-page evidence references.
- Add separate Text Recognition and Music Recognition artifact contracts.
- Require source SHA-256 consistency between every artifact and its evidence.
- Require a matching source SHA-256 before combining the independent artifacts.
- Add explicit CONFIRMED, REVIEW, and REJECTED recognition states.
- Require exact duration for confirmed music events and pitch for confirmed pitched events.
- Preserve uncertain candidates for review without inventing missing pitch/duration.

## 0.2.0 — Source Analyzer foundation

- Replace the active Score Reader / Verovio runtime with a Python-native package
  architecture. The previous implementation remains available on the Git archive
  branch and is not imported by the active application.
- Add a canonical musical domain model with exact rational durations.
- Add source ingestion for PDF, PNG, JPEG, and multi-frame TIFF.
- Validate file signatures and enforce upload, page/frame, and pixel limits.
- Reject password-protected PDFs instead of attempting an unsafe or incomplete read.
- Rasterize PDF pages at configurable DPI while retaining the original PDF bytes.
- Preserve raster-image pixel count; normalize derived image pages to RGB and
  apply EXIF orientation without resizing.
- Record source SHA-256 and per-page derived-image SHA-256 values.
- Add conservative five-line staff-group candidate detection with confidence.
- Add native CI checks for compile and Python-native acceptance tests.

## Deliberately not released yet

- Actual music-note recognition and pitch/duration recovery.
- Semantic classification of Vietnamese lyric/chord OCR results.
- Semantic reconciliation and conflict resolution between the independent agents.
- Text-First Engraving and note allocation.
- Native vector engraving and PDF generation.
- End-to-end musical equivalence or production deployment.

A staff-group candidate is geometry evidence only. It is not proof that notes,
clefs, meter, key, barlines, lyrics, or musical semantics have been recognized.
