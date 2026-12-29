# ScoreFlow Flag Renderer

The Streamlit **Flag Lab** is a visual verification tool for isolated eighth-,
sixteenth-, thirty-second- and sixty-fourth-note flags. It uses SMuFL PUA
glyphs from a font supplied by the user (Bravura is the reference font).

## Run

1. Install the project dependencies: `pip install -r requirements.txt`.
2. Start the app: `streamlit run app.py`.
3. Open **Flag Lab**, upload `Bravura.otf`, and inspect all four flag counts
   with stems up and down.

The font file is not bundled in this commit. Obtain Bravura from the official
SMuFL font resources and check its licence before redistributing it.

## Engineering boundary

This lab demonstrates glyph lookup and a staff-space-based preview. It does
not yet implement full SMuFL anchor-metadata placement, beam grouping, collision
avoidance, or score-wide engraving. Those remain separate production tasks.
