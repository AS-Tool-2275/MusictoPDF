# ScoreFlow release candidate – Phase 4

- Branch: `release/scoreflow-1.6.0-phase4-20261229`
- Base commit: `d87ca5501683683ef63ea3aaecfc26d83eaeba64` (current PR #33 head).
- Purpose: validate the repository source and pinned Python 3.11 runtime on an isolated release branch.
- This branch does not modify `main`, merge PR #33, or deploy Streamlit Cloud.

## Candidate archive kept separately

The Phase 3 package `ScoreFlow_CommunityCloud_1_6_0_Python_Vector_1_3_2_PHASE3_STREAMLIT_INTEGRATION_CANDIDATE.zip` remains a separate local candidate because it uses a different Streamlit app/bootstrap architecture from the runtime-bundle application in this repository. It is not copied over the repository root.

Candidate SHA-256:
`61935029625d5d19466b6cbeef55f7305441748adaecace7392f5e168569167b`

The downloadable ZIP is attached in the ChatGPT conversation. Local validation after clean re-packaging: 63 passed, 7 subtests passed; package smoke test and compileall passed.

## What the workflow validates

The branch workflow checks this repository's dependency pins, Python 3.11 imports, Java/native libraries, Vietnamese OCR language data, Score Reader metadata writer API, module compilation, and repository unit tests. It does **not** claim that the separate Phase 3 ZIP has been merged or that Streamlit Community Cloud is deployed.
