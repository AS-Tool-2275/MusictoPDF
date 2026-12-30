# ScoreFlow — Python-native music score pipeline

ScoreFlow is a Python-native Streamlit application for analyzing score images/PDFs, reviewing text and music recognition candidates, creating MusicXML from reviewed OMR events, and exporting widescreen presentation or vector PDFs.

The active architecture is Python-native. Verovio, MuseScore, LilyPond and Audiveris are not part of the active renderer/runtime.

## Current milestones

| Milestone | Current state |
|---|---|
| Source Analyzer | Implemented and tested |
| Phase 2 — Canonical Music Domain Model | Merged to main |
| Phase 3 — Vietnamese Text Recognition Agent | Merged; live OCR accuracy still requires corpus validation |
| Phase 4 — Music Recognition Agent | Merged; OMR JSON and optional HOMR CLI/isolated CPU runner; all output remains review-first |
| Phase 5 — Presentation and vector PDF workflows | Source-preserving/system-crop 16:9 export and reviewed-MusicXML vector engraving are implemented; Cloud visual acceptance remains open |

## Streamlit workflows

### 1. Analyze a source PDF or image

Upload PDF, PNG, JPEG or TIFF and select **Phân tích nguồn**.

ScoreFlow:
- validates file signatures and source size;
- rasterizes PDF pages without modifying the original file;
- keeps source and per-page SHA-256 hashes;
- detects candidate five-line staves conservatively;
- displays source rasters and geometric evidence.

Staff detection is geometric evidence only. It does not recognize notes, pitches or rhythms.

### 2. Recognize and review text/music

Text OCR is an optional PaddleOCR runtime (requirements-recognition.txt). Text and role predictions remain REVIEW until a person confirms them.

Music recognition accepts ScoreFlow Music OMR JSON v1 or calls HOMR:
- if a HOMR executable is configured or installed, ScoreFlow calls it directly;
- otherwise, if uv is installed, ScoreFlow can run pinned HOMR CPU (homr[cpu]==1.0.0) in an isolated tool environment;
- HOMR is not installed into the ScoreFlow core runtime. The uv launcher is pinned in requirements.txt and downloads HOMR/model dependencies only after the user starts OMR.

All model-generated music candidates remain REVIEW. The workflow retains rational pitch, duration and onset values, page/source evidence and engine hypotheses. The user can correct pitch, duration, measure number, note type, dots, accidentals, ties and chord-tone state. Unsupported or ambiguous notation is not silently repaired.

For the HOMR CPU setup, runtime requirements, benchmark command, data handling and license boundaries, see docs/HOMR_ISOLATED_BACKEND_VI.md.

### 3. Export a 16:9 presentation PDF

After source analysis, choose:
- **Keep original source page:** one widescreen slide per source page, with all source content preserved.
- **Split by detected staff system:** one slide per conservatively detected system, using geometry only. Pages without staff candidates fall back to the full-page mode.

The split mode crops source images; it does not re-engrave, detect notes or rearrange musical content. Always inspect the PDF preview. If system grouping is wrong for a multi-staff layout, use the original-page mode.

### 4. Create MusicXML and export a vector PDF

There are two supported entry paths.

**A. From reviewed OMR candidates**
- Confirm or reject each event; no event left in REVIEW can pass the bridge.
- Provide exact duration and pitch for each confirmed note, measure number, and clef for every used staff.
- Explicitly confirm score-wide meter and key signature (or confirm they are absent).
- Anchor each lyric syllable/melisma and chord symbol to confirmed event IDs. OCR suggestions are not automatically assigned to notes.
- ScoreFlow builds a canonical one-part score, exports MusicXML 4.0, and imports it again to verify that it is readable.
- The MusicXML can then be downloaded or sent directly to the vector engraver.

**B. From externally reviewed MusicXML**
- Upload a supported MusicXML 4.0 score-partwise file.
- ScoreFlow imports it into the canonical score, runs Semantic QA and displays the review report.

Both paths use the same vector workflow:
- checks the supported semantic profile;
- requires a named human review attestation;
- renders a Python-native vector PDF in 16:9;
- keeps selectable text and vector notation;
- offers the PDF and engraving QA report for download.
A QA REVIEW result produces a watermarked preview; FAIL blocks PDF output.

## Important acceptance boundaries

