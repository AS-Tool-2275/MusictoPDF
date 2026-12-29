# ScoreFlow — Python-native music score pipeline

ScoreFlow is a Python-native Streamlit application for source analysis, review-first text/music recognition, canonical music data, text-first layout and vector PDF engraving.

The active architecture is Python-native. No Verovio or other external score renderer is used.

## Current milestones

| Milestone | Current state |
|---|---|
| Source Analyzer | Implemented and tested |
| Phase 2 — Canonical Music Domain Model | Merged to main |
| Phase 3 — Vietnamese Text Recognition Agent | Merged to main; live OCR accuracy still requires corpus validation |
| Phase 4 — Music Recognition Agent | Merged to main; HOMR is optional isolated CLI, not bundled |
| Phase 5 — Text-first layout and vector PDF | Under implementation on PR #39; CI and live Streamlit acceptance are release gates |

## Streamlit workflows

### 1. Analyze a source PDF or image

Upload PDF, PNG, JPEG or TIFF and select **Phân tích nguồn**.

ScoreFlow:
- validates file signatures and source size;
- rasterizes PDF pages without modifying the original file;
- keeps source and per-page SHA-256 hashes;
- detects candidate five-line staves conservatively;
- displays the original page raster and its evidence.

The source-preserving PDF action fits each original page intact to a 16:9 slide. It is a projection copy of the source page, not a reconstructed or editable score.

### 2. Recognize and review text/music

Text OCR is an optional PaddleOCR runtime (requirements-recognition.txt). Text and role predictions remain REVIEW until a person confirms them.

Music recognition uses the Python Music Recognition Agent. It can import ScoreFlow Music OMR JSON v1 or call an externally installed HOMR CLI through SCOREFLOW_HOMR_EXECUTABLE. HOMR and model weights are not installed in the core Streamlit environment.

All model-generated music candidates remain REVIEW. The workflow keeps exact rational pitch, duration and onset values, source/page evidence and the original engine hypothesis. Unsupported or ambiguous notation is not auto-repaired.

For an isolated HOMR installation and local PDF benchmark, see docs/HOMR_ISOLATED_BACKEND_VI.md and scripts/benchmark_homr_pdf.py.

### 3. Engrave a reviewed MusicXML score

The Phase 5 Streamlit workflow accepts a reviewed MusicXML 4.0 file and converts the supported canonical subset to a Python-native vector PDF in 16:9.

Current strict interchange profile:
- score-partwise MusicXML 4.0;
- one part;
- supported note/rest, clef, key/time, accidental, dots, beams, tuplets, ties, slurs, chords, repeats/endings and anchored lyrics represented by the canonical model.

Content outside this profile is rejected instead of silently discarded.

The layout stage:
- measures lyric glyph widths from the actual configured font;
- centres syllables on their explicit note anchors;
- preserves verse number, lyric content, source order and melisma anchors;
- fails closed on word collision or overflow; it does not shrink text or move a syllable to another note;
- preserves exact pitch, duration and onset and never adds notes/rests to fill a measure.

The renderer creates vector PDF pages with selectable text. Semantic validation PASS can produce a release-ready output within the validator's implemented rules. REVIEW produces a watermarked preview only. FAIL blocks PDF creation.

## Important acceptance boundaries

- OMR is probabilistic. Green CI proves code/tests, not that a model read every pitch or rhythm correctly.
- The repository does not include a human-labelled Vietnamese choir-score corpus that supports a corpus-level accuracy claim.
- The direct engraving workflow currently requires reviewed MusicXML. Source PDF upload does not magically become MusicXML without a working OMR result and human review.
- Multi-part scores, unsupported MusicXML semantics, some cross-staff notation, microtonal accidentals and other features outside the renderer profile are fail-closed.
- A rendered PDF must be visually checked against the source score before performance, printing or distribution.
- Streamlit Community Cloud deployment is not claimed by repository CI. A live staging/browser/resource smoke test is required before production release.

## Core architecture

- scoreflow/source: immutable source ingestion, rasterization and staff candidates.
- scoreflow/recognition: text/music agents, source-bound artifacts, human review and evaluation.
- scoreflow/domain: canonical immutable score model, MusicXML v4 codec and semantic validator.
- scoreflow/layout: text-first and event-anchored score layout.
- scoreflow/engraving: Bravura SMuFL assets and Python-native vector renderer.
- scoreflow/presentation: source-preserving widescreen PDF export.

## Run locally

Python 3.11 is the tested runtime.

~~~bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p "test_*.py" -v
streamlit run app.py
~~~

Optional Vietnamese OCR:

~~~bash
python -m pip install -r requirements-recognition.txt
~~~

For local HOMR use, install it in a separate Python environment and set SCOREFLOW_HOMR_EXECUTABLE; do not install it into the ScoreFlow core environment.
