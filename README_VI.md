# ScoreFlow — Python-native rebuild

ScoreFlow is being rebuilt as a Python-only music score recognition and
engraving application. The previous implementation is retained in the Git
archive branch for reference; it is not the active runtime. Verovio is not
used as a renderer, dependency, or fallback.

## Current implementation status

- Python-native Streamlit shell and Source Analyzer: implemented; CI validated.
- Independent Text Recognition / Music Recognition contracts: implemented; CI validated.
- Optional PaddleOCR 3.8.0 / PP-OCRv6 Vietnamese adapter: implemented; fake-pipeline CI validated; live OCR accuracy not yet validated.
- Staff-relative lyric/chord suggestions: implemented, REVIEW-only; CI validated.\n- Vietnamese whitespace-based lyric syllable tokenizer: implemented; CI validated.\n- Text-First fixed-31px layout core: implemented; CI validated.
- Production OMR engine, semantic reconciliation, note allocation, Python vector renderer, and end-to-end PDF QA: not implemented.

## Text-First layout

The first layout engine is in `scoreflow/layout/text_first.py`.

- Receives recognized lyric tokens grouped by verse and source system. A conservative staff-lane classifier can suggest LYRIC/CHORD roles but leaves them REVIEW.
- Processes all system lines for one verse in reading order before note placement.
- Measures text using the actual font file and glyph metrics.
- Keeps lyric text at 31 px and applies a consistent inter-token gap.
- Fails closed when a line cannot fit; it never silently shrinks, overlaps,
  wraps, or rewrites text.
- Places the verse separator 20 px below the lowest text extent.
- Blocks note placement for a verse until all system lines of that verse have
  a PASS text layout.

This module does not yet infer syllable boundaries, lyric-to-note anchors,
system top coordinates, or OCR roles. Those must come from evidence-backed
upstream recognition/reconciliation.

## Source Analyzer

Accepts PDF, PNG, JPEG, and multi-frame TIFF. It validates file signatures,
enforces upload/page/pixel limits, preserves original source bytes, rasterizes
PDF pages, and records source/page SHA-256 hashes. Five-line staff candidates
are geometry evidence only; they do not confirm notes, clefs, pitch, duration,
lyrics, or musical semantics.

## Recognition engines

- Text: optional PaddleOCR 3.8.0 / PP-OCRv6 adapter configured for Vietnamese.
  Install PaddlePaddle 3.2.0 from its official CPU/GPU installation instructions
  first, then install `requirements-recognition.txt`.
- Music: recognition artifact contract exists, but no production OMR engine is
  selected. HOMR remains a benchmark candidate pending license review and
  representative corpus tests.

See `docs/RECOGNITION_ENGINE_SELECTION_VI.md`.

## Non-negotiable musical invariants

- Preserve confirmed pitch, exact rational duration, rests, ties, accidentals,
  repeats, beams, tuplets, voice/staff assignment, and measure structure.
- Never add notes or rests to complete a measure.
- Layout may reposition visual objects but must not change musical semantics.
- Lyrics may span multiple notes; preserve melisma/extenders.
- Uncertain notation remains REVIEW; never silently guess.
- Keep source evidence and original source bytes immutable.
- Target 16:9 widescreen output for choir projection.

## Run locally

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p "test_native_*.py" -v
streamlit run app.py
```

The current Streamlit interface exposes source analysis. OCR inference, OMR,
text-first composition UI, and PDF rendering are not yet wired as a complete
user workflow.
