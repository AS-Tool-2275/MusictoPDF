# ScoreFlow architecture consolidation status

Updated: 2026-12-30

This document describes the active ScoreFlow code at this branch's HEAD. It deliberately distinguishes
implemented modules, wired application paths, validation evidence, and remaining
work. A stage marked NOT_CONNECTED is not a successful stage.

## Canonical execution flow

1. **Source ingestion** — scoreflow.source.analyze_source validates and rasterizes
   the uploaded source. The original upload hash and page-image hashes are retained.
   Staff detection is geometric evidence only; it is not OMR.
2. **Text recognition** — the native Paddle OCR path and optional
   scoreflow.recognition.legacy_adapters produce typed text spans. Tesseract spans
   are always REVIEW; lyric/chord role assignment is only a candidate.
3. **Music recognition** — compatible OMR JSON or the isolated HOMR CLI produces
   note/rest candidates. They remain REVIEW until a human confirms/rejects them.
4. **Canonical MusicXML** — build_score_from_reviewed_music converts confirmed
   events and explicitly reviewed lyric/chord anchors. Unsupported MusicXML
   semantics fail closed.
5. **Source layout mapping** — scoreflow.source_layout_map maps confirmed event
   evidence to source page/system regions. It attaches source system breaks only
   when every canonical measure and every detected source system map uniquely,
   contiguously, in source order, with matching hashes and adequate confidence.
6. **MusicXML layout round-trip** — scoreflow.domain.musicxml preserves explicitly
   modeled print new-system/new-page breaks on import/export. It does not invent
   layout where no encoded evidence exists.
7. **Layout and engraving** — scoreflow.layout.controller is the single layout
   entry point. It prefers verified source/canonical systems; fallback layout is
   marked REVIEW. The current implementation wraps the Python-native layout
   engine; it is not yet the archive's full V1/V2 content-aware spacing optimizer.
8. **PDF QA** — scoreflow.engraving.pdf_visual_qa checks the actual PDF bytes and
   invokes the advanced raster/text-geometry QA. A missing/erroring advanced checker
   leaves the result REVIEW. QA does not prove pitches, durations or notation
   semantics; human review is still required.
9. **Renderer benchmark** — scoreflow.engraving.benchmark renders the same
   canonical score/MusicXML with Python-native and Verovio, reports timing/QA/
   semantic integrity, and does not select a winner automatically.
10. **Unsupported MusicXML preview** — when canonical import explicitly rejects a
    source construct, app.py can offer a direct Verovio preview with a REVIEW watermark.
    It is not loaded as a canonical score, does not pass semantic QA, and cannot be
    promoted to release-ready. Invalid XML still fails.
11. **Output package** — scoreflow.output_package builds a traceable ZIP containing
    available deliverables, recognition evidence, Process Log, layout map,
    benchmark and reports. A ZIP may be partial; the manifest lists hashes and
    blockers. Session artifacts remain available for sequential downloads.
12. **Process Log / DAG** — scoreflow.pipeline.dag defines and validates the
    19-stage dependency graph. Text/lyric OCR, chord OCR and OMR are independent siblings;
    a dedicated reconciliation stage joins their evidence before canonical MusicXML QA.
    app.py derives statuses from observed artifacts.
    Missing workers are not marked PASS. Text/lyric and chord recognition now depend only on immutable source preprocessing; they do not wait for OMR. An explicit reconciliation stage joins the independent artifacts after their own normalization/review.

## Release gate

A vector PDF is release-ready only when all of the following are true:

- Canonical semantic validation is PASS.
- A named human review attestation is present.
- Actual PDF baseline checks and advanced visual QA both PASS.
- The layout authority is PASS.
- For an OMR-bridge MusicXML, the source layout map is PASS.
- Semantic hash remains unchanged during rendering.

A preview may still be downloaded when the gate is REVIEW, with its REVIEW status
and watermark retained. Packaging a file does not upgrade its QA state.

## Implemented and wired on main

- ZIP output package with a per-file SHA-256 manifest and safe basenames.
- Source Layout Map, fail-closed mapping, and explicit MusicXML print-break
  round-tripping.
- Single layout-controller entry point and explicit fallback REVIEW status.
- Actual-PDF checks plus migrated advanced raster/text-geometry QA.
- Same-input Python-native / Verovio benchmark and watermarked raw-source preview fallback.
- Review-first Tesseract text adapter and preview-only OMR mask proposal.
- 19-stage DAG validation and an evidence-backed Process Log.
- Requirements for Verovio and advanced visual QA.

## Deliberately incomplete / not yet connected as specialist workers

- The 19-stage DAG is a dependency framework and Process Log, not 18 fully
  implemented agents. Knowledge research/curation, rest reconciliation, section
  lyric normalization, typography resolution, theory QA and the independent
  cross-representation validator remain NOT_CONNECTED in the UI.
- The legacy Tesseract adapter does not yet port the full archive lyric/chord
  alignment and semantic parser. It emits candidates and does not auto-anchor
  syllables or harmonies.
- The archive's full V1/V2 lyric/chord-aware measure-width optimizer and
  phrase/tie-aware DP are not yet ported. The current controller routes through
  the Python-native layout plan and preserves verified system groups.
- The independent visual QA is geometric. It does not replace notation-aware
  semantic validation or human inspection of the actual score.
- No claim of universal OMR accuracy is made. Ground-truth score corpus evaluation
  remains required.
- Streamlit Cloud deployment and user acceptance on the real source PDF have not
  been verified by CI.

## Validation evidence

- GitHub Actions workflow ScoreFlow Python-native foundation, run #1102,
  commit 3de593017c568a4bcd299db9783f3dac7e548189: dependency installation,
  Python compilation and all 202 tests PASS.
- The renderer benchmark unit fixture exercises both Python-native and Verovio.
- HAC_Final.musicxml was located in the Library (71,547 bytes; SHA-256
  22da91b23dbc702e1b5637f1f5c61cc94f0698ce529605f44a2b08cd68c23802). Static
  structural inspection confirms that the current canonical importer still rejects
  some source presentation/playback constructs in this file (lyric placement/font
  attributes, system-layout details, direction/dynamics, measure tempo, and a hidden
  offset harmony). The Verovio raw-source preview fallback is intended to provide a
  watermarked REVIEW output for this gap; the actual HAC file has not yet been run
  through that new fallback in CI or Streamlit Cloud.
- A prior real-score artifact set for HAC_Final exists in the Library. Its
  previous PDF Visual QA status was REVIEW, with text collisions, tight word
  gaps, page overflow and staff/lyric and lyric/chord clearance findings. That
  artifact is useful as a regression target, but the newly integrated main-branch
  path has not yet been rerun against the original private MusicXML/PDF bytes.
- CI success does not imply Streamlit Cloud deployment or real-score acceptance.

## Branch and PR hygiene

- PR #47 (per-download session cleanup) was closed as superseded, not merged.
  Its branch is retained for reference.
- Other historical divergent branches/PRs were not deleted or bulk-merged. Any
  further code should be audited and ported selectively against this main.
