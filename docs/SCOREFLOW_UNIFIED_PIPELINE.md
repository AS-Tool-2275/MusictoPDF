# ScoreFlow — Python-native unified pipeline

Status: Python-native foundation, Source Analyzer, independent recognition
contracts, optional Vietnamese OCR adapter, and the first Text-First layout
module are implemented. Actual OMR inference, full semantic reconciliation,
native vector engraving, and end-to-end PDF release remain unimplemented.

## Governing architecture

Only Python-native components are allowed in the active runtime. Verovio is
not a renderer, fallback, or runtime dependency. Previous implementation
artifacts remain on the Git archive branch and are not part of the active app.

### 1. Source Analyzer
- Accept PDF, PNG, JPEG, and TIFF.
- Validate signatures and enforce upload, page/frame, and pixel limits.
- Preserve original bytes and SHA-256.
- Rasterize PDF pages at controlled DPI; do not resize raster-image inputs.
- Record per-page image hashes, geometry, and conservative staff candidates.
- Staff candidates are geometric evidence only, not recognized music.

### 2. Independent recognition agents

Both agents consume the same immutable source pages and produce independent,
source-linked artifacts.

**Text Recognition**
- Vietnamese OCR candidate: optional PaddleOCR 3.8.0 / PP-OCRv6 adapter.
- Preserve exact recognized strings, confidence, polygons, page identity, and
  source hashes.
- Do not autocorrect Vietnamese or guess whether a span is lyric, chord, title,
  verse marker, or composer. Unclassified output remains UNKNOWN/REVIEW.

**Music Recognition**
- Contract exists for note/rest candidates, pitch, exact rational duration,
  staff, voice, confidence, and source evidence.
- A production OMR inference engine has not been selected.
- No candidate may silently invent missing notes, rests, pitch, or duration.

The first review-only text classifier uses staff-relative geometry to suggest lyric/chord roles; it never confirms these roles automatically. Title, composer, and section-label classification remain open. The agents never mutate each other's artifacts. Their outputs can be joined
only when both refer to the same source hash.

### 3. Semantic reconciliation

The reconciler will associate text and note candidates using source page,
system/staff identity, source order, and measured geometry. It must preserve
unresolved alternatives as REVIEW. Lyric syllabification, chord identity,
measure interpretation, and note-to-syllable links must not be guessed.

### 4. Text-First Layout — first core module implemented

The first layout module is in `scoreflow/layout/text_first.py`.

For each verse:
1. Gather the recognized lyric tokens for every source system in reading order.
2. Keep token identity, source order, syllabic value, and melisma extender.
3. Measure every token using the actual font file and its glyph metrics.
4. Place the text left-to-right at a fixed 31 px font size with a consistent
   inter-token gap.
5. Check each line against its available width. If it cannot fit, return a
   layout error/REVIEW. Never shrink, overlap, wrap, or rewrite the lyric
   silently.
6. Place the verse separator 20 px below the lowest text extent.
7. After all system lines of the current verse have a PASS text layout,
   authorize notes for that verse; then proceed to the next verse.

This module does not yet decide lyric syllables from raw OCR phrases, infer
source system top coordinates, or map tokens to note events. Those are explicit
inputs from upstream recognition/reconciliation. It is a geometry engine, not
an OCR classifier.

### 5. Note placement

After the complete text layout for the expected verses is PASS:
- Place confirmed note/rest events against verified musical anchors.
- Preserve exact pitch, rational duration, event order, ties, slurs,
  accidentals, beams, tuplets, repeats, voice/staff assignments, and measure
  structure.
- Layout may move graphical objects only. It may not alter musical meaning.
- Do not add notes/rests to fill incomplete measures.

### 6. Verse composition and native vector output

Compose the score using the validated text rows and note geometry. Implement a
Python-native vector renderer for staff lines, clefs, noteheads, stems, beams,
rests, accidentals, ties/slurs, lyrics, chords, and page/system breaks. The
renderer is not implemented yet; no PDF is labeled release-ready.

Target output: 16:9 widescreen projection, with legible lyrics and collision-
free spacing.

### 7. Independent release gate

- Confirm source-to-output event-signature equivalence.
- Verify lyric/chord completeness and evidence mapping.
- Check text collisions, line overflow, clipping, staff geometry, and page
  boundaries independently of the renderer.
- Keep uncertain symbols in REVIEW.
- Deliver PDF, canonical semantic artifact, layout manifest, and validation
  report only after all release gates pass.

## Implementation state

| Component | State |
|---|---|
| Python-native Streamlit shell | Implemented |
| Source validation and rasterization | Implemented; CI validated |
| Staff-group geometry candidates | Implemented; geometry only |
| Independent text/music artifact contracts | Implemented; CI validated |
| Optional Vietnamese PaddleOCR adapter | Implemented; fake-pipeline CI; live model accuracy unverified |
| Production OMR inference | Not selected / not implemented |
| Semantic classification and reconciliation | Not implemented |
| Text-first fixed-31px layout core | Implemented; CI validation pending |
| Lyric-to-note allocation | Not implemented |
| Note engraving | Not implemented |
| Python-native vector renderer | Not implemented |
| End-to-end PDF and musical QA | Not implemented |

No previous Verovio runtime or layout code is imported by this pipeline.

## Python-native recognition pipeline additions (2026-12-29)

### Staff-system geometry candidates

Source Analyzer first detects individual five-line staff candidates. It then groups adjacent candidates only when their horizontal overlap, inter-staff vertical gap, and line-spacing similarity pass conservative thresholds. The output is a geometric system candidate, not proof of a brace, voice relationship, or instrument assignment.

### Text-lane candidate classification

Raw OCR spans retain their source polygons and confidence. A geometry classifier may tag a span as a chord-lane, lyric-lane, or verse-marker candidate when its text pattern and position relative to a staff-system candidate agree. All such tags remain REVIEW. Title, composer, credit, and ambiguous spans remain UNKNOWN; no confidence is upgraded to CONFIRMED by geometry alone.

### Parallel recognition orchestration

Text and Music agents use separate typed contracts and run in parallel by default. Each result is validated independently against the source SHA-256. An exception in one agent is recorded without discarding a successful peer artifact. The orchestrator creates a RecognitionBundle only when both agents return valid artifacts for the exact same source. Semantic reconciliation remains a later stage.

### Current release boundary

The optional PaddleOCR adapter is implemented but live model inference and Vietnamese score-corpus accuracy are not accepted yet. No production OMR engine is selected. Text-first engraving and vector PDF rendering remain unimplemented.
