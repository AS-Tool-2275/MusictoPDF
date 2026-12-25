# ScoreFlow Unified Pipeline — V1 Engraving + V2 Recognition and QA

Status: architecture contract for the next implementation pass.
This document defines one authoritative flow. It does not claim that every stage is already wired to this contract.

## Goals

- Keep V1's successful engraving behavior: phrase-aware measure grouping, dynamic-programming system breaks, measured width estimation, native MusicXML lyric placement, and balanced page packing.
- Keep V2's stronger source recognition, Vietnamese OCR, chord reconstruction, musical-structure checks, provenance, and PDF geometry QA.
- Never allow two layout engines to compete or let the renderer silently reflow a layout approved by the optimizer.
- Preserve source musical events unless a narrowly-scoped, evidence-backed repair is explicitly approved.

## Single canonical artifact

Every stage consumes one immutable input MusicXML and produces a new versioned output MusicXML plus a JSON report. The orchestrator updates `canonical_musicxml` only when the stage reports PASS and its invariants pass. REVIEW artifacts remain inspectable but cannot silently replace the canonical artifact.

Required invariants:
- Note/rest event signature, pitches, durations, ties, tuplets, voices, staff assignments, measure order, and source partial-measure status are preserved by non-musical stages.
- No automatic note/rest padding.
- Lyrics are mapped in reading order: staff/system → lyric verse row → left-to-right syllable/note anchors. Melisma uses one lyric syllable plus MusicXML extender start/continue/stop.
- Chords are attached to the intended measure/staff and have a dedicated lane above that staff.
- Repeat/Volta/Segno/Coda/Fine/D.C./D.S. semantics are represented as MusicXML structures/directions, not guessed from text alone.

## Authoritative end-to-end sequence

1. **Input and profile resolution**
   - Classify PDF, image, or MusicXML.
   - Resolve page selection, page profile, target dimensions, margins, and the one selected font file.
   - Inspect embedded fonts and select text extraction only when the character map is trustworthy; otherwise use rendered-page OCR.
   - Produce a source inventory and immutable original-source copy.

2. **Source analysis and preprocessing (PDF/image only)**
   - Detect pages, systems, staves, measure regions, lyric lanes, chord lanes, title/metadata zones, and notation symbols.
   - Produce separate OMR and OCR image copies. Mask lyric/chord text only on the OMR copy; never alter the original evidence image.
   - Preserve coordinates and source-page/system identifiers for all OCR objects.

3. **OMR / MusicXML acquisition**
   - Run OMR once for all selected pages.
   - Record source meter/key/clef evidence and OMR confidence.
   - Do not infer missing musical events from expected meter.

4. **Musical event reconciliation**
   - Reconcile only unsupported boundary rests when independent source evidence proves they are OMR artifacts.
   - Explicit user-approved manual measure merges may run here.
   - Compare event signatures before/after each transformation. Reject any unauthorized event change.

5. **Lyrics and section recovery**
   - OCR lyrics from the original source image, grouped by page, staff/system, verse row, and x-coordinate.
   - Align syllables using note anchors, horizontal order, rhythmic context, and staff identity.
   - Preserve multiple verses as separate lyric numbers under one melody staff; do not convert them into extra voices.
   - Preserve melisma with extender elements and retain unresolved words in the review report.
   - Identify verse/chorus sections without renumbering unrelated lyric rows.

6. **Chord and notation-structure recovery**
   - OCR chord symbols in their own source lane; parse and map only high-confidence symbols.
   - Retain unresolved chords for review; never substitute a guessed chord.
   - Recognize barlines, forward/backward repeats, nested repeat scopes, first/second endings, Segno, Coda, Fine, D.C. and D.S. with source coordinates and confidence.
   - Build an explicit navigation graph/stack and validate playback order. Do not treat D.K. or section labels as repeat marks.
   - Write recognized semantics to MusicXML and keep the source recognition report.

7. **MusicXML semantic preflight**
   - Validate schema, measure order, durations, partial measures, clef/key/time per staff, accidentals, ties, tuplets, lyrics, harmonies, repeat/ending pairing, and navigation targets.
   - This stage diagnoses; it must not rewrite pitches/durations to make the score look valid.
   - If a critical structural ambiguity remains, stop at REVIEW before layout.

