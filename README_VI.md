# ScoreFlow — Python-native rebuild

ScoreFlow is a Python-native application for analyzing and reconstructing music
scores from PDF and raster sources. The prior implementation is retained in
the Git archive branch for reference and recovery; it is not the active runtime.

## Current implementation status

**Milestone 1 — foundation: CI PASS.**  
**Milestone 2 — Canonical Music Domain Model v2: merged to main; CI PASS (96 tests on PR head).**  
**Milestone 3 — Text Recognition Agent: implemented on feature branch; CI validation pending.**

Implemented on main:
- A direct Streamlit entry point in app.py.
- A canonical music domain model using exact rational note durations.
- Source ingestion for PDF, PNG, JPEG, and multi-frame TIFF.
- File signature validation, upload/page/pixel limits, and password-protected PDF rejection.
- PDF rasterization at configurable DPI; raster image inputs are not resized.
- Source and derived-page SHA-256 hashes for traceability.
- Conservative five-line staff-group detection and geometric staff-system grouping
  based on horizontal overlap, staff spacing, and inter-staff distance.
- Independent Text Recognition and Music Recognition artifact contracts.
- Independent Text Recognition and Music Recognition artifact contracts.
- A parallel recognition orchestrator that isolates agent failures and creates
  a RecognitionBundle only when both agents succeed against the same source hash.
- Optional OCR dependencies separated from the core Streamlit requirements.

Phase 3 — PR #36 (feature/text-recognition-agent-v1):
- PaddleOCR 3.8.0 / PP-OCRv6 Vietnamese adapter retaining normalized polygon,
  bounding box, OCR confidence and source/page hashes.
- One semantic classifier for TITLE, COMPOSER, LYRIC, VERSE_MARKER, CHORD,
  CREDIT and UNKNOWN. OCR confidence and role confidence remain separate;
  all suggestions stay REVIEW.
- End-to-end PaddleTextRecognitionAgent, source-aligned polygon preview,
  Streamlit review table and JSON evidence export.
- Human-reference evaluator for region detection, exact text and semantic-role
  accuracy.
- Explicit human confirm/reject/reopen-review workflow with reviewer ID and
  review note preserved in the immutable text artifact.

Still not accepted:
- Live PaddleOCR inference and measured performance on a representative,
  human-verified Vietnamese choir-score corpus.
- Corpus-level acceptance of title/composer/credit heuristics.
- The production OMR engine for note/rest/pitch/duration recovery.
- Cross-agent semantic reconciliation and conflict resolution.
- Universal Text-First Engraving Algorithm.
- Note placement, verse composition, and separators.
- Native SVG/PDF renderer.
- End-to-end musical equivalence and production deployment.

## Source Analyzer

Use the API directly:

~~~python
from scoreflow.source import analyze_source

with open("score.pdf", "rb") as source_file:
    result = analyze_source(source_file.read(), "score.pdf")

print(result.to_dict())
for page in result.pages:
    print(page.source_page_number, len(page.staff_groups),
          len(page.staff_system_candidates))
~~~

Default guardrails: 50 MB per upload, 20 pages/frames, 40 million pixels
per page, and 200 DPI for PDF rasterization. The original input bytes are
never rewritten. PDF pages are rasterized into derived PNG data; raster-image
inputs are decoded and normalized to RGB without resizing. EXIF orientation is
applied to the derived raster page. A blank page is valid but receives a
staff-detection REVIEW.

A staff-system candidate is only a geometric grouping of detected staves based
on alignment and vertical distance. It does not prove the musical brace,
instrument relationship, voice assignment, or measure grouping.

## Text OCR and lane classification

The optional PaddleOCR adapter runs PP-OCRv6 with Vietnamese language support.
Install PaddlePaddle 3.2.0 from the official CPU wheel index first, then install
requirements-recognition.txt. The base Streamlit app does not install this
large inference runtime automatically.

The Phase 3 branch adds the complete PaddleTextRecognitionAgent flow: it emits
the recognized text, original normalized polygon and enclosing bbox, OCR
confidence, source SHA-256 and page-raster SHA-256. The unified classifier then
suggests TITLE, COMPOSER, LYRIC, VERSE_MARKER, CHORD or CREDIT from explicit
labels and conservative page/staff geometry. OCR confidence and role
confidence are separate. Every suggestion remains REVIEW; the agent never
autocorrects Vietnamese spelling or confirms a role. A separate human review
step records CONFIRMED, REJECTED or reopened REVIEW decisions together with
reviewer ID and optional note. Install the optional CPU runtime with `python -m pip install -r requirements-recognition.txt`.
Actual model inference and accuracy on a human-labelled choir-score corpus
must still be measured; CI uses injected OCR results and does not claim a
98–100% recognition score.

## Parallel recognition orchestration

Text and music agents are independent producers and can run concurrently.
Each agent returns its own typed artifact. If one agent fails, the other
agent's successful result is preserved. The orchestrator creates a bundle
only if both agents succeed and both artifacts use the exact same source
SHA-256. A partial run is not passed to semantic reconciliation as complete.

## OMR engine decision

No production OMR engine is selected yet. Candidate and licensing notes are
recorded in docs/RECOGNITION_ENGINE_SELECTION_VI.md. A generic MusicXML output
is not sufficient for acceptance: pitch, exact duration, rests, voice/staff,
accidentals, ties, slurs, tuplets, pickup measures, repeats and source order
must be checked against a human-verified reference.

## Non-negotiable invariants

- Preserve confirmed pitch, duration, rests, ties, accidentals, repeats, and measure structure.
- Never add notes or rests to complete a measure.
- Layout may reposition notation but must not change musical semantics.
- Lyrics may span multiple notes; melismas and extenders must be represented.
- Complete the text for all systems of one verse before placing that verse's notes.
- Keep source files immutable and retain provenance for recognized content.
- Do not use Verovio as a renderer, fallback, dependency, or runtime component.
- Target a 16:9 projection layout with readable lyric text and independently
  validated page/system geometry.

## Run locally

~~~bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p "test_native_*.py" -v
streamlit run app.py
~~~

The Streamlit app currently exposes source analysis only. OCR inference, music
recognition, and PDF generation are not yet accepted production functions.
