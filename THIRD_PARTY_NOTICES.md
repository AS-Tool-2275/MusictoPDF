# Third-party notices

ScoreFlow Community Cloud depends on third-party open-source projects. Review the license files and notices of the exact versions installed by `requirements.txt` before redistributing modified binaries or images.

- Score Reader: Apache-2.0. Project: https://github.com/Luckolite/Score-Reader
- Verovio: LGPL-3.0-only. Project: https://github.com/rism-digital/verovio
- Streamlit: Apache-2.0. Project: https://github.com/streamlit/streamlit
- uv: Apache-2.0 OR MIT. Optional isolated tool runner, pinned by `requirements.txt`. Project: https://github.com/astral-sh/uv
- HOMR: Optional, downloaded at runtime only when the user starts OMR. HOMR code and model weights have separate license terms; the `homr/` package has AGPL-3.0 with an additional permission, and the model weights are CC BY-SA 4.0. Project: https://github.com/liebharc/homr
- CairoSVG: LGPL-3.0-or-later. Project: https://github.com/Kozea/CairoSVG
- Pillow: HPND. Project: https://github.com/python-pillow/Pillow
- pypdf: BSD-3-Clause. Project: https://github.com/py-pdf/pypdf
- ReportLab: BSD-style license. Project: https://www.reportlab.com/opensource/

The core dependencies are installed by pip from `requirements.txt`. HOMR is not bundled: when the user starts OMR, uv downloads the pinned CPU package and model into a separate cache/environment. Review all upstream notices and model/training-data terms before redistributing or offering a service based on HOMR. Keep upstream copyright and license notices when redistributing their files. Do not bundle proprietary VNI font files; use a properly licensed system font fallback.
