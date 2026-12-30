# ScoreFlow — Python-native unified pipeline

Status: source analysis, review-first text/music recognition contracts, optional OCR,
optional isolated HOMR CPU execution, source-preserving and staff-system presentation
PDFs, reviewed-OMR-to-MusicXML bridge, canonical MusicXML 4.0 codec, semantic validation,
text-first layout and Python-native vector PDF renderer are implemented. Live OCR/OMR
accuracy and Streamlit Community Cloud resource acceptance remain separate release gates.

## Governing architecture

Only Python-native components are part of the active renderer/runtime. Verovio,
MuseScore, LilyPond and Audiveris are not used by the active app.

### 1. Source Analyzer

- Accept PDF, PNG, JPEG and TIFF.
- Validate signatures and enforce upload, page/frame and pixel limits.
- Preserve original bytes and SHA-256.
- Rasterize PDF pages at controlled DPI; do not resize raster-image inputs.
- Record per-page image hashes, geometry and conservative staff candidates.
- Staff candidates are geometric evidence only, not recognized music.

### 2. Independent recognition agents

Both agents consume the same immutable source pages and produce independent,
source-linked artifacts.

**Text Recognition**
- Optional Vietnamese OCR adapter: PaddleOCR 3.8.0 / PP-OCRv6.
- Preserve recognized strings, confidence, polygons, page identity and source hashes.
- Role classification is only a suggestion. Unclassified output remains UNKNOWN/REVIEW.
- No automatic Vietnamese correction or inferred lyric/chord/title assignment is promoted
  to CONFIRMED.

**Music Recognition**
- Accept ScoreFlow Music OMR JSON v1 from a compatible external engine.
- Optionally call HOMR through an installed CLI or a pinned CPU package in an isolated
  uv tool environment. HOMR is not installed into the core ScoreFlow Python environment.
- Preserve rational pitch, duration and onset, source page evidence, voice/staff,
  accidental, tie, beam, chord-tone and measure hypotheses where available.
- HOMR imgpos is an approximate attention point, not an exact notehead bounding box.
  HOMR does not provide calibrated per-symbol confidence in the adapter; 0.0 denotes
  unknown confidence, not a measured low confidence.
- Every recognized event starts in REVIEW. No event is silently repaired or confirmed.

### 3. Human review and OMR-to-MusicXML bridge

The Streamlit OMR editor allows the reviewer to correct or confirm pitch, exact
quarter-note duration, rest/chord-tone status, measure number, notated type, dots,
printed accidental and tie state. Source evidence remains attached to every event.

The bridge creates a canonical one-part score only when:
- every candidate is CONFIRMED or REJECTED; no unresolved REVIEW candidate remains;
- each confirmed event has exact duration and, for pitched notes, exact pitch;
- each confirmed event has an explicit measure number;
- every used staff has an explicitly selected clef;
- meter and key are explicitly confirmed as score-wide defaults or explicitly absent;
- lyric syllables/melismas and chord symbols are explicitly anchored to confirmed event IDs,
  or the reviewer confirms that the source contains none;
- beam/chord/tie structure is representable and canonical Semantic QA does not FAIL.

The bridge exports MusicXML 4.0 and imports it again before storing the result in the
Streamlit session. The MusicXML is downloadable and can continue directly to vector
engraving.

Current bridge profile: one MusicXML part, with staff assignments represented inside
that part; meter and key defaults apply to the score. Mid-score meter/key changes,
multiple independent parts, duplicate measure labels across pages, incomplete beams,
unanchored lyrics/chords and unsupported notation fail closed. These cases must be
resolved or supplied as reviewed MusicXML through the import path.

### 4. Presentation PDF — Step 3

Two independent source-preserving output modes are available:
- One 16:9 slide per original source page. The page is fitted intact and proportionally.
- One 16:9 slide per conservatively detected staff system. Crops use staff geometry only;
  the source notation is neither re-recognized nor re-engraved. Pages without staff
  candidates fall back to full-page mode.

The staff-system mode may group adjacent staves into a system. Users must inspect the
preview and switch to full-page mode if grouping is unsuitable, especially for unusual
multi-staff layouts. It is not a semantic score reflow engine.

### 5. Canonical score validation and vector engraving — Step 4

The MusicXML import path and the OMR bridge both feed the same canonical score model.
The vector renderer:
- validates supported note/rest, clef, key/time, accidental, dot, beam, tuplet, tie,
  slur, chord, repeat/ending and anchored-lyric semantics;
- lays out lyric text using measured font metrics and explicit anchors;
- preserves exact event pitch, duration and onset;
- fails closed when notation is unsupported, text overflows or semantic checks fail;
- renders 16:9 vector PDF pages with selectable text.

A named human review attestation is required before the render action is enabled.
Semantic QA PASS can produce a release-ready result within the validator's implemented
rules. REVIEW produces a watermarked preview only. FAIL blocks PDF output. The user must
visually compare the result with the source before performance, printing or distribution.

### 6. Independent release gates

- Unit tests and AppTests cover the deterministic application contracts.
- Live OCR/OMR accuracy needs a representative human-labelled score corpus; CI fixtures
  do not measure recognition accuracy.
- Cloud smoke tests must verify package/model downloads, available memory/disk, execution
  timeout, mobile previews and output downloads.
- OMR candidates remain REVIEW until a human verifies source pitch, rhythm, measure,
  lyric and chord relationships.
- Deliverables from vector engraving include PDF and an engraving QA JSON report.
  MusicXML from the OMR bridge is also downloadable for independent review.

## Implementation state

| Component | State |
|---|---|
| Python-native Streamlit shell | Implemented |
| Source validation, rasterization and hashes | Implemented; CI tested |
| Staff-group geometry candidates | Implemented; geometric evidence only |
| Text OCR adapter and review workflow | Implemented; live model/corpus accuracy unverified |
| Music OMR JSON contract and review workflow | Implemented; engine-dependent |
| HOMR isolated CPU launcher | Implemented; requires uv and runtime download; Cloud resource acceptance pending |
| Reviewed OMR-to-MusicXML bridge | Implemented for the strict one-part profile; fail-closed |
| MusicXML 4.0 canonical import/export | Implemented for supported profile |
| Semantic validation | Implemented for the current validator rules |
| Source-preserving 16:9 presentation PDF | Implemented |
| Staff-system 16:9 presentation PDF | Implemented; visual review required |
| Text-first and anchored score layout | Implemented for supported profile |
| Python-native vector renderer | Implemented for supported profile; visual acceptance required |
| End-to-end automatic arbitrary-PDF OMR accuracy | Not claimed; requires live engine, human review and corpus validation |

No active renderer relies on the previous Verovio runtime.
