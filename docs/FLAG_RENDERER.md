# ScoreFlow Flag Renderer

Flag Lab uses the bundled Bravura 1.482 OpenType font and its matching SMuFL
metadata. Users do not need to upload or install a font.

## Run

1. Install dependencies: `pip install -r requirements.txt`.
2. Start the app: `streamlit run app.py`.
3. Open **Flag Lab**. Bravura is loaded automatically and the panel reports
   the font version and metadata readiness.

## Bundled assets and license

- `assets/fonts/Bravura.otf.base64` stores the upstream OTF bytes in a
  text-safe base64 resource; `font_manager.py` decodes and validates it.
- `assets/fonts/Bravura.json` contains the matching font version,
  engraving defaults, and font-specific glyph anchors.
- `assets/fonts/OFL-1.1.txt` retains the upstream SIL Open Font License 1.1.
- Upstream: https://github.com/steinbergmedia/bravura
- Version: Bravura 1.482.

The font and metadata are bundled resources; no runtime network access is
required. Preserve the license when redistributing the application.

## Engineering boundary

This milestone loads Bravura and uses font-specific stem anchors for isolated
flag placement. It is not yet a complete engraving engine: beam grouping,
collision avoidance, full notehead/stem anchor placement, and score-wide
layout remain separate production tasks. The preview's notehead is still a
geometric placeholder, not the final Bravura notehead glyph.
