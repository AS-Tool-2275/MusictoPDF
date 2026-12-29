# ScoreFlow Phase 5 — Process Log

## Scope

Python-native text-first layout, event-anchored lyrics, system/page planning, vector PDF engraving, Streamlit upload/review/export and automated acceptance.

## Implemented on the Phase 5 feature branch

- Added anchored lyric tokens/placements using the selected font's actual width/height metrics and font SHA-256.
- Added score geometry planner for 1920×1080 (16:9), source measure order, event identity, exact rational onset/duration, clef-aware staff placement, inherited meter/key and per-system measure grouping.
- Reserved initial clef/key/time signature area before note anchors.
- Added text-first verse preflight: all lines for one staff/verse across the layout's systems are measured before note/event geometry is generated.
- Added verse separator positions using the exact 20 px profile.
- Added anchored lyric pass, collision/overflow rejection, no font shrinking and no syllable reassignment.
- Added Python-native vector renderer using PyMuPDF drawing primitives and embedded Bravura SMuFL.
- Added note/rest, clef, ledger, accidental, beam, flag, dot, supported articulation, tuplet, key/time, chord, barline, repeat/ending, lyric, extender, tie and slur rendering within the documented strict profile.
- Added cross-system/page tie/slur routing; fixed PyMuPDF page-handle lifecycle by creating all pages before loading any page for drawing.
- Kept explicit printed accidental separate from pitch alteration; the renderer no longer draws a sharp/flat glyph solely from pitch alter (which may come from key signature).
- Added pre/post canonical semantic hash comparison, validator gate, 16:9/PDF/page-count postflight and first-page preview.
- REVIEW produces a watermarked preview; FAIL blocks render.
- Added Streamlit MusicXML upload, canonical inspection, semantic QA, reviewer ID, explicit human review attestation, vector PDF output and JSON report download.
- Added packages.txt with fonts-dejavu-core and fontconfig.
- Updated README_VI, Streamlit deployment guide and Phase 4 acceptance documentation.
- Added Phase 5 acceptance document.

## Automated verification

The repository workflow is GitHub Actions Python 3.11:
1. install requirements.txt;
2. compile app.py and scoreflow;
3. run all test_*.py tests.

Tests added:
- tests/test_native_anchored_layout.py;
- tests/test_native_score_layout.py;
- tests/test_native_python_engraving.py;
- tests/test_streamlit_phase5.py.

The Streamlit AppTest simulates the user flow: upload MusicXML, load canonical score, enter reviewer ID and attestation, render PDF, check 16:9 report and PDF signature. If AppTest uses a Streamlit API not present in the pinned 1.60.0 runtime, fix the test/app to the pinned version; do not remove the UI acceptance test just to get a green build.

## Known acceptance boundaries

- Phase 5 vector engraving begins from reviewed MusicXML; it is not a complete live OMR-from-PDF-to-editable-score solution by itself.
- Phase 4 HOMR CLI is optional and isolated; no HOMR/model weights are bundled in Streamlit core. A real HOMR inference runtime must be separately approved and installed/configured before PDF upload can produce note candidates.
- One-part MusicXML 4.0 strict profile only. Multi-part and out-of-profile notation is rejected.
- AppTest/CI are not Streamlit Community Cloud browser/resource tests.
- Human visual/music acceptance on a real choir score remains a production gate.

No production deploy, branch merge or live Community Cloud acceptance is implied by this process log.
