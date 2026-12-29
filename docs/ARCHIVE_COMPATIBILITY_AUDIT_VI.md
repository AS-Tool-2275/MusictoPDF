# ScoreFlow — Archive Compatibility Audit (2026-12-29)

## 1. Audit scope and immutable references

This audit compares the legacy Archive snapshot with the active Python-native architecture. It is a compatibility and reuse decision record, not a claim that the legacy pipeline has been migrated.

- Active `main` audit baseline: `1d9c1a9514bb56107decb23c2013bfa7fce22460`.
- Archive audit baseline: `16d0338f839abc1fa63e8f009549e2d448a8f539` (`archive/pre-python-native-reset-20261229`).
- Active-main GitHub Actions run: `52499422712`, success; job log reports 68 tests passed.
- Archive-head GitHub Actions run: `52235053681`, success; job log reports 298 tests passed.

The test counts are not directly comparable: the two runs exercise different architectures and dependency stacks. The Archive tests establish that the legacy snapshot passed its own CI, not that it satisfies the active architecture. Neither CI run proves live Streamlit deployment, real OMR recognition accuracy, or end-to-end musical fidelity on the acceptance corpus.

## 2. Active architecture is the authority

Archive reuse must preserve all of the following active-main rules:

1. The immutable source bytes and source-page rasters remain the evidence baseline. Derived OCR/OMR images must never replace or overwrite the source.
2. Text Recognition and Music Recognition are independent producers. Both read the same immutable source artifacts and write separate recognition artifacts. Neither agent may depend on or mutate the other's output.
3. Their outputs are joined only by a Semantic Reconciliation stage. Each candidate retains source hash, page, region/bounding box, confidence and status. Unknown or ambiguous meaning remains REVIEW.
4. Text-First Engraving completes the text layout for one verse across every relevant system before notes for that verse are authorized. The current core is fixed at 31 px, preserves source order and left margin, places the separator exactly 20 px below the last text extent, and fails closed on overflow rather than silently shrinking or rewriting text.
5. Note placement, verse composition and rendering may change graphical coordinates only. Confirmed pitch, exact rational duration, note/rest event identity and order, ties, slurs, accidentals, beams, tuplets, repeats, voices, staves and measure structure must be preserved. No note/rest padding is allowed.
6. The active runtime is Python-native. Verovio is not a renderer or fallback. No production OMR engine has yet been selected; OMR candidate evaluation must be evidence-based and measured against the ScoreFlow acceptance corpus.
7. A rendered PDF is not release-ready merely because it exists or is 16:9. It must pass semantic and independent visual validation.

Source-of-truth documents in active main: `docs/MULTI_AGENT_ARCHITECTURE_VI.md`, `SCOREFLOW_UNIFIED_PIPELINE.md`, `docs/RECOGNITION_ENGINE_SELECTION_VI.md`, `scoreflow/architecture.py`, `scoreflow/recognition/contracts.py`, and `scoreflow/layout/text_first.py`.

## 3. Main compatibility finding

Archive contains valuable recognition, alignment, QA, layout and packaging work, but it is a legacy MusicXML-centred production pipeline built around Tesseract, Score Reader, Verovio and shared MusicXML mutation. It is not a drop-in implementation of the active two-recognizer / canonical-Python-model architecture.

**Decision: do not merge the Archive branch wholesale and do not import its legacy UI/runtime bootstrap.** Reuse selected algorithms, invariants, tests and domain knowledge only after adapting them to the active contracts.

## 4. Module-by-module disposition

