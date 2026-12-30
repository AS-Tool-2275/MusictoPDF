# Vector-preserving PDF export — ScoreFlow 2027

## Purpose

A vector PDF is a different input class from a scan. When recognizable notation fonts and vector objects are present, ScoreFlow should offer a preservation route that does not rasterize or ask OMR to reinterpret already encoded notation.

## Export contract

- One output slide per source PDF page.
- Output canvas is 16:9 (1152 × 648 pt by default).
- The complete source page is uniformly fitted and centered inside the slide.
- Source page content is embedded as a PDF Form XObject; it is not converted to a page-sized bitmap.
- The route does not crop staff systems, infer measures, move lyrics, or claim to produce an editable MusicXML score.
- Pages containing annotations, widgets, or interactive links are blocked rather than silently losing those elements.

## Vector preservation gate

The gate compares source and output page-by-page:

1. Exact ordered glyph sequence for recognized notation fonts (default families include Anastasia, Bravura, Maestro, Petrucci, Opus, Leland and related fonts).
2. Exact ordered text glyph sequence for all extractable text.
3. Ordered vector drawing inventory (drawing type and path-operation sequence).
4. Image XObject count.
5. 16:9 output page geometry.

**PASS** requires all structural checks to match and at least one recognizable notation-font glyph. If notation uses unknown fonts, vector outlines, or raster images, the result is **REVIEW**, not PASS. Any content-inventory mismatch or page-size mismatch is **FAIL**.

## Relationship to the 2027 rebuild

This is a safe preservation mode and visual fallback, not a replacement for the independent OMR/OCR → reconciliation → canonical MusicXML → semantic QA → unified layout pipeline. The latter is still required when the goal is a newly engraved score with reflowed lyrics and chords.

## Runtime dependencies

No additional library is required. The implementation uses the repository's existing PyMuPDF dependency. This avoids adding a second PDF object model solely for this feature.

## Validation

The dedicated unit tests cover successful vector preservation, changed glyph detection, page-count mismatch, unknown-font REVIEW behavior, invalid input and non-16:9 canvas rejection. CI remains the authoritative repository-wide test result.
