# ScoreFlow Python-native — Test Report

## Latest verified run

- Commit: `6073183b9e9b84c1dc1d1f0d115573d6e23ca7fe`
- GitHub Actions: https://github.com/AS-Tool-2275/MusictoPDF/actions/runs/52489892057
- Workflow result: **SUCCESS**
- Dependency installation: PASS.
- Python compile: PASS.
- Native unit tests: **43/43 PASS**.

## Test breakdown

| Test group | Tests | Result |
|---|---:|---|
| Canonical musical domain model | 5 | PASS |
| Source Analyzer | 9 | PASS |
| Independent recognition contracts | 9 | PASS |
| PaddleOCR adapter contract (fake pipeline) | 5 | PASS |
| Text-first layout and Vietnamese tokenization | 10 | PASS |
| Staff-relative text semantic classification | 5 | PASS |
| **Total** | **43** | **PASS** |

The suite validates exact rational durations, source/evidence SHA-256 agreement,
normalized bounding boxes, file signature/size/page/pixel limits, PDF
rasterization, TIFF frame inventory, conservative five-line staff detection,
review-state preservation, OCR result polygon handling, reading-order
normalization, 31 px font metrics, text overflow rejection, non-overlapping
token positions, stanza-by-stanza note gating, Vietnamese whitespace syllable
tokenization, and conservative staff-relative lyric/chord suggestions.

## Important validation boundaries

- PaddleOCR 3.8.0 is an optional dependency and was **not installed** in the
  core CI job.
- PaddleOCR adapter tests use a deterministic fake pipeline. They validate
  contract mapping and provenance, not live model inference accuracy.
- The text semantic classifier uses staff-relative geometry and leaves all
  inferred lyric/chord roles in REVIEW. It does not classify title, composer,
  verse labels, or credits yet.
- Vietnamese OCR accuracy on representative score pages has not yet passed
  corpus acceptance.
- No production OMR engine has been selected or integrated.
- The Text-First module is a tested layout core, not yet an end-to-end
  OCR-to-layout-to-note-placement workflow.
- No end-to-end pitch/duration equivalence or native vector PDF release test
  has been run.
- Streamlit Community Cloud deployment has not been verified.

A PASS here means the tested code paths satisfy the current unit-test suite.
It does not mean ScoreFlow is ready to release or that a musical score has
been recognized correctly.
