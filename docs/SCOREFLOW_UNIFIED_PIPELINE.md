# ScoreFlow — Python-native pipeline specification

This document defines the active target pipeline. The previous
Score Reader / Verovio implementation is retained only on the Git archive branch.

## 1. Source Analyzer

- Accept PDF, PNG, JPEG, and TIFF.
- Validate file signatures and guard against oversized uploads, excessive
  page counts, decompression bombs, and password-protected PDFs.
- Preserve source bytes and record SHA-256.
- Rasterize PDF pages at a controlled DPI; raster-image input is not resized.
- Record page order, dimensions, rotation, image hashes, and geometric
  candidates for staff groups.
- Do not erase lyrics, chords, title text, or notation from the authoritative
  source. Derived analysis views must remain traceable to the source page.
- Staff detection is evidence, not music recognition. It must not infer notes,
  clefs, meter, key, or barlines.

## 2. Independent recognition producers

The Text Recognition Agent and Music Recognition Agent consume the same
immutable source-page references independently.

### Shared evidence contract

Every recognition span/event carries:
- the original source SHA-256;
- a zero-based source page index and derived page-image SHA-256;
- a normalized page-relative bounding box;
- a stable artifact-local identifier and source order;
- confidence and an explicit CONFIRMED/REVIEW/REJECTED state.

A producer cannot attach evidence from another source file. The reconciler may
combine text and music artifacts only when their source SHA-256 values match.
An unresolved symbol is REVIEW, not a placeholder value.

### Text Recognition Agent

- Detect title, composer, lyrics, verse labels, chord symbols, and non-lyric
  credits in distinct source regions.
- Preserve original text, source coordinates, page/system/verse scope,
  confidence, and crop/page provenance.
- Keep each verse separate; do not merge lines merely because their text looks
  similar.
- Do not create lyric syllables from title, copyright, links, or metadata.

### Music Recognition Agent

- Detect staff geometry, clefs, key/time signatures, barlines, noteheads,
  rests, accidentals, beams, ties, slurs, voices, and staff membership.
- Emit pitch and duration only when evidence supports them.
- Preserve source order and exact rational durations.
- A CONFIRMED pitched event requires pitch and exact duration. A rest requires
  duration and must not carry pitch.
- Mark uncertain symbols for review. Never fill an incomplete measure by
  inserting a note or rest.

The agents are independent producers. They must not mutate each other's
artifacts or write concurrently to a shared MusicXML document.

## 3. Semantic reconciliation

A reconciler joins text and music artifacts through explicit source geometry
and confidence-aware mappings. It validates ordering, staff/voice assignment,
measure boundaries, lyric extenders, and source references.

Ambiguity is a review state, not permission to guess. Every confirmed musical
event must retain a stable event identifier and source provenance.

## 4. Text-First Engraving Algorithm

The algorithm works at verse scope rather than one staff system at a time:

1. Collect the complete lyric text for one verse across every source system.
2. Establish line breaks, syllable order, punctuation, melisma/extender spans,
   and verse identity.
3. Allocate the verse's text rows and horizontal positions across the full
   sequence of systems before placing any notes for that verse.
4. Compose subsequent verses using the same global system geometry and
   independently measured text bounds.
5. Place the confirmed note/rest events below or around the text rows without
   changing pitch, duration, event order, ties, slurs, accidentals, or rests.
6. Place verse separators after the text composition is complete. The current
   design target is approximately 20 px below the final text line, calibrated
   to the final output coordinate system and font metrics.
7. Run collision, clipping, line-wrap, and page-boundary checks.

The algorithm may adjust graphical positions and spacing only. It may not add,
remove, transpose, shorten, lengthen, or reassign musical events to make a
layout fit.

## 5. Native engraving and output

The native renderer converts the validated semantic/layout model into vector
graphics. It must explicitly implement glyph metrics, notehead/stem/beam
geometry, accidentals, ties/slurs, rests, staff lines, lyrics, chords, spacing,
and page/system breaks. It must not invoke Verovio or silently fall back to
another engraving engine.

The target presentation is 16:9 widescreen for projection. Output remains
preview-only until independent semantic and visual validation passes.

## 6. Independent release gate

- Compare the source musical event signature with the post-layout signature.
- Confirm pitch, duration, rest, tie, slur, accidental, repeat, and measure
  invariants.
- Confirm lyrics and chord symbols map to their source regions and verses.
- Raster-check the rendered PDF independently of the renderer's own report.
- Check staff/system counts, collisions, clipping, contrast, text size, and
  page distribution.
- Mark release-ready only when all required checks pass; otherwise retain a
  preview and an explicit REVIEW report.

## 7. Current milestone boundaries

Implemented: Python-native app shell, canonical music domain model, source
validation/rasterization, provenance hashes, conservative staff-group
candidate detection, and independent recognition artifact contracts.

Not implemented: text recognition, music recognition, semantic reconciliation,
Text-First Engraving, note composition, native vector renderer, and production
PDF release gate.
