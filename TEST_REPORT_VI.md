# ScoreFlow Python-native — Test Report

## Last completed CI run

- Commit tested: `466d232f920f85a3c53757b1b2bef05e367719af`
- GitHub Actions: https://github.com/AS-Tool-2275/MusictoPDF/actions/runs/52488648658
- Workflow result: **SUCCESS**
- Dependency installation: PASS.
- Python compile: PASS.
- Native unit tests: **28/28 PASS**.

## Expanded test suite in the current development revision

The subsequent development revision adds the following coverage. Its CI result
must be checked separately before treating these tests as PASS.

| Test group | Tests | Status |
|---|---:|---|
| Canonical musical domain model | 5 | Prior CI PASS |
| Source Analyzer + staff-system grouping | 11 | Current CI pending |
| Independent recognition contracts | 9 | Prior CI PASS |
| PaddleOCR adapter contract (fake pipeline) | 5 | Prior CI PASS |
| Text-lane candidate classifier | 6 | Current CI pending |
| Parallel recognition orchestrator | 5 | Current CI pending |
| **Expanded total** | **41** | **Current CI pending** |

## Validation boundaries

- PaddleOCR 3.8.0 is optional and is not installed by the core CI workflow.
- PaddleOCR adapter tests use a deterministic fake pipeline. They validate
  contract mapping and provenance, not live model inference accuracy.
- Vietnamese OCR accuracy on representative score pages has not yet passed
  corpus acceptance.
- No production OMR engine has been selected or integrated.
- No end-to-end pitch/duration equivalence, Text-First Engraving, or native
  vector PDF release test has been run.
- Streamlit Community Cloud deployment has not been verified.

A PASS means the tested code paths satisfy the corresponding unit-test suite.
It does not mean ScoreFlow is ready to release or that a musical score has
been recognized correctly.
