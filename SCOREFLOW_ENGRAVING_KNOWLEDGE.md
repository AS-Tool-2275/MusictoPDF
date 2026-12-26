# ScoreFlow Musical Notation & Engraving Knowledge

Version: 1.0
Scope: general notation and score-engraving rules used by the ScoreFlow recognition, MusicXML, layout, renderer and QA stages.

This document is an implementation reference, not permission to invent notation absent from the source. Source evidence takes priority. Ambiguous musical intent is reported for review.

## 1. Rhythm, note values and beams

### Beam-level mapping

MusicXML encodes each beam level as a separate `<beam>` child of a note. The standard levels are:

| Written value | Beam level |
|---|---:|
| Eighth note | 1 (primary beam) |
| Sixteenth note | 2 (secondary beam) |
| Thirty-second note | 3 |
| Sixty-fourth note | 4 |
| 128th note | 5 |
| 256th note | 6 |
| 512th note | 7 |
| 1024th note | 8 |

The beam value is one of `begin`, `continue`, `end`, `forward hook`, or `backward hook`. Beam number 1 is the eighth-note beam; each additional level represents the next shorter written value. See the official MusicXML beam reference: https://www.w3.org/2021/06/musicxml40/musicxml-reference/elements/beam/

### Example: two adjacent sixteenth notes

When two sixteenth notes belong to the same rhythmic group, the normal beamed representation has two parallel beam levels connecting the same pair. It does not alter their duration.

```xml
<note>
  <pitch><step>C</step><octave>4</octave></pitch>
  <duration>1</duration><voice>1</voice><type>16th</type>
  <beam number="1">begin</beam>
  <beam number="2">begin</beam>
</note>
<note>
  <pitch><step>D</step><octave>4</octave></pitch>
  <duration>1</duration><voice>1</voice><type>16th</type>
  <beam number="1">end</beam>
  <beam number="2">end</beam>
</note>
```

If the two sixteenth notes are not in the same beat/subdivision group, or a rest, barline, syncopation, phrase or source convention separates them, they may appear as individually flagged notes or in different groups. Adjacency alone is not enough to decide. Meter and beat grouping must be read first.

### Mixed rhythmic values

A group containing an eighth followed by two sixteenths normally has:
- beam level 1 across all three notes;
- beam level 2 only across the two sixteenth notes.

For a group of thirty-second notes, level 3 is added on the relevant notes. Partial beams/hooks are used to show subdivisions when a full secondary beam would imply the wrong grouping.

### Grouping policy

- Beams clarify the beat and subdivisions, not just the physical proximity of noteheads.
- In simple meter, preserve the beat structure and the expected half-measure or beat divisions for the meter.
- In compound meter, group according to the compound pulse and show the subdivision clearly (for example, 6/8 is generally perceived in two dotted-quarter pulses, not six unrelated eighth-note beats).
- Do not beam across a barline by default.
- Do not join notes belonging to different voices/staves merely because their x-coordinates are close.
- Vocal beaming follows modern rhythmic notation; lyrics do not imply that all syllables must be flagged separately. Use beams to make rhythmic grouping clear.
- Tuplets retain both timing semantics (`time-modification`) and visual tuplet notation (`notations/tuplet`) where needed.

### Stem direction and beam placement

- For a single melodic voice on one staff, notes on the middle line or above normally take down-stems; notes below the middle line normally take up-stems. The renderer may apply grouping-aware exceptions.
- For a beamed group, choose a consistent group direction using the note positions and standard engraving rules; avoid flipping stems note-by-note within one group.
- Stems attach cleanly to the beam. Beam slope should follow the outer-note contour where appropriate; use a horizontal beam when the outer notes are at the same pitch or the contour does not justify a slope.
- Normal stems, ledger lines, beam thickness and staff-line weights must remain visually distinct.

Reference: MusicXML notation basics (stems and beams): https://www.w3.org/2021/06/musicxml40/tutorial/notation-basics/

## 2. Staff geometry and score spacing

- A standard staff has five evenly spaced lines. Spaces, note positions and ledger lines use the same staff-space grid.
- Ledger lines continue the staff spacing and extend slightly beyond the notehead; crowded ledger lines should be resolved with horizontal spacing before arbitrary pitch/note movement.
- Clef and staff number determine pitch interpretation. Staff 1 and staff 2 must be analyzed independently when both exist.
- Horizontal measure spacing is proportional, not equal-per-note and not strictly duration-times-two. It balances rhythmic duration, note density, accidentals, dots, tuplets, chords and text extents.
- Vertical spacing is collision-aware. Notes, ledger lines, stems, slurs, articulations, dynamics, chord labels and lyrics projecting from one staff must not collide with another staff/system.
- The distance between systems is normally greater than the distance between staves within one system. It must expand for dense material, extra lyric verses or chord lanes, rather than using one fixed global distance for every system.
- Balance the music block against page margins and number of systems. Avoid orphaned short final systems when a better safe partition exists.

Engraving reference: Essential Dictionary of Music Notation, spacing and vertical spacing: https://musescore.org/sites/musescore.org/files/2022-02/EssentialDictionaryOfMusicNotation_0.pdf
Verovio reference: https://book.verovio.org/advanced-topics/layout-options.html

## 3. Lyrics and vocal underlay

### Mapping model

