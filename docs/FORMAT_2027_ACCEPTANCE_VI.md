# ScoreFlow 2027 presentation acceptance profile

**Purpose:** visual and functional acceptance reference for the ScoreFlow 2027 projection layout.
This is a layout contract, not a source of musical content.

## Reference observations

The supplied `2027 Le Thanh Gia(3).pdf` reference contains 9 landscape pages. All pages
are 1152 × 648 pt (16:9). The rendered pages show:

- large, bold Vietnamese lyrics placed immediately below their corresponding notation;
- section/title labels and composer credits where present;
- chord labels above the staff;
- numbered verses and refrain markers;
- both single-staff and grand-staff passages (the grand-staff examples appear on pages 5–6);
- multiple verse rows on a system (notably pages 3, 5 and 7);
- a 6/8 passage on page 7 alongside other meter contexts;
- variable system density: pages 1–3 and 5–9 use different numbers of systems, and page 8 visibly fits five systems.

The reference PDF uses embedded legacy VNI text fonts whose Unicode extraction mappings are
incomplete. Rendered page images, not extracted text strings, are authoritative for visual
inspection of this reference. New ScoreFlow output must use Unicode Vietnamese text with a
verified font and must not inherit the reference's legacy encoding limitation.

## Output contract

1. **Canvas:** landscape 16:9 on every page. The output is a true vector score PDF with selectable
   Unicode lyrics; the original page image is not used as a page background.
2. **Score content:** preserve source pitch, octave, exact rational duration, onset, accidental,
   tie, slur, beam, tuplet, barline, repeat/ending, voice and staff assignments. No note or rest
   may be inserted, removed, padded or reordered to make the page fit.
3. **Text layers:** keep title/credit, lyric, verse marker and chord candidates separate until
   reviewed reconciliation. Preserve Vietnamese diacritics with NFC normalization and a
   Unicode-capable font. Lyrics and chords must be explicitly anchored to events before
   engraving; a spatially plausible guess is a REVIEW proposal, not a confirmed mapping.
4. **Staff/system layout:** support one or more staves within a system, including grand staff.
   Preserve source order and measure boundaries. Pack complete systems vertically according
   to measured height and lyric-lane count; do not impose a fixed four-systems-per-page rule.
   A system that cannot fit at the fixed projection size must trigger REVIEW/FAIL rather than
   shrinking lyrics or clipping content.
5. **Verse layout:** keep each verse/chorus in its own explicit lane and retain its source order.
   The number of lyric rows is a layout input. No verse identity, syllable boundary, melisma or
   extender may be inferred solely from row proximity or a tie.
6. **Chords:** preserve chord identity and explicit event anchor. Chord typography may be
   normalized only when the normalized text is semantically equivalent and the source spelling
   is retained in evidence.
7. **Page flow:** page breaks occur only at complete system/measure boundaries. Section titles
   and credits remain associated with their source section. Multi-song source PDFs must be
   segmented into separate score sections before canonical score creation; key, meter or title
   changes are never enough by themselves to silently merge separate songs.
8. **Release gate:** canonical semantic QA, theory QA, layout integrity and actual-PDF visual
   QA must all pass. Any unresolved OCR/OMR candidate, anchor ambiguity, unsupported notation,
   missing font or text collision remains REVIEW and cannot be labeled release-ready.

## Regression checks

- inspect every rendered page at presentation size;
- confirm a 16:9 page ratio on all pages;
- confirm vector drawing content and selectable, correctly encoded Vietnamese text;
- confirm multi-staff systems, multi-verse lanes, chord labels, section labels and meter changes;
- compare pre/post semantic hashes and event ID order;
- detect collisions, overflows, clipped margins, duplicate chord labels and missing final lyric;
- confirm output has no cropped source-page image background.

A green unit-test suite proves software behavior only. It does not establish OMR accuracy,
deployment success or musical equivalence on an unreviewed real score.
