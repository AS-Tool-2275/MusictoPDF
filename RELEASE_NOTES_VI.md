# ScoreFlow Python-native — Release Notes

## 0.5.1 — Text recognition and stanza workflow refinements

- Add conservative staff-relative suggestions for lyric and chord OCR spans.
- Keep every inferred text role in REVIEW; do not auto-confirm semantics.
- Add Vietnamese whitespace-based lyric syllable tokenization while preserving
  punctuation and source order.
- Correct the note-placement gate to operate stanza by stanza: complete every
  system line of the current verse, then place that verse's notes, then proceed
  to the next verse.
- Record the verified 43-test CI result.

## 0.5.0 — Text-First fixed-31px layout core

- Add a verse-scoped Text-First layout engine that processes all supplied
  system lines in source order before authorizing note placement.
- Measure tokens with actual font glyph metrics and record the font SHA-256.
- Fix the current lyric typography profile at 31 px.
- Apply a consistent inter-token gap and preserve source token order.
- Fail closed when a line exceeds available width; do not shrink, overlap,
  wrap, or rewrite text.
- Place the verse separator 20 px below the lowest text extent.
- Add a gate that blocks note placement until every expected verse has a PASS
  text layout.
- Add acceptance tests for line ordering, collisions, overflow, separator
  position, and the text-before-notes gate.

## 0.4.0 — Optional Vietnamese text OCR adapter

- Add a PaddleOCR 3.8.0 / PP-OCRv6 adapter configured for Vietnamese.
- Keep OCR inference dependencies separate from the core app.
- Convert detected text polygons into normalized, source-linked evidence boxes.
- Preserve OCR confidence and reading order.
- Leave raw OCR results as UNKNOWN/REVIEW until semantic classification.
- Add fake-pipeline adapter tests; these do not claim live-model accuracy.
- Record OMR candidate and license assessment.

## 0.3.0 — Independent recognition contracts

- Add separate Text Recognition and Music Recognition artifact contracts.
- Require source SHA-256 consistency before combining artifacts.
- Add CONFIRMED, REVIEW, and REJECTED recognition states.

## 0.2.0 — Source Analyzer foundation

- Add Python-native source ingestion for PDF, PNG, JPEG, and TIFF.
- Validate file signatures and enforce upload, page, and pixel limits.
- Preserve original bytes and record source/page hashes.
- Add conservative five-line staff-group geometry detection.

## Not released yet

- Production OMR inference and note/pitch/duration recognition.
- OCR semantic classification and cross-agent reconciliation.
- Lyric-to-note mapping and complete score composition.
- Python-native vector engraving and PDF output.
- End-to-end semantic and visual QA.

A passing unit test for layout geometry is not evidence of accurate OCR/OMR or
a release-ready score.