| Archive module / area | Decision | Why / required treatment |
|---|---|---|
| `SCOREFLOW_ENGRAVING_KNOWLEDGE.md` | REUSE selectively | General notation rules for beams, tuplets, ties, lyric syllabification, melisma, staff geometry and spacing are useful. Exclude renderer-specific assumptions and verify each rule against source evidence and current requirements. |
| `lyrics_ocr.py` | REFACTOR; no direct import | Useful full-page OCR grouping, source-coordinate handling, staff/voice filtering and monotonic dynamic-programming alignment. It calls Tesseract, requires OMR/OMR JSON, reads MusicXML and writes lyrics directly into that MusicXML. Port candidate extraction/alignment logic behind the new TextSpan/SourceEvidence contracts; OCR must be supplied by the selected adapter. Keep note alignment in reconciliation, not in the independent Text Agent. |
| `chord_ocr.py` | REUSE parser only; refactor the rest | `parse_chord_symbol` is a useful conservative pure parser because unsupported strings can remain unresolved. The OCR path calls Tesseract and mutates MusicXML; it currently rejects multi-part scores for chord alignment. Emit source-backed chord candidates first; map them to a staff/measure only during reconciliation. |
| `source_preprocessor.py` | REFACTOR | The principle of creating a same-size OMR-only derivative while preserving the original image is compatible. Replace Tesseract box extraction with evidence from the active recognition/preprocessing contract; reuse the active Source Analyzer's staff geometry instead of introducing a second competing staff detector. Mask only sufficiently safe lyric/chord boxes, record every mask, and retain exact coordinate correspondence. |
| `source_metadata.py` | REFACTOR | Embedded-PDF text/font handling and conservative title/composer heuristics may be useful. Tesseract fallback and direct MusicXML mutation do not fit. Return text candidates with provenance; do not apply metadata to a canonical score from this agent. |
| `scoreflow_music_model.py` | REFACTOR concepts into active domain model | The richer MusicXML parsing concepts (clef, key, time, harmony and directions) are useful references, but a second MusicXML-backed canonical model would violate the one-model rule. Extend `scoreflow/domain/models.py` instead. The active model still needs explicit representation for source-visible accidental state, slurs, beams, tuplets, repeats/endings/navigation, clef/key/time changes, directions and other semantics before full recognition/engraving can be considered safe. |
| `lyrics_ocr.py::_align_words_to_anchors` | REFACTOR as reconciliation proposal | Monotonic sequence alignment can help map ordered syllable candidates to note anchors. It must return proposed mappings and alternatives, not silently write lyric XML. A skipped word, multiple plausible anchors, source-order conflict or insufficient geometric/rhythmic evidence must result in REVIEW. |
| `lyrics_ocr.py::_resolve_lyric_verse` | REPLACE heuristic | It may assign unmarked rows by nearest row offset or line index and treats chorus state as a numbered lyric row. Active contracts require source-grounded verse identity; do not infer verse numbers from row proximity. Unclear section/verse identity stays REVIEW. |
| Spatial/tie-based extender helpers in `lyrics_ocr.py` | REFACTOR; disable automatic inference | The helpers can add MusicXML extenders based on intervening notes or tied-note chains. A tie and a lyric melisma are separate semantics. Preserve only source-confirmed or user-confirmed melisma mappings; never infer extender scope solely from a tie or from the absence of another OCR word. |
| `omr_rest_reconcile.py` | REFACTOR to diagnostic proposal first | Its boundary-rest provenance checks are worth studying. It can remove rests, so it must not mutate the canonical event stream automatically. Emit a before/after candidate plus source evidence and event-signature diff; require explicit approval for any event removal. Never pad measures. |
| `omr_layout_preserve.py` | DEFER pending OMR contract | It depends on the Archive's OMR JSON measure/system schema. The active architecture has not selected a production OMR engine or finalized its event contract. Revisit after the OMR adapter and source-to-event mapping are defined. |
| `musicxml_qa.py` | REFACTOR as read-only domain validator | Its exact-duration-derived note-type checks, safe XML parsing, event-signature protection, hidden-rest preservation and no-padding policy are valuable. Port validation rules to the active canonical model. Any repair must be an isolated candidate, narrowly scoped, fully diffed and independently revalidated; do not let QA rewrite pitch, duration, voice, tie, lyric or event structure. |
| `musicxml_theory_qa.py` | REFACTOR as read-only domain validator | Beam-level, staff and notation checks are useful. Port rule logic to active domain objects after required semantics exist in that model; missing beams are not grounds to guess or auto-rebeam. |
| `pdf_visual_qa.py` | REFACTOR after native renderer exists | Independent inspection of the actual PDF, page geometry, overflow, clipping, staff/text clearance and lyric word gaps is valuable. Keep thresholds such as 3 mm lyric word gap and the 16:9 target as candidate acceptance values, then recalibrate them against the active 16:9 native output. Do not assume legacy Verovio PDF geometry is identical. |
| `scoreflow_spacing_optimizer.py` | REPLACE as a module; port algorithm ideas only | It writes MusicXML layout directives and includes Verovio-specific lyric-size/row-pitch calibration. Its phrase-aware global DP and measured-width objective are useful ideas, but they must live inside the single active layout authority and operate on active immutable domain/layout artifacts. No second optimizer and no musical-event mutation. |
| `scoreflow_layout_controller.py` | REPLACE as implementation | It orchestrates `omr_layout_preserve` plus the legacy MusicXML optimizer. The one-layout-authority principle is reusable, but the controller must be built around Text-First Layout, note placement and verse composition in the active pipeline. |
| `scoreflow_native_layout.py` | REFACTOR selectively | The complete-block vertical packing concept may be useful. Its automatic lyric scaling down to 85% conflicts with the active fixed-31-px, fail-closed Text-First contract. Reuse only packing geometry after adapting it to immutable layout artifacts and preserving the active text-size rule. |
| `scoreflow_direct_verovio.py` | DO NOT USE | Verovio is explicitly forbidden by active main. This file and all runtime/font calibration tied to it are legacy-only. |
| `scoreflow_svg_renderer.py`, `scoreflow_glyphs.py`, `scoreflow_font_metrics.py` | REFACTOR / partial reference | The glyph registry and simple SVG emission may inform the Python-native renderer. The SVG renderer itself is only a minimal fragment emitter; it does not provide complete metric-aware engraving for all required notation. It must not be treated as a production renderer. The active bundled Bravura assets/font manager remain the current font authority. |
| `scoreflow_agents/contracts.py`, `orchestrator.py` | REFACTOR selectively | The DAG validation, explicit PASS/REVIEW/FAIL/BLOCKED states, dependency gating, checkpointing and separate task contexts are useful. Adapt to active recognition artifact contracts and immutability. Do not adopt the Archive task graph as-is. |
| `scoreflow_agents/pipeline.py`, `adapters.py` | REPLACE task graph; do not port adapters wholesale | The 18-stage graph is MusicXML/OMR-led: lyric OCR depends on OMR and then mutates score files. This conflicts with independent Text and Music Recognition followed by reconciliation. The adapters also dynamically load legacy modules and invoke Score Reader/Verovio. Build a new DAG for the active stages instead. |
| `scoreflow_manual_merge.py` | DEFER | Preserve as a reference for explicit user-authorized source-specific repair only. No automatic measure merge or split. Any future implementation needs exact source-region proof and before/after event-signature validation. |
| `scoreflow_output_package.py` | REFACTOR | Safe ZIP entry handling, hashes and manifest/release-state ideas are reusable. Its four core roles assume MusicXML, PDF and two legacy reports. Redesign roles for the active canonical semantic artifact, final PDF, layout manifest and independent validation report; REVIEW packages must never be marked release-ready. |
| `scoreflow_ui.py`, `streamlit_app.py`, `runtime_imports.py`, `.runtime_bundle/*`, Archive `requirements.txt` / workflow | DROP from active runtime | These belong to the legacy Streamlit bootstrap and dependency set. They introduce Score Reader, TensorFlow, Tesseract and Verovio. Keep only as historical reference; active `app.py`, requirements and CI remain authoritative. |
| Archive tests and fixtures | REUSE as behavioral references | The 298-test successful CI run is useful evidence that legacy behaviors were exercised. Port high-value cases to the active models/contracts, especially Vietnamese OCR edge cases, multi-verse/melisma cases, source masking, exact event invariance, notation QA, PDF geometry and output packaging. Do not copy assertions that encode legacy heuristics or Verovio behavior as active requirements. |