8. **Typography resolution (before layout)**
   - Register and verify the exact same Unicode font file/family for width measurement and Verovio.
   - Use V1's lyric and chord typography defaults as the baseline.
   - Measure actual text extents with the selected font, not character-count estimates.
   - Keep original lyric size whenever possible. If horizontal packing cannot achieve the 3 mm word-gap target, try 5%, 10%, then 15% reductions; never shrink below 85% of the chosen baseline without user approval.

9. **Choose exactly one layout authority**
   - **Source-preserving mode:** use only when source system-to-measure mapping is high-confidence and one-to-one. Preserve source system breaks; apply typography and vertical spacing only. Do not also run dynamic-programming reflow.
   - **V1 optimized mode:** otherwise use V1's measure-width estimator + phrase-aware dynamic programming + vertical page packing. Respect measure boundaries, ties, section boundaries, repeats/endings, and common breaks across all staves/parts.
   - The chosen mode is recorded once in a layout manifest. No later stage may change system/page breaks except a controlled QA correction pass that re-enters this same authority.
   - If neither mode can produce a safe layout, stop at REVIEW; do not invoke a second renderer/layout fallback that silently changes it.

10. **Render**
    - Render the layout-locked MusicXML with Verovio using encoded system/page breaks.
    - Renderer is an engraver only, not a second layout optimizer.
    - Export vector PDF and renderer diagnostics. Confirm physical page size, font registration, SVG lyric completeness, and musical event signature.
    - MuseScore may be used as an independent visual cross-check, not as a competing production layout authority.

11. **PDF geometry QA**
    - Inspect actual PDF text/staff bounding boxes.
    - Check each lyric row against its own staff/note region.
    - Check left/right word gaps (minimum 3 mm), text collisions, page bounds, and chord-to-staff clearance.
    - Check the last lyric row of system N against the chord lane and top staff region of system N+1. If x-ranges overlap, enforce the measured vertical clearance; do not rely only on a fixed global system distance.
    - Verify all expected lyric and chord tokens are represented; report OCR uncertainty separately from rendering omissions.

12. **Bounded correction loop**
    - Maximum two automatic layout correction attempts.
    - Horizontal word-gap failure: remeasure text, then try font scale 0.95, 0.90, 0.85 in that order, or reflow with the same selected layout authority.
    - Vertical lyric/staff or lyric/chord collision: increase the affected system distance/chord lane using measured bounding boxes, then re-render.
    - Never change pitches, durations, rests, ties, lyrics, chord identity, or repeat semantics in this loop.
    - If still failing, produce a REVIEW preview and exact collision coordinates; do not claim PASS.

13. **Release gate and outputs**
    - PASS requires semantic MusicXML QA, source/OCR confidence gates, font registration, renderer PASS, event-signature preservation, complete SVG/PDF text checks, and PDF geometry PASS.
    - REVIEW is a valid diagnostic outcome but is never labeled release-ready.
    - Deliver PDF, canonical MusicXML, OMR/source reports, layout manifest, renderer report, and PDF visual QA report.
    - Keep the visible UI concise: Process log and final QA summary; internal intermediate runs remain hidden.

## Module ownership (no overlapping authority)

- Source Analyzer / preprocessing: source geometry and masks only.
- OMR: note/rest/staff event acquisition only.
- Lyrics OCR: lyric text and lyric-to-note mapping only.
- Chord OCR: harmony recognition and MusicXML harmony insertion only.
- MusicXML QA / theory QA / repeat QA: validation and semantic interpretation only.
- Typography: font choice and text metrics only.
- Layout optimizer: the sole authority for system/page breaks.
- Verovio renderer: engraving of locked MusicXML only.
- PDF Visual QA: measure output geometry and return diagnostics; it does not mutate MusicXML.
- Orchestrator: stage order, canonical artifact promotion, invariant checks, bounded retry, and final release decision.

## Current integration risks to resolve before claiming this architecture is implemented

- The current Streamlit orchestration is monolithic and must be moved behind a single pipeline controller with explicit stage results.
- Source-preserving and optimized layout paths must be mutually exclusive, selected once, and recorded in a manifest.
- The direct Verovio path must be the only production renderer for layout-locked output; a fallback must not silently reflow.
- Current CI run 51767125091 failed three tests: TTE font-name detection and two PDF geometry fixtures. These must be fixed before the unified flow is treated as green.
- The latest PDF from representative inputs must be visually inspected after rendering; unit tests alone do not prove that lyric/chord overlap is fixed.
