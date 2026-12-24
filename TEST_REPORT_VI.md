# ScoreFlow Community Cloud 1.6.0 / Recognition Pipeline 2.4.1 – Test Report

## Môi trường CI
- Python 3.11 / Java 21 / Ubuntu 22.04.
- Dependencies: Streamlit 1.60.0, Score Reader 0.2.5, TensorFlow 2.15.1, NumPy 1.26.4, Protobuf 4.25.8, OpenCV 4.11.0.86, Verovio 6.5.0, PyMuPDF, lxml 6.2.1, Partitura 1.9.0, music21 10.5.3.
- Native packages: libcairo2, libgl1, Tesseract vie/eng.

## CI result for Recognition Pipeline 2.4.1
GitHub Actions run 51483075437, commit 66ef2fea6dd4367672603dcecb59b768bf48aed2:
- Python 3.11 / Java 21 dependency and native runtime checks: PASS.
- Python compile: PASS.
- 65/65 package tests: PASS.
- Full ScoreFlow MusicXML integration: metadata creator order, chord harmony, lyric typography, layout and MusicXML 3.1 XSD validation: PASS.
- Streamlit UI module import regression for `shutil`: PASS.
- Direct Verovio font-registration regression: no unregistered-font errors.

## Earlier CI baseline (superseded by Pipeline 2.4.1)
GitHub Actions run 51279636088, commit f1b33895da4c6b6e6d0ff513d323d957ac1b7289:
- Python dependency installation: PASS.
- pip check: PASS – no broken requirements.
- OpenCV and libGL.so.1: PASS.
- PyMuPDF import: PASS.
- Tesseract language data vie and eng: PASS.
- Python compile: PASS.
- 15/15 unit tests: PASS, including source staff detection/masking, lyric/chord filtering, exact adjacent-source-system split merge, different-system non-merge, partial bars, accidental flagging, PDF 8-system distribution and orphan system detection.

Đây là mốc CI lịch sử được giữ lại để đối chiếu; trạng thái hiện tại đã được xác minh riêng ở mục Pipeline 2.4.1 phía trên.

## Test coverage
1. Source analyzer detects staff lines/systems and masks title/chord/lyric OCR boxes only on the OMR copy; original remains unchanged.
2. Lyrics OCR separates chord-symbol rows from Vietnamese lyric candidates.
3. MusicXML QA tests exact missing note-type repair, unrepresentable duration review, hidden rest preservation, explicit partial bars, adjacent-source-system exact fragment merge, different-system non-merge, section-boundary protection, and accidental mismatch/redundancy.
4. PDF Visual QA scans actual PDF rasters, confirms 8-system 4+4 distribution and flags an orphan last system.
5. Lyrics OCR tests embedded title/composer metadata and melisma extender XML.
6. Full MusicXML XSD integration validates creator order, defaults lyric-font, schema-valid chord harmony, and Streamlit runtime import guards.

## Hồng Ân Chúa – Fa lê benchmark
- Embedded PDF metadata: title Hồng ân Chúa, composer Fa lê.
- Source image analysis found 8 staff systems on the music page; the page containing credits is not sent to OMR.
- Source notation displayed: 2/4 and one-flat key signature. Select these values in the UI; Auto retains Score Reader defaults.
- Expected PDF visual check: 8 systems, balanced as 4 + 4 for the two-page Format 2027 output.
- Lyrics OCR reads the original source, not the cleaned OMR copy; unaligned words remain flagged and are never fabricated.

## Not yet live-accepted
- Full real OMR + lyric alignment + PDF run on Streamlit Community Cloud.
- Pixel-level pitch/duration comparison against source; OCR/OMR remains probabilistic.
- Manual proofread of each lyric syllable, accidental, note, tie and section pickup.
