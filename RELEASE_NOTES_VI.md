# ScoreFlow Python-native — Release Notes

## 0.2.0 — Source Analyzer foundation

- Replace the active Score Reader / Verovio runtime with a Python-native package
  architecture. The previous implementation remains available on the Git archive
  branch and is not imported by the active application.
- Add a canonical musical domain model with exact rational durations.
- Add source ingestion for PDF, PNG, JPEG, and multi-frame TIFF.
- Validate file signatures and enforce upload, page/frame, and pixel limits.
- Reject password-protected PDFs instead of attempting an unsafe or incomplete read.
- Rasterize PDF pages at configurable DPI while retaining the original PDF bytes.
- Preserve raster-image pixel dimensions; normalize derived image pages to RGB.
- Record source SHA-256 and per-page derived-image SHA-256 values.
- Add conservative five-line staff-group candidate detection with confidence.
- Add native CI checks for compile and Python-native acceptance tests.

## Deliberately not released yet

- Music-note recognition and pitch/duration recovery.
- Vietnamese lyrics/chord OCR and verse alignment.
- Semantic reconciliation between independent recognition producers.
- Text-First Engraving and note allocation.
- Native vector engraving and PDF generation.
- End-to-end musical equivalence or production deployment.

A staff-group candidate is geometry evidence only. It is not proof that notes,
clefs, meter, key, barlines, lyrics, or musical semantics have been recognized.