- Lyrics are attached to notes using MusicXML `<lyric>` elements, not represented as separate note events or extra voices.
- Multiple verses are represented by multiple lyric elements with distinct `number` values on the same melody notes.
- Each lyric verse is laid out and QA-checked independently.
- Normal syllables/words are centered beneath their corresponding notehead where possible.
- In a melisma (one syllable sung over several notes), align the lyric flush-left with the first notehead and use an extender to the end of the melisma.
- For a word divided across notes, use `syllabic` values `begin`, `middle`, `end`, or `single`, with hyphens between syllables.
- A tie and a melisma are not the same musical symbol. Lyric extenders describe the vocal text underlay; ties/slurs describe musical connections. Preserve both semantics independently.
- Punctuation precedes lyric extender lines. Extender lines should stop at the last note of the sung syllable, not continue to the end of a long note's full graphic width.
- When verses have different rhythms, do not force them onto the same note map. Use source-backed cue-size notes/rests or flag for review; do not fabricate additional melody events.

MusicXML uses `<syllabic>`, `<text>`, `<extend>` and multiple numbered `<lyric>` elements. Reference: https://www.musicxml.com/musicxml-reference/examples/lyric-element/
Engraving reference for melisma alignment, extender lines and numbered verses: https://musescore.org/sites/musescore.org/files/2022-02/EssentialDictionaryOfMusicNotation_0.pdf

## 4. Chord symbols and other staff indications

- Chord symbols belong to a dedicated lane above the staff/system to which they apply.
- Preserve the association with the intended measure, staff and rhythmic location; do not map a chord using x-coordinate alone when multiple systems/staves overlap.
- Chord text width is measured using the actual rendering font and complete chord spelling (alteration, quality, extension and bass inversion).
- A chord lane must not overlap the preceding system's final lyric row or the next staff's notes.
- Dynamics and tempo indications normally remain above the staff to avoid lyric collisions.
- Do not treat a verse/chorus label such as D.K. as a repeat instruction unless the notation and musical context explicitly establish that meaning.

## 5. MusicXML and renderer implementation contract

### MusicXML

- `<duration>` and timing/voice structure preserve the musical event; `<type>`, `<stem>`, `<beam>`, `<notations>` and lyric fields carry notation/display information.
- Each beam level is explicit and independent.
- Preserve source `<beam>`, `<stem>`, ties, tuplets, accidentals, lyric numbers, syllabic data and extenders through non-musical layout passes.
- A layout optimizer may modify page/system directives and supported typography/layout metadata only. It must not reconstruct, reorder or delete notes to make the page fit.

### Verovio

- The selected layout authority writes system/page breaks once. Verovio must render encoded breaks rather than run a second independent reflow.
- Verovio's rhythmic spacing is duration-aware. `spacing-linear` and `spacing-non-linear` tune note/rest spacing.
- `spacing-staff` and `spacing-system` are MEI-unit controls. The default is not a guarantee of collision-free output; vertical extents must be checked after rendering.
- Page width/height, margins, system breaks and font registration must match the selected output profile.
- Verovio documentation: https://book.verovio.org/advanced-topics/layout-options.html

## 6. ScoreFlow implementation policy

The pipeline separates musical interpretation from engraving:

| Module | Responsibility |
|---|---|
| OMR | Recover note/rest events, pitch, duration, staff, voice and visible notation evidence |
| Lyrics OCR/alignment | Recover Vietnamese text and map syllables/verses to note anchors |
| Chord OCR | Recover chord identity and attach it to the right measure/staff |
| Music Theory/Notation QA | Audit clef, key, meter, accidentals, beams, ties, tuplets and repeat structure |
| V1/V2 Layout Controller | Choose one system-break authority and calculate proportional widths/page packing |
| Typography | Measure actual text using the same font used by the renderer |
| Verovio | Engrave the locked MusicXML layout |
| PDF Visual QA | Check the actual rendered staff/text/chord geometry |

### Safe automation

- The current MusicXML Theory Preflight audits explicit beam levels and begin/continue/end/hook sequences.
- Missing beams on isolated short notes are advisory; they are not automatically treated as errors.
- A malformed explicit beam group is REVIEW.
- The preflight does not invent beam groups, change stems or alter durations. Automatic re-beaming requires a confident rhythmic grouping from source evidence and should be added only with dedicated tests for simple/compound meter, rests, tuplets, voice changes, syncopation and vocal syllables.
- Existing beam/stem markup is part of the optimizer's musical-content signature and must remain unchanged during layout.
- Ambiguous source symbols are asked back to the user only after checking the PDF, MusicXML, renderer documentation and repository implementation.

## 7. Test cases required for future notation changes

1. Two sixteenth notes in one rhythmic group: two complete beam levels.
2. Eighth + two sixteenths: primary beam across all three, secondary beam only over the pair.
3. An isolated sixteenth: flag is valid; no automatic error.
4. Malformed beam sequence: missing begin/end or a secondary beam without primary level is REVIEW.
5. Three lyric verses under one melody: three lyric rows, one musical voice.
6. Melisma in one verse but not another: independent verse alignment and extenders.
7. High/low notes with ledger lines: staff spacing adapts without changing pitch.
8. Dense chord lane and low final lyric row: system gap expands by measured extents.
9. Different meters and tuplets: system breaks preserve beat groupings and never alter durations.
