# ScoreFlow Python-native — Test Report

## Last verified baseline

The Python-native foundation passed GitHub Actions on commit
`79697b48ae75e5636d7380006b63d37fc227d228`:

- Dependency installation: PASS.
- Python compile of `app.py` and `scoreflow`: PASS.
- Native domain-model tests: PASS.

Run: https://github.com/AS-Tool-2275/MusictoPDF/actions/runs/52486260406

## Source Analyzer acceptance suite

The next validation run covers:

1. PNG signature detection and source SHA-256 preservation.
2. Conservative five-line staff candidate detection.
3. No invented fifth line when the source contains only four horizontal lines.
4. PDF page rasterization at configured DPI.
5. PDF page-count and upload-size limits.
6. Rejection of unsupported/corrupt data.
7. Blank-page ingestion with staff detection marked REVIEW.
8. Multi-frame TIFF page inventory.

**Status: pending CI for the Source Analyzer implementation commit.**
No PASS claim is made until GitHub Actions reports the latest commit as successful.

## Not yet tested end-to-end

- Recognition accuracy for notes, rests, lyrics, or chords.
- Semantic equivalence against source notation.
- Text-first lyric composition and engraving.
- Native SVG/PDF generation.
- Streamlit Community Cloud deployment.
