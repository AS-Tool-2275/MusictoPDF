# ScoreFlow — Python-native rebuild

ScoreFlow is a Python-native application for analyzing and reconstructing music
scores from PDF and raster sources. The prior implementation is retained in
the Git archive branch for reference and recovery; it is not the active runtime.

## Current implementation status

**Milestone 1 — foundation: CI PASS.**  
**Milestone 2 — Source Analyzer: CI PASS.**  
**Milestone 3 — recognition contracts and PaddleOCR adapter: implemented; CI validation pending.**

Implemented on `main`:
- A direct Streamlit entry point in `app.py`.
- A canonical music domain model using exact rational note durations.
- Source ingestion for PDF, PNG, JPEG, and multi-frame TIFF.
- File signature validation, upload/page/pixel limits, and password-protected PDF rejection.
- PDF rasterization at configurable DPI; raster image inputs are not resized.
- Source and derived-page SHA-256 hashes for traceability.
- Conservative five-line staff-group candidate detection. This is geometry
  analysis only, not music OCR or pitch recognition.
- Independent Text Recognition and Music Recognition artifact contracts.
- Normalized page-relative bounding boxes, source-page evidence, confidence,
  stable identifiers, and explicit CONFIRMED/REVIEW/REJECTED states.
- A guard that prevents text/music artifacts or evidence from different source
  files from being combined.
- A PaddleOCR 3.8.0 adapter configured for Vietnamese PP-OCRv6. It retains
  polygon evidence and confidence and leaves semantic role as UNKNOWN/REVIEW.
- Optional OCR dependencies separated from the core Streamlit requirements.

Not yet implemented:
- Semantic classification of raw OCR spans into lyrics, verses, chords, title,
  composer, and credits.
- The production OMR engine for note/rest/pitch/duration recovery.
- Cross-agent semantic reconciliation and conflict resolution.
- Universal Text-First Engraving Algorithm.
- Note placement, verse composition, and separators.
- Native SVG/PDF renderer.
- End-to-end musical equivalence and production deployment.

## Source Analyzer

Use the API directly:

```python
from scoreflow.source import analyze_source

with open("score.pdf", "rb") as source_file:
    result = analyze_source(source_file.read(), "score.pdf")

print(result.to_dict())
for page in result.pages:
    print(page.source_page_number, len(page.staff_groups))
```

Default guardrails: 50 MB per upload, 20 pages/frames, 40 million pixels
per page, and 200 DPI for PDF rasterization. The original input bytes are
never rewritten. PDF pages are rasterized into derived PNG data; raster-image
inputs are decoded and normalized to RGB without resizing. EXIF orientation is
applied to the derived raster page. A blank page is a valid source page but
receives a staff-detection REVIEW.

A detected staff group means only that five approximately equally spaced,
long horizontal lines were found. It does not confirm clef, notes, pitches,
durations, bars, lyrics, or musical correctness.

## Text OCR adapter

The optional PaddleOCR adapter runs PP-OCRv6 with Vietnamese language support.
Install PaddlePaddle 3.2.0 from the official CPU wheel index first, then install
`requirements-recognition.txt`. The base Streamlit app does not install this
large inference runtime automatically.

The adapter currently emits raw text spans with geometry and confidence.
Their role remains UNKNOWN and their status REVIEW until a separate
classification step identifies whether a span is lyric, chord, title, or other
metadata. Actual model inference and song-corpus accuracy remain unverified.

See `docs/RECOGNITION_ENGINE_SELECTION_VI.md` for OMR candidate assessment
and license considerations.

## Recognition artifact contracts

The Text Recognition and Music Recognition producers return separate immutable
artifacts. Each span/event includes a stable ID and SourceEvidence reference.
An artifact cannot contain evidence from another source hash. A combined
RecognitionBundle is accepted only when both producer artifacts reference the
same source SHA-256.

An uncertain candidate remains REVIEW with partial fields where appropriate.
A CONFIRMED pitched event requires both a pitch and exact rational duration.
A CONFIRMED rest requires an exact duration and cannot carry a pitch.

These contracts do not perform OMR or semantic text classification by themselves.

## Architecture direction

1. Source ingestion, validation, page rasterization, and page geometry.
2. Source layout inventory: staff candidates, text zones, page order, and provenance.
3. Text/lyrics recognition and music-notation recognition as independent producers.
4. Semantic validation and reconciliation into the canonical domain model.
5. Text-first layout across all systems of one verse before placing that verse's notes.
6. Note placement without changing musical meaning.
7. Verse composition and separators.
8. Python-native vector rendering to SVG/PDF.
9. Independent output validation.

Uncertain symbols remain flagged for review rather than silently guessed.

## Non-negotiable invariants

- Preserve confirmed pitch, duration, rests, ties, accidentals, repeats, and measure structure.
- Never add notes or rests to complete a measure.
- Layout may reposition notation but must not change musical semantics.
- Lyrics may span multiple notes; melismas and extenders must be represented.
- Complete the text for all systems of one verse before placing that verse's notes.
- Keep source files immutable and retain provenance for recognized content.
- Do not use Verovio as a renderer, fallback, dependency, or runtime component.
- Target a 16:9 projection layout with readable lyric text and independently
  validated page/system geometry.

## Run locally

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p "test_native_*.py" -v
streamlit run app.py
```

The Streamlit app currently exposes source analysis only. Recognition and PDF
generation are not represented as completed user-facing functionality.
