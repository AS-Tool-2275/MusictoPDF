# ScoreFlow Recognition Engine Selection — Decision Record

Updated: 2026-12-29

## 1. Text OCR backend

**Selected candidate: PaddleOCR 3.8.0, PP-OCRv6, Vietnamese language (vi).**

Reasons:
- PaddleOCR 3.8.0 was released on 2026-12-03 and its current documentation
  describes PP-OCRv6.
- The official supported-language matrix includes Vietnamese (vi) for PP-OCRv6.
- The Python integration accepts NumPy image arrays and exposes recognized text,
  confidence scores, and text polygons, which map to ScoreFlow's evidence model.
- The PaddleOCR repository is Apache-2.0 licensed.

Integration constraints:
- Keep PaddleOCR and PaddlePaddle out of the core runtime dependencies.
- Install PaddlePaddle 3.2.0 from the official CPU wheel index, then install
  requirements-recognition.txt.
- Use CPU mode by default; GPU is an explicit optional configuration.
- Do not enable document unwarping or orientation transforms by default for
  score pages because source coordinates must remain aligned with the source raster.
- Preserve every non-empty text candidate with its polygon and confidence.
- The OCR adapter does not decide whether a span is a lyric, chord, title, or
  composer. The current adapter returns UNKNOWN/REVIEW until the separate
  semantic classifier has evidence.
- Do not silently autocorrect Vietnamese spelling or punctuation.
- Before production packaging, verify the exact downloaded model-weight
  notices and record their hashes/licenses.

The text OCR adapter is implemented in scoreflow/recognition/paddle_text.py.
Core CI tests it with a deterministic fake pipeline. Actual PaddleOCR model
inference and recognition accuracy are not yet marked PASS.

## 2. OMR candidate assessment

### HOMR 1.0.0 — benchmark candidate only

HOMR is a recent Python OMR project whose PyPI 1.0.0 release is dated
2026-12-10. Its published technical description uses two stages: UNet-based
image segmentation and transformer-based semantic symbol recognition. It
accepts PDF/image inputs and exports MusicXML, and documents CPU, NVIDIA CUDA,
and AMD ROCm inference options.

However, its published license summary distinguishes:
- code in homr/: AGPL-3.0 with an additional permission for closed-source apps;
- training code and other code: AGPL-3.0 only;
- model weights: CC BY-SA 4.0.

Its documented symbol limitations also include examples such as octave lines,
octave clefs, beams, and glissandos. The precise permission, model-weight
obligations, and training-data terms need review before distribution or
production use. HOMR is therefore not added to ScoreFlow's runtime.

### Oemer — comparative baseline only

Oemer's published project targets Western music notation and can generate
MusicXML from camera images. Its public repository is MIT-licensed, but its
documented scope and model age require a representative accuracy benchmark.
It is useful as a comparison candidate, not a release dependency.

## 3. OMR backend integration decision

**Current Phase 4 decision: keep the strict external-engine JSON boundary and provide an opt-in isolated HOMR CLI adapter; do not bundle HOMR or Audiveris in the core application.**

HOMR 1.0.0 is the strongest near-term Python backend candidate found in this review:
- It provides CPU and CUDA extras and exports MusicXML from image/PDF input.
- Its README describes pitch/rhythm extraction and notes that estimated image positions are written as XML comments; those positions are approximate, not pixel-exact.
- Its current dependency set requires NumPy >=2.4.2 and Pillow >=12.1.1, while ScoreFlow core currently pins NumPy 1.26.4. Installing HOMR into the same environment would create a hard NumPy conflict.
- Its code carries AGPL-3.0 with an additional permission for the `homr/` package; model weights are CC BY-SA 4.0. Training code and other code remain AGPL-3.0. This needs legal review before redistribution or service deployment.

Therefore, if HOMR is selected after the benchmark, run it in an isolated environment/process and write ScoreFlow Music OMR JSON v1. Do not install it into the ScoreFlow core environment. Its approximate image positions must be retained as approximate evidence, not described as pixel-exact. ScoreFlow now includes `HomrMusicRecognitionEngine`, an isolated subprocess adapter that invokes an externally installed HOMR CLI, parses supported MusicXML note/rest events and maps approximate `imgpos` comments to explicitly approximate page evidence. The adapter is opt-in in Streamlit via `SCOREFLOW_HOMR_EXECUTABLE`; HOMR itself and its model weights are not installed or bundled by ScoreFlow. See `docs/HOMR_ISOLATED_BACKEND_VI.md`. The adapter is an integration candidate, not production acceptance.

Audiveris remains a second candidate: mature OMR/editor workflow, MusicXML 4.0 subset export and manual correction, but Java runtime, AGPL-3.0 and source-coordinate integration require separate assessment.

## 4. OMR selection gate

No OMR engine is selected for production yet. Candidate evaluation must use
the ScoreFlow acceptance corpus, not a generic demo image.

For every source fixture, retain a human-verified MusicXML reference and
source-region annotations. Evaluate at minimum:
- note pitch exact match;
- note/rest event precision and recall;
- exact rational duration accuracy;
- voice and staff assignment;
- key signatures and local accidentals;
- ties, slurs, beams, tuplets, pickup measures, and repeats;
- measure boundaries and source order;
- multi-staff/multi-voice scores and page/system breaks;
- Vietnamese lyric underlay and chord-region interference.

A candidate may provide proposed symbols, but it cannot override the
independent validator or repair uncertain symbols by guessing. All uncertain
events remain REVIEW.

## 5. Official references

- PaddleOCR PyPI 3.8.0 and release dates:
  https://pypi.org/project/paddleocr/
- PaddleOCR 3.x Python integration and language matrix:
  https://github.com/PaddlePaddle/PaddleOCR/blob/main/docs/version3.x/pipeline_usage/OCR.en.md
- PaddlePaddle CPU installation instructions:
  https://www.paddleocr.ai/main/en/quick_start.html
- HOMR OMR package, current dependencies and license notes:
  https://pypi.org/project/homr/
- HOMR current command usage and approximate imgpos comments:
  https://github.com/liebharc/homr/blob/main/README.md
- Audiveris handbook and known recognition limitations:
  https://audiveris.github.io/audiveris/_pages/handbook/
- Oemer repository and license:
  https://github.com/BreezeWhite/oemer
