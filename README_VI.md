# ScoreFlow — Python-native rebuild

ScoreFlow is a Python-native application for analyzing and reconstructing music
scores from PDF and raster sources. The prior implementation is retained in
the Git archive branch for reference and recovery; it is not the active runtime.

## Current implementation status

**Milestone 1 — foundation: CI PASS.**  
**Milestone 2 — Source Analyzer: implemented; CI validation pending for the latest hardening change.**

Implemented on `main`:
- A direct Streamlit entry point in `app.py`.
- A canonical music domain model using exact rational note durations.
- A source ingestion API for PDF, PNG, JPEG, and multi-frame TIFF.
- File signature validation, upload/page/pixel limits, and password-protected PDF rejection.
- PDF rasterization at a configurable DPI; raster image inputs are not resized.
- Source and derived-page SHA-256 hashes for traceability.
- Conservative five-line staff-group candidate detection. This is geometry
  analysis only, not music OCR or pitch recognition.
- A Python-native CI workflow that compiles the package and runs native tests.

Not yet implemented:
- Vietnamese lyric and chord recognition.
- Music-note recognition.
- Cross-agent semantic reconciliation and confidence/review workflow.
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
generation are not represented as completed functionality.
