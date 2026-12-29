# ScoreFlow Musical Notation & Python-native Engraving Knowledge

Version: 3.0
Scope: notation semantics, lyric underlay, text-first layout, and the planned
Python-native engraving engine.

This is an implementation reference, not permission to invent notation.
Source evidence takes priority. Ambiguous musical intent remains REVIEW.

## 1. Rhythm and note semantics

- Preserve exact rational durations. Never round durations to fit a page.
- A rest is an event and must retain its exact duration.
- Preserve pitch, voice, staff, measure order, pickup measures, ties, slurs,
  accidentals, repeats, tuplets, and explicit beam levels.
- Beam groups clarify rhythmic grouping; adjacency alone is not sufficient.
- Do not beam across barlines by default.
- Never add notes or rests to complete a measure.
- Do not repair uncertain symbols by guessing.

Reference: MusicXML beam element:
https://www.w3.org/2021/06/musicxml40/musicxml-reference/elements/beam/

## 2. Source geometry and provenance

- The original PDF/image is immutable.
- All analysis occurs on traceable derived page rasters.
- Every recognized text/music candidate carries source SHA-256, page-image
  SHA-256, page index, normalized bounding box, source order, confidence, and
  explicit CONFIRMED/REVIEW/REJECTED state.
- Staff geometry detection is not note recognition.
- The Text and Music agents are independent; they may be reconciled only when
  their source hashes match.

## 3. Text-first lyric layout

For each verse, gather text for all systems in reading order before any note
placement. Preserve token source order, syllabic value, and melisma extender.

- Use actual font metrics, not character-count estimates.
- Current lyric font size is fixed at 31 px.
- Keep a consistent inter-token gap.
- If a line does not fit, fail to REVIEW; do not shrink, overlap, wrap, or
  rewrite text automatically.
- Place the verse separator 20 px below the lowest text extent, measured in
  the output coordinate system.
- Authorize note placement for the current verse only after all of its system
  lines have a complete, passing text layout; then continue with the next verse.

The module accepts already-recognized lyric tokens and system top coordinates.
It does not guess syllable boundaries or note anchors from raw OCR.

## 4. Note and lyric relationship

- Lyrics attach to notes; they are not a separate musical voice.
- Multiple verses are independent lyric rows.
- A syllable may span multiple notes. MusicXML lyric extenders use
  start/continue/stop.
- Word fragments use begin/middle/end/single.
- A tie, slur, and lyric extender have distinct semantics.
- Punctuation precedes the lyric extender.
- Never force verses with different source rhythms onto an invented note map.

References:
- https://www.w3.org/2021/06/musicxml40/musicxml-reference/elements/extend/
- https://www.w3.org/2021/06/musicxml40/musicxml-reference/examples/extend-element-lyric/
- https://www.w3.org/2021/06/musicxml40/musicxml-reference/data-types/start-stop-continue/

## 5. Chords and indications

- Chord symbols occupy a dedicated lane above the staff/system to which they
  apply.
- Preserve source-backed measure, staff, and rhythmic association.
- Do not map chords by horizontal coordinate alone when multiple staves or
  systems overlap.
- Measure chord labels with the actual selected font.
- A section label such as D.K. is not a repeat instruction unless notation and
  musical context establish that meaning.

## 6. Python-native renderer contract

The planned Python renderer consumes a validated semantic model and layout
model. It must implement glyph metrics, notehead/stem/beam geometry,
accidentals, rests, ties/slurs, staff lines, lyrics, chords, spacing, and
page/system geometry.

Verovio is excluded from the active runtime and must not be used as a fallback.
No PDF is release-ready until independent semantic and visual QA passes.

## 7. Required regression cases

1. Sixteenth-note beam groups and explicit beam levels.
2. Isolated short notes that correctly use flags rather than inferred beams.
3. Malformed beam sequences remain REVIEW.
4. Multiple verses under one melody, independently laid out.
5. Melisma in one verse but not another.
6. Dense lyrics and chord lanes without collision.
7. Ledger lines and dense accidentals without changing pitch/duration.
8. Tuplets, pickup measures, and incomplete source bars preserve exact timing.
9. Long lyric rows at 31 px fail safely rather than overlap or shrink.
10. Text-first gate blocks note placement until every expected verse is laid out.
