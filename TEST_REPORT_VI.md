# ScoreFlow Python-native — Test Report

## Latest verified run

- Commit: `466d232f920f85a3c53757b1b2bef05e367719af`
- GitHub Actions: https://github.com/AS-Tool-2275/MusictoPDF/actions/runs/52488648658
- Workflow result: **SUCCESS**
- Dependency installation: PASS.
- Python compile: PASS.
- Native unit tests: **28/28 PASS**.

## Test breakdown

| Test group | Tests | Result |
|---|---:|---|
| Canonical musical domain model | 5 | PASS |
| Source Analyzer | 9 | PASS |
| Independent recognition contracts | 9 | PASS |
| PaddleOCR adapter contract (fake pipeline) | 5 | PASS |
| **Total** | **28** | **PASS** |

The suite validates exact rational durations, source/evidence SHA-256 agreement,
normalized bounding boxes, file signature/size/page/pixel limits, PDF
rasterization, TIFF frame inventory, conservative five-line staff detection,
review-state preservation, OCR result polygon handling, and reading-order
normalization.

## Important validation boundaries

- PaddleOCR 3.8.0 is an optional dependency and was **not installed** in the
  core CI job.
- PaddleOCR adapter tests use a deterministic fake pipeline. They validate
  contract mapping and provenance, not live model inference accuracy.
- Vietnamese OCR accuracy on representative score pages has not yet passed
  corpus acceptance.
- No production OMR engine has been selected or integrated.
- No end-to-end pitch/duration equivalence, Text-First Engraving, or native
  vector PDF release test has been run.
- Streamlit Community Cloud deployment has not been verified.

A PASS here means the tested code paths satisfy the current unit-test suite.
It does not mean ScoreFlow is ready to release or that a musical score has
been recognized correctly.
