# ScoreFlow repository instructions

## Product and architecture
ScoreFlow processes source scores into MusicXML/PDF. The existing production path uses Verovio; the native renderer is an incremental replacement project and is NOT yet production-ready. Do not remove, bypass, or change the default production renderer unless a separately reviewed issue explicitly authorizes it and release gates pass.

Native-renderer modules currently include:
- `scoreflow_music_model.py`: initial lossless-first MusicXML partwise parser/model; incomplete semantic coverage.
- `scoreflow_glyphs.py`: initial SMuFL name/code-point registry; not yet a font-backed metrics engine.
- `scoreflow_native_layout.py`: initial sequential vertical placement primitive; not a complete engraving/layout engine.
- Existing production layout authority and optimizer are documented in `SCOREFLOW_UNIFIED_PIPELINE.md`.

Read the relevant source files, tests, requirements, and `SCOREFLOW_UNIFIED_PIPELINE.md` before making changes. Treat repository code as source of truth; verify status rather than trusting stale comments.

## Non-negotiable musical integrity
- Never guess ambiguous notation or silently infer missing notes, rests, chords, lyrics, ties, tuplets, repeats, or navigation semantics.
- Preserve pitches, durations, rests, voices, staff assignments, measure order, ties, tuplets, lyrics, harmony, repeats/endings, articulations, and unknown MusicXML constructs unless the issue explicitly scopes a validated transformation.
- Reject unsupported or malformed input with actionable diagnostics; do not silently substitute or discard.
- Keep original source evidence immutable. Any transformation must be explainable and covered by semantic-invariant tests.
- Do not use character-count estimates where actual font/text metrics are required.

## Architecture boundaries
- Music Model owns parsing and semantic representation, not layout or rendering.
- Glyph Engine owns SMuFL lookup, font identity and glyph metrics, not musical grouping or page layout.
- SVG Renderer draws from shared model/glyph/layout contracts; it must not independently reflow systems or alter semantics.
- Layout Engine is the sole authority for geometry/system/page placement in the native path; do not create competing optimizers.
- PDF Pipeline integrates existing modules and exports vector PDF; retain Verovio production fallback until explicit release approval.
- QA independently validates semantic preservation and output geometry; ambiguous cases remain REVIEW.
- Publish and maintain shared API/schema contracts when changing interfaces. Avoid duplicate ownership.

## Development rules
- Work only within the assigned issue's scope and your designated branch. Do not commit to `main`.
- Inspect existing tests and preserve public APIs where feasible. Add focused unit, integration, and regression tests for every behavior change.
- Run the narrow relevant tests first, then the full available test suite and compile checks. Report exact commands and outcomes; never claim a test passed unless it actually ran and passed.
- Do not fabricate fixtures, source ground truth, visual comparisons, or test results.
- Do not add large font binaries or other assets without verifying source, license, attribution, and packaging impact.
- Keep dependencies compatible with `requirements.txt` and the Python version stated there; justify every new dependency.
- Do not change Streamlit production defaults or release behavior as incidental cleanup.
- If blocked by missing source evidence, unclear notation, incompatible contracts, or unavailable test assets, stop that portion and document the blocker rather than guessing.

## Required handoff
For each task, open a focused PR against `main` and include:
1. Scope completed and files changed.
2. API/schema changes and compatibility notes.
3. Tests actually run with exact results.
4. Semantic-preservation evidence and known limitations.
5. Remaining work/blockers.
6. Confirmation that production renderer/default behavior was not changed, unless explicitly authorized.

A PR is not accepted solely because it compiles. Review correctness, tests, architecture boundaries, and evidence before merge.
