# ScoreFlow Unified Pipeline — V1 Engraving + V2 Recognition and QA

Status: unified V1/V2 layout authority integrated on main; full end-to-end release validation remains in progress.
This document distinguishes implemented behavior from remaining integration and visual-backtest work.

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

9. **Choose exactly one layout authority — IMPLEMENTED**
   - scoreflow_layout_controller.apply_unified_score_layout is the only production entry point for layout selection in Streamlit.
   - When OMR supplies a high-confidence one-to-one map from source systems to contiguous MusicXML measures, source measure starts are locked. The V2 optimizer still calculates actual font widths, lyric verse rows, chord demand, lowest-note clearance and vertical page packing; it writes the only system/page directives.
   - If the source map is missing, ambiguous, or cannot fit the target page width, V1-style global dynamic programming chooses both the number of systems and measure breakpoints. Its objective retains V1's 92% fill target, per-system cost, short-single-measure penalty and tie-aware boundary cost; V2 adds measured lyric/chord width plus lyric continuation, melisma, phrase-end and repeat-boundary evidence.
   - The default DP does not pre-compute an exact system count. An explicit target_system_count is retained only for callers/tests that deliberately request a fixed count.
   - Both paths use the same optimizer for vertical geometry and event-signature preservation. The selected authority and its fallback reason are written into the returned layout report.
   - The Direct Verovio production path receives the encoded breaks. The UI blocks release if an optimized layout is rendered by a fallback that could silently reflow it.
   - If no safe width allocation exists, the stage returns REVIEW; it does not pad, split, or alter musical events.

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

12. **Bounded correction loop — DESIGN TARGET, NOT YET FULLY IMPLEMENTED**
    - The V2 optimizer already supports font auto-fit candidates at 100%, 95%, 90%, and 85%, and plans per-system vertical distance using lyric rows and chord-lane demand.
    - PDF Visual QA measures actual rendered word/staff/chord bounding boxes and blocks release on detected collisions, insufficient 3 mm word gaps, or lyric/staff/chord clearance failures.
    - A fully automatic render → inspect → adjust only the failing system → re-render loop (maximum two attempts) is not yet wired end-to-end. Until it is, geometry failures produce REVIEW/block release rather than claiming that the PDF was automatically repaired.
    - No layout correction may alter pitches, durations, rests, ties, lyric text, chord identity, or repeat semantics.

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
- MusicXML QA / theory QA / engraving QA / repeat QA: validation and semantic interpretation only.
- Typography: font choice and text metrics only.
- Layout optimizer: the sole authority for system/page breaks.
- Verovio renderer: engraving of locked MusicXML only.
- PDF Visual QA: measure output geometry and return diagnostics; it does not mutate MusicXML.
- Orchestrator: stage order, canonical artifact promotion, invariant checks, bounded retry, and final release decision.

## Implementation status and remaining validation

Implemented on main:
- scoreflow_layout_controller.py selects one layout authority: validated source system starts, or V1-style global phrase-aware DP.
- scoreflow_spacing_optimizer.py supplies V2 font-measured width/vertical geometry and MusicXML event-signature invariants (including beam and stem markup) to both layout choices.
- musicxml_theory_qa.py now audits explicit beam-level structure and staff-number assignments; it reports missing beams on isolated short notes as advisory and does not auto-rebeam.
- scoreflow_ui.py routes output through the unified controller; the previous separate source/optimized UI branches are no longer competing authorities.
- streamlit_app.py bundles and cache-evicts the unified controller.
- pdf_visual_qa.py reconstructs word boxes from PDF character boxes and has a spatial fallback for legacy font text layers whose ToUnicode mapping is unusable.

Still requiring validation:
- The Streamlit stage orchestrator remains a monolithic function; layout authority is unified, but the entire OMR/OCR/QA pipeline has not yet been extracted into a general stage-controller class.
- The bounded post-render automatic correction loop is a design target; current behavior is to block release and report coordinates when PDF geometry QA fails.
- Current CI run 51815577463 is the latest full package test for this work and has not yet been confirmed green. Check its conclusion before treating the code as release-ready.
- The representative ChoTinhToiNguyenVen_nd(1).pdf still needs an end-to-end V2 run with the final PDF inspected visually. Unit tests and an independent OMR preview do not prove that this project's own rendered output is correct.


## Encore Vocal · Automatic engraving profile (2026-12-26)

The production Streamlit path now selects the explicit `encore_vocal` engraving profile with `automatic` automation through the existing unified layout controller. This is a profile/policy layer, not a second layout engine.

- Vocal presentation: one melody staff with numbered lyric verses attached to notes; chord symbols occupy their own lane above the staff. Multiple lyric rows are not converted into separate musical voices.
- Horizontal spacing: the existing V2 optimizer measures lyric/chord text, rhythmic attacks and accidental demand; it preserves the minimum lyric word gap and can choose a smaller safe lyric size.
- Automatic typography: the profile enables the existing auto-fit search and does not shrink below 85% of the configured baseline. The UI's 2027 landscape preset remains the default page geometry and presentation size policy.
- System flow: the existing controller keeps a validated source break map or chooses one phrase-aware DP plan. There is still exactly one layout authority.
- Safety: source note/rest/pitch/duration/beam/tie/lyric/chord/repeat semantics remain protected by the optimizer's event signature. Ambiguous content stays REVIEW.
- Explicit limitation: the post-render bounded correction loop is not implemented yet. PDF Visual QA continues to block release and report geometry defects; the profile does not claim to auto-repair rendered collisions.

This profile does not infer missing notes, pad incomplete measures, invent chords, or automatically split/merge musical voices. Encore-inspired behavior is applied to the vocal engraving workflow while retaining ScoreFlow's source-first OMR and QA architecture.


## Encore Vocal · Content-aware measure spacing (2026-12-26)

The unified V2 spacing optimizer now exports its measured per-measure content demand into MusicXML `measure/@width` attributes through `scoreflow_engraving_geometry.py`.

- The same measure-width records used by phrase-aware system-break DP provide the target width and rhythmic baseline.
- Explicit full-measure widths are written to `measure/@width` in tenths, including system-start measures; synchronized parts receive the same width.
- The helper validates part/measure alignment, caps a single measure's additive expansion, and reports each applied distance.
- The helper does not use `print/measure-layout/measure-distance` for normal measure sizing and preserves any existing exceptional Coda spacing. It does not alter pitches, durations, rests, lyrics, harmonies, ties, beams, repeats or measure order.
- The layout report exposes `measure_content_spacing`; the unified controller records whether this stage passed.
- PDF Visual QA remains the release gate for actual rendered word gaps, collisions, staff clearance, chord clearance and page overflow. A successful layout plan is not treated as proof that the final PDF is visually correct.

This is a first implementation of renderer-facing horizontal content spacing. It must be validated against real Verovio output and representative source scores before merging; it does not claim that post-render automatic correction is complete.
