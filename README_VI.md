# ScoreFlow — Python-native rebuild

ScoreFlow is being rebuilt as a new Python-native application. The previous
implementation is retained in the archive branch for reference and recovery;
it is not the active runtime architecture.

## Current status

**Foundation milestone — implemented; GitHub Actions validation pending.**

Implemented on `main`:
- A direct Streamlit entry point in `app.py`.
- A new `scoreflow` Python package.
- An immutable-first domain model for pitch, exact rational duration, note/rest
  events, lyric syllables, measures, staff systems, and score documents.
- A new CI workflow that compiles the new package and runs only the new
  Python-native foundation tests.
- Runtime requirements currently contain Streamlit only. Recognition and
  rendering dependencies will be introduced with their corresponding tested
  modules.

Not yet implemented:
- Text/lyrics recognition engine.
- Music-note recognition engine.
- Semantic reconciliation and confidence/review workflow.
- Universal Text-First Engraving Algorithm.
- Note placement and verse composition.
- Native SVG/PDF renderer.
- End-to-end score validation and production deployment.

## Architecture direction

The planned pipeline is:

1. Source analysis and preservation.
2. Text/lyrics recognition.
3. Music notation recognition.
4. Semantic validation and reconciliation.
5. Text-first layout across all systems of a verse.
6. Note placement without changing musical meaning.
7. Verse composition and separators.
8. Python-native vector rendering to SVG/PDF.
9. Independent output validation.

Text recognition and music recognition are independent producers. Both must
emit traceable results into the canonical domain model. Uncertain symbols must
remain flagged for review rather than silently guessed.

## Non-negotiable invariants

- Preserve confirmed pitch, duration, rests, ties, accidentals, repeats, and
  measure structure.
- Never add notes or rests to complete a measure.
- Layout may reposition notation but must not change musical semantics.
- Lyrics may span multiple notes; melismas and extenders must be represented.
- Complete the text for all systems of one verse before placing that verse's
  notes.
- Draw the verse separator approximately 20 px below the final text line,
  subject to calibrated renderer coordinates.
- Keep source files unchanged and retain provenance for recognized content.
- Do not use Verovio as a renderer, fallback, dependency, or runtime component.

## Streamlit

Run locally with:

```bash
python -m pip install -r requirements.txt
streamlit run app.py
```

The current interface is a foundation shell. Upload acceptance is implemented;
recognition and PDF generation are not yet available and are not represented as
completed functionality.