## 5. High-risk incompatibilities found

1. **Agent dependency inversion:** Archive `lyrics_ocr` depends on OMR and MusicXML note anchors. Active Text Recognition must first produce an independent source-linked text artifact. Note allocation belongs after both recognizers finish.
2. **Shared score mutation:** Archive lyrics/chords/metadata/layout/QA stages read and write successive MusicXML files. Active agents must write separate immutable artifacts; reconciliation/layout produce versioned outputs and never mutate an artifact owned by another agent.
3. **Automatic verse and melisma inference:** Archive row-offset/chorus heuristics and extender writers can turn a plausible guess into MusicXML. Active policy requires REVIEW for ambiguous verse identity and source-confirmed lyric extenders.
4. **Renderer conflict:** Archive's optimizer calibrates lyric geometry to Verovio and Archive's production renderer invokes Verovio. These cannot enter the active Python-native runtime.
5. **Dependency conflict:** Archive's runtime pins Score Reader/TensorFlow/NumPy/protobuf/OpenCV and requires system Tesseract language packs. Active main keeps recognition backends optional and has selected PaddleOCR as its text-OCR candidate; it has not selected an OMR production backend.
6. **Canonical-model gap:** The active Python model is intentionally small today. Before importing broad MusicXML QA or implementing the renderer, it must represent all source semantics that the project promises to preserve. A validator cannot protect semantics that the canonical model cannot express.
7. **Validation boundary:** Archive's historical CI success does not establish pitch/duration accuracy against original notation or successful live Streamlit deployment. The Archive test report itself records that live end-to-end acceptance and pixel-level musical comparison remained outstanding.

## 6. Recommended integration order

1. Extend active domain contracts to represent the complete protected notation semantics and source evidence, with round-trip/serialization tests.
2. Define the active independent Text Recognition and Music Recognition artifact interfaces and the reconciliation proposal/result contract.
3. Port the Archive's pure, useful recognition helpers (chord parser, selected OCR line grouping and monotonic alignment) behind those contracts; retain every unresolved candidate as REVIEW.
4. Port source-image masking only after PaddleOCR polygons and staff/lyric/chord lane evidence can be reconciled safely; keep the original source immutable and the OMR image coordinate-identical.
5. Implement one active layout authority around Text-First Layout, note placement and verse composition. Port measured-width and phrase-aware DP concepts only inside that authority.
6. Port read-only notation integrity/theory checks and actual-PDF visual checks. Require event-signature equivalence before and after every non-musical stage.
7. Adapt the output manifest/package to the active artifacts and release gate.
8. Run active CI after each port, then a human-verified corpus covering different page formats, staves/voices, Vietnamese text, chords, repeats, pickups, tuplets, ties/slurs and melisma. Only then consider end-to-end acceptance.

## 7. Current migration decision

- No Archive production module has been copied into active main by this audit.
- Archive is approved as a **source of algorithms, tests, notation knowledge and validation ideas**, not as a branch to merge.
- First implementation priority is the active canonical domain model and its invariants, not importing the legacy MusicXML pipeline.
- OMR engine selection, full recognition accuracy, native renderer completion and Streamlit live deployment remain separate uncompleted gates.
