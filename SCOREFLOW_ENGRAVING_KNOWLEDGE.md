# ScoreFlow Musical Notation & Native Engraving Knowledge

Version: 2.0
Scope: notation semantics, lyric underlay, layout invariants, and the planned
Python-native engraving engine.

This document is an implementation reference, not permission to invent
notation absent from the source. Source evidence takes priority. Ambiguous
musical intent is reported for review.

## 1. Rhythm, note values and beams

- MusicXML stores each beam level independently. Level 1 is the primary
  eighth-note beam; higher levels represent shorter subdivisions.
- Beam groups clarify meter and beat grouping, not merely physical proximity.
- A group containing an eighth note followed by two sixteenth notes normally
  has a primary beam across all three and a secondary beam across the two
  sixteenths.
- A pair of adjacent notes is not automatically a beam group. Consider meter,
  beat boundaries, rests, tuplets, voice, phrase structure, and source notation.
- Do not beam across a barline by default.
- Never change note duration to make a beam pattern visually convenient.
- Tuplets retain exact timing semantics and explicit visual grouping where
  the source supports it.

Reference: MusicXML beam element:
https://www.w3.org/2021/06/musicxml40/musicxml-reference/elements/beam/

## 2. Staff geometry and score spacing

- A standard staff has five evenly spaced lines. Spaces and ledger lines use
  the same staff-space grid.
- Pitch interpretation depends on clef, staff, key signature, and local
  accidentals. Each staff and voice must be analyzed explicitly.
- Horizontal spacing is proportional and collision-aware. Account for rhythm,
  accidentals, dots, tuplets, chords, and text extents.
- Vertical spacing must account for noteheads, ledger lines, stems, beams,
  slurs, articulations, dynamics, chords, and every lyric verse.
- The gap between systems is normally larger than the gap between staves
  within one system. Expand it when content requires more room.
- Keep output geometry stable and traceable. A layout optimization may move
  visual objects, but it cannot rewrite musical events.

## 3. Lyrics and vocal underlay

- Lyrics attach to notes; they are not an extra musical voice.
- Multiple verses are separate, independently laid out lyric rows.
- A syllable may span several notes. MusicXML lyric extenders describe melisma
  progression using start, continue, and stop.
- Word fragments use the syllabic values begin, middle, end, and single.
- A tie, slur, and lyric extender are different concepts. Preserve their
  meanings independently.
- Punctuation precedes the lyric extender. The extender must stop at the
  source-supported end of the sung syllable.
- Do not force verses with different source rhythms onto an invented note map.

References:
- https://www.w3.org/2021/06/musicxml40/musicxml-reference/elements/extend/
- https://www.w3.org/2021/06/musicxml40/musicxml-reference/examples/extend-element-lyric/
- https://www.w3.org/2021/06/musicxml40/musicxml-reference/data-types/start-stop-continue/

## 4. Chords and other indications

- Chord symbols occupy a dedicated lane above the staff/system to which they
  apply. Preserve their source-backed measure, staff, and rhythmic association.
- Do not map chords by horizontal coordinate alone when multiple staves or
  systems overlap.
- Measure the complete chord spelling with the actual selected font.
- Chord labels must not collide with the previous system's lyric rows or the
  next system's notes.
- Dynamics and tempo indications normally remain above the staff.
- A verse/chorus label such as D.K. is not a repeat instruction unless source
  notation and musical context establish that meaning.

## 5. Text-First Engraving contract

The active design works at verse scope rather than placing notes system by
system before the text is known:

1. Collect the complete lyric text for one verse across all source systems.
2. Establish line breaks, syllable order, punctuation, melisma spans, and verse
   identity.
3. Allocate text rows and horizontal positions across the full sequence of
   systems before placing the verse's notes.
4. Compose subsequent verses against the same global system geometry.
5. Place only confirmed note/rest events without changing musical semantics.
6. Place the verse separator after text composition. Current target: about
   20 px below the final lyric line, calibrated to the output coordinate space.
7. Run collision, clipping, wrapping, and page-boundary checks.

The algorithm may adjust positions and spacing only. It must not add, remove,
transpose, shorten, lengthen, or reassign notes/rests to make a layout fit.

## 6. Python-native renderer contract

The planned renderer consumes the canonical ScoreFlow domain model and a
validated layout model. It must explicitly implement glyph metrics, notehead,
stem, beam, accidental, rest, tie/slur, staff-line, lyric, chord, spacing, and
page/system geometry.

It must not call Verovio or silently fall back to another engraving engine.
Renderer provenance must identify the actual engine and version. A preview
must not be labeled release-ready until independent semantic and visual QA
passes.

## 7. Safe automation and release checks

- Preserve exact rational durations and stable event IDs.
- Preserve confirmed pitch, rest, tie, slur, accidental, repeat, voice, and
  measure structure through every layout stage.
- Compare pre-layout and post-layout musical event signatures.
- Keep source geometry and confidence attached to recognition results.
- Mark uncertain notation REVIEW; never silently repair a source ambiguity.
- Raster-check the actual PDF independently of renderer reports.

## 8. Required regression cases

1. Two sixteenth notes in one rhythmic group: two beam levels.
2. Eighth + two sixteenths: primary beam across all three, secondary over the pair.
3. Isolated sixteenth: a flag is valid and is not treated as a missing beam error.
4. Malformed explicit beam sequence: REVIEW, not guessed repair.
5. Three verses under one melody: three independent lyric rows.
6. Melisma in one verse but not another: independent verse alignment/extenders.
7. Ledger lines and dense chords: spacing changes without pitch/duration changes.
8. Low lyric row with chord lane: system gap expands by measured extents.
9. Tuplets, pickup measures, and incomplete source bars: preserve exact source timing.
