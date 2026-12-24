# ScoreFlow Community Cloud 1.6.0 · Recognition Pipeline 2.4.1

## V2.4.1 – Streamlit Runtime and MusicXML XSD Compatibility
- Fix Streamlit startup failure: `scoreflow_ui.py` imports `shutil` in its own `runpy` module instead of relying on globals from the bootstrap script.
- Keep lyric font family/size/weight in MusicXML `<defaults><lyric-font>`; remove invalid font attributes from each `<lyric>`.
- Insert composer `<creator>` entries before `<encoding>` in `<identification>`, preserving MusicXML element order.
- Generate chord `<harmony>` with schema-supported placement and without the unsupported `staff` attribute.
- Add regression tests for Streamlit module imports, metadata order, chord harmony, lyric typography and the complete metadata → harmony → layout → XSD QA pipeline.
- Unresolved Vietnamese lyric words and conflicting chord OCR candidates remain REVIEW; no guessed text or chord is inserted.

## V2.1 – MusicXML Intelligence
- lxml + Partitura + music21: XML/XSD compatibility (MusicXML 3.1 XSD bundled by Partitura), parser cross-check, note type/duration, dots, tuplets, ties, accidental, measure cursor.
- Safe note-type repair only for exact mappings; no guessed duration or pitch.
- Hidden rests preserved and reported; no rest insertion.

## V2.2 – Source Analyzer
- Add source-preserving PDF/image preprocessing.
- OpenCV detects staff systems and Tesseract locates text boxes.
- Mask only the OMR copy outside notation/signature regions; retain original source for lyric OCR.
- Record source page dimensions and system counts.

## V2.3 – Vietnamese Lyrics OCR and Alignment
- Tesseract OCR in Vietnamese + English; filter chord-symbol rows.
- Align words to OMR note events by source geometry and pitch order.
- Restore title/composer from trusted embedded PDF metadata.
- Add lyric extender start/continue/stop for tie chains and aligned melismatic note groups; never treat slur as tie.
- Unresolved words remain in report; no fabricated lyrics.

## Measure and accidental handling
- UI has explicit source meter/key selection. For Hồng Ân Chúa – Fa lê, select 2/4 and one flat.
- No automatic rest padding.
- First/last measures of lyric-defined verse/chorus sections can be incomplete and are marked implicit, not padded.
- Auto-merge only adjacent underfull fragments whose OMR source geometry proves they are in the same system and whose durations sum exactly to a bar. Section boundaries, hidden spacers, explicit barlines, multi-voice cursor operations block merge.
- Redundant accidentals against the key signature or glyph/pitch conflicts are flagged, never automatically removed.

## PDF Visual QA
- Rasterly inspect the actual PDF with OpenCV and compare staff-system count/distribution against source.
- Flag a mismatch in system count, systems per page, or an orphan last system.
- PDF can be produced as a preview, but unresolved lyric/QA/layout conditions block release-ready.

## New dependencies / OS packages
- PyMuPDF (fitz) for PDF source rendering and metadata.
- Tesseract OCR language data vie and eng.
- Existing native dependencies remain: libgl1, libcairo2, OpenJDK 21.

## Verified CI
- Python 3.11 / Java 21 / Ubuntu 22.04.
- pip check, native OpenCV/libGL import, PyMuPDF imports, Tesseract language data, Python compile and unit tests.
- Earlier full pipeline unit suite: 15/15 passed for source masking, lyric/chord classification, adjacent-source-system split merge, partial bars, accidental QA and PDF visual QA.
- New title/composer and melisma tests are added; re-run latest HEAD CI before considering this release fully verified.

## Remaining live acceptance
- Full real Score Reader OMR → Vietnamese lyric OCR/alignment → MusicXML QA → Verovio/PDF on Streamlit Cloud using the Hồng Ân Chúa source.
- Compare source's 8 systems with final PDF's raster-detected count/distribution.
- Visually review every lyric syllable, accidental, note, tie, and section boundary before release.
