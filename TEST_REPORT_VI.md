# ScoreFlow Python-native — Test Report

## Latest completed CI run

- Commit tested: `15227fb382b5b26ef5b3482baf7690136acf7a29`
- GitHub Actions: https://github.com/AS-Tool-2275/MusictoPDF/actions/runs/52651662099
- Workflow result: **SUCCESS**
- Dependency installation: PASS.
- Python compile: PASS.
- Unit tests + Streamlit AppTests: **179/179 PASS**.

## Coverage included in this run

- Source Analyzer, source/page hash provenance and image preview.
- Source-preserving 16:9 PDF export, multiple-page handling and staff-system slide export/fallback.
- Review-first OCR/OMR artifacts, source-bound JSON OMR import and human correction of music notation.
- HOMR MusicXML adapter, direct CLI and isolated uv/uvx command construction.
- Fail-closed detection for OMR events omitted due to missing imgpos, incomplete beams, and unsupported MusicXML semantics.
- Reviewed OMR-to-canonical MusicXML conversion, exact rational pitch/duration/onset round-trip, measure assignment, chord/beam/lyric anchors and rejection of unresolved candidates.
- Streamlit AppTests for missing-HOMR disabled state, isolated-uv HOMR readiness, source preview/PDF download, OMR JSON upload/review overlay/MusicXML bridge controls, MusicXML review gate and vector PDF/report download.

## Validation boundaries

- The uv/HOMR tests validate command construction and mocked process behavior. They do **not** download HOMR/model weights or run real CPU inference.
- The optional HOMR CPU runtime downloads its pinned package/model on first use. Streamlit Community Cloud resource, network, cache and timeout acceptance remains open.
- PaddleOCR adapter tests use deterministic fake pipelines. They validate contract mapping and provenance, not live OCR accuracy.
- No human-labelled Vietnamese choir-score corpus has been used to claim corpus-level OMR/OCR accuracy.
- A CI PASS validates tested code paths. It does not prove a recognized score is musically correct, nor replace human comparison of pitch, rhythm, lyrics, chord symbols and notation against the source.
- Streamlit Community Cloud live smoke test on the current deployment remains outstanding.

A PASS means the tested code paths satisfy the corresponding unit-test suite. It does not mean a score can be automatically converted from arbitrary PDF to release-ready MusicXML without an OMR engine and human review.