- OMR is probabilistic. Green CI proves code/tests, not that a model read every pitch or rhythm correctly.
- HOMR output is review-only. Its imgpos comments are approximate attention points, not pixel-exact notehead boxes; the adapter does not provide calibrated confidence.
- The repository does not include a human-labelled Vietnamese choir-score corpus that supports a corpus-level accuracy claim.
- The reviewed OMR bridge currently emits one MusicXML part. It uses explicitly confirmed score-wide meter/key defaults; mid-score changes, multiple independent parts and unsupported semantics must use the reviewed MusicXML import path or be resolved before conversion.
- Lyric syllables and chord symbols are not automatically mapped to notes. The user must explicitly anchor them to event IDs.
- Candidate output without confirmed exact pitch, duration, onset, measure assignment, staff, voice or clef is rejected. OMR_INCOMPLETE and UNSUPPORTED_SEMANTIC warnings block the MusicXML bridge; unsupported slurs, tuplets, repeat/ending and mid-score changes are not silently dropped. No notes/rests are invented to fill gaps.
- A rendered PDF must be visually checked against the source score before performance, printing or distribution.
- Streamlit Community Cloud deployment, HOMR downloads/model startup and end-user mobile previews still require live acceptance. CI does not claim Cloud runtime capacity or real-world OMR accuracy.

## Core architecture

- scoreflow/source: immutable source ingestion, rasterization and staff candidates.
- scoreflow/recognition: text/music agents, source-bound artifacts, human review, optional HOMR and reviewed-OMR MusicXML bridge.
- scoreflow/domain: canonical immutable score model, MusicXML v4 codec and semantic validator.
- scoreflow/layout: text-first and event-anchored score layout.
- scoreflow/engraving: Bravura SMuFL assets and Python-native vector renderer.
- scoreflow/presentation: source-preserving and staff-system widescreen PDF export.

### 5. Format trình chiếu 2027

- Tham chiếu nghiệm thu: [docs/FORMAT_2027_ACCEPTANCE_VI.md](docs/FORMAT_2027_ACCEPTANCE_VI.md).
- Canvas 16:9, lyric tiếng Việt Unicode lớn/rõ, chord và section label có anchor, hỗ trợ nhiều verse và nhiều staff trong một system.
- Số system mỗi trang được quyết định theo chiều cao thực và số lane lời; không khóa cứng bốn system/trang.
- Luồng Text/Lyric OCR, Chord OCR và OMR chạy độc lập; chỉ ghép tại reconciliation. Candidate chưa được xác minh vẫn ở REVIEW.

## Run locally

Python 3.11 is the tested ScoreFlow runtime.

~~~bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p "test_*.py" -v
streamlit run app.py
~~~

Optional Vietnamese OCR (CPU, Python 3.11):

PaddleOCR is optional and is not installed in the core Streamlit runtime. Install the official PaddlePaddle CPU wheel first, then install the pinned OCR requirements:

~~~bash
python -m pip install paddlepaddle==3.2.0 -i https://www.paddlepaddle.org.cn/packages/stable/cpu/
python -m pip install -r requirements-recognition.txt
python -c "import paddle; print(paddle.__version__)"
~~~

The verification command should print `3.2.0`. The optional requirements file also pins PaddlePaddle 3.2.0 and PaddleOCR 3.8.0; the first command ensures the CPU wheel is selected from Paddle's official index.

For HOMR CPU in a local environment, the default app can use uv from requirements.txt. To use an existing executable, set SCOREFLOW_HOMR_EXECUTABLE before starting Streamlit.


### Xuất PDF vector-preserving 16:9

- Với PDF có font notation được nhận diện (Anastasia, Bravura, Maestro...), ứng dụng có thêm lựa chọn giữ nguyên nội dung vector và căn toàn trang vào canvas 16:9.
- Vector Preservation Gate đối chiếu thứ tự glyph nhạc, text, vector-path inventory, image XObject và tỷ lệ trang trước khi cấp PASS.
- Chế độ này không tái dàn lại lời/hợp âm, không tạo MusicXML và không thay thế pipeline OMR/OCR + reconciliation + semantic QA. Xem [docs/VECTOR_PDF_PRESERVATION_VI.md](docs/VECTOR_PDF_PRESERVATION_VI.md).
