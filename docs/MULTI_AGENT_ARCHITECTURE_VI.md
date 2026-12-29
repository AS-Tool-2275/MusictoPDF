# ScoreFlow Python-native Multi-Agent Architecture

This document describes the active target architecture. The previous
Score Reader / Verovio workflow is retained only on the archive Git branch.

## 1. Coordination rules

ScoreFlow uses a DAG orchestrator. Agents exchange immutable, versioned
artifacts through explicit contracts rather than editing shared files.

- Parallel execution is allowed only when agents consume immutable common
  source artifacts and write separate outputs.
- Sequential stages wait for their dependencies.
- REVIEW may continue to diagnostic preview but cannot become release-ready.
- FAIL/BLOCKED prevents dependent stages from running.
- No two agents may write concurrently to the same score or layout artifact.
- Every recognized result records source page, region, confidence, and
  provenance.

## 2. Target task graph

```text
                    Immutable Source Asset
                              |
                       Source Analyzer
                              |
                Page / Staff / Region Inventory
                         /         \
                        /           \
          Text Recognition       Music Recognition
          (lyrics, verses,       (notes, rests,
           chords, metadata)      clefs, rhythm)
                        \           /
                         \         /
                     Semantic Reconciliation
                              |
                    Canonical Music Model
                              |
                  Text-First Engraving Layout
                              |
                    Note / Rest Placement
                              |
                     Verse Composition
                              |
                   Python-native Renderer
                              |
                  Independent Output Validator
                              |
                     Release Gate / Preview
```

## 3. Agent responsibilities

| Agent | Responsibility |
|---|---|
| Source Analyzer | Validate files, rasterize pages, retain source hashes, detect page/staff geometry |
| Text Recognition | Recover lyrics, verse labels, chords, title, composer, credits and text regions |
| Music Recognition | Recover pitch, duration, rests, clefs, meter, accidentals, ties, slurs and voices |
| Semantic Reconciler | Join independent outputs using source coordinates and confidence; preserve ambiguity |
| Text-First Layout | Compose all text for a verse across every system before note placement |
| Note Placement | Place confirmed musical events without changing their semantics |
| Verse Composer | Add verse ordering, separators and page/system continuity |
| Native Renderer | Produce vector output from the canonical model |
| Independent Validator | Compare musical signatures and inspect actual rendered geometry |

## 4. Artifact contracts

- Source artifact: immutable original bytes, source SHA-256, detected format.
- Page artifact: page index, geometry, raster SHA-256, source references.
- Text artifact: text spans, verse/staff scope, source bounding boxes, confidence.
- Music artifact: typed events, exact rational durations, staff/voice, source boxes.
- Reconciliation artifact: explicit mappings, confidence, unresolved conflicts.
- Layout artifact: positions and extents only; no musical event mutations.
- Render artifact: PDF/SVG, engine provenance, page geometry and diagnostics.
- Validation artifact: PASS/REVIEW/FAIL with evidence and blockers.

## 5. Non-negotiable musical invariants

- Preserve confirmed pitch, duration, rests, ties, accidentals, repeats and measure structure.
- Never add notes or rests to complete a measure.
- Never infer a pitch or duration solely to improve layout.
- Preserve separate semantics for ties, slurs and lyric extenders.
- Keep each verse independently traceable; melisma may span multiple notes.
- If evidence is ambiguous, report REVIEW rather than guessing.

## 6. Current implementation boundary

Implemented: Streamlit shell, canonical domain model, source ingestion,
PDF/image rasterization, source/page hashes, and conservative staff-group
candidate detection.

Not implemented: recognition agents, semantic reconciliation, Text-First
Engraving, note placement, verse composition, native vector rendering, and
production release validation.
