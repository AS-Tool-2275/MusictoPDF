# ScoreFlow — Python-native rebuild

ScoreFlow is a Python-native application for analyzing and reconstructing music
scores from PDF and raster sources. The prior implementation is retained in
the Git archive branch for reference and recovery; it is not the active runtime.

## Current implementation status

**Milestone 1 — foundation: CI PASS.**  
**Milestone 2 — Canonical Music Domain Model v2: merged to main; CI PASS (96 tests on PR head).**  
**Milestone 3 — Text Recognition Agent: merged to main; CI PASS (112 tests on PR head).**
**Milestone 4 — Music Recognition Agent: implementation on PR #37; external OMR bridge and human-review workflow.**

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
- A parallel recognition orchestrator that isolates agent failures and creates
  a RecognitionBundle only when both agents succeed against the same source hash.
- Optional OCR dependencies separated from the core Streamlit requirements.

Phase 3 — PR #36 (merged to main):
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

Phase 4 — PR #37 (feature/music-recognition-agent-v1):
- Python MusicRecognitionAgent with a strict page-bound OMR engine protocol.
- JSON Music OMR v1 bridge validates source SHA-256, page-raster SHA-256,
  normalized geometry, exact rational pitch/duration/onset and notation metadata.
- Immutable NoteCandidate and MusicMeasureCandidate artifacts; all model
  hypotheses remain REVIEW.
- Streamlit import, review, correction, reviewer provenance and JSON export.
- Human-reference event evaluator for precision/recall/F1, pitch, duration and rest accuracy.

Still not accepted:
- A bundled/selected production OMR inference engine. The JSON bridge imports
  output from an external engine; it does not itself recognize sheet music images.
- Live PaddleOCR and OMR accuracy measured on representative, human-verified
  Vietnamese choir-score corpora.
- Corpus-level acceptance of title/composer/credit and music-symbol recognition.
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

## OMR engine integration

The Phase 4 Python agent accepts the strict ScoreFlow Music OMR JSON v1
contract. This separates the agent and canonical contracts from a specific
inference engine. The Streamlit review UI can import a source-bound JSON
result, inspect pitch/duration/rest hypotheses, correct them, and export an
auditable artifact.

No production OMR inference engine is bundled or selected yet. See
docs/RECOGNITION_ENGINE_SELECTION_VI.md, docs/PHASE_4_ACCEPTANCE_VI.md and
docs/MUSIC_RECOGNITION_JSON_V1_VI.md. The upstream Audiveris handbook explains
that its recognition is imperfect and manual verification remains necessary:
https://audiveris.github.io/audiveris/_pages/handbook/.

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
