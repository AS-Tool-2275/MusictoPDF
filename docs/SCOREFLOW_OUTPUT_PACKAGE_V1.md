# ScoreFlow Output Package v1

ScoreFlow creates a single ZIP handoff in addition to the existing individual downloads.

## Archive structure

```text
<score-name>.scoreflow_package.zip
├── <score-name>.musicxml
├── <score-name>.pdf
├── <score-name>.spacing_optimizer.json
├── <score-name>.render_report.json
├── reports/
│   ├── <score-name>.omr_report.json
│   ├── <score-name>.lyrics_ocr.json
│   ├── <score-name>.chord_ocr.json
│   ├── <score-name>.layout_preserve.json
│   └── ...
└── package_manifest.json
```

The four root files are the primary deliverables. Diagnostic reports are retained under `reports/` and keep their original filenames. A compressed MusicXML (`.mxl`) retains that extension. The DAG's stage report names `layout.json` and `render_pdf.json` are normalized to the spacing and render report roles, so both execution routes produce the same root layout.

## Manifest and release status

The manifest records:
- package/schema version and shared output stem;
- required artifact presence;
- each included artifact's path, role, MIME type, byte size and SHA-256 digest;
- named quality gates and blockers.

The package status has three values:

| Status | Meaning |
|---|---|
| `RELEASE_READY` | All four primary artifacts exist, every supplied QA gate is explicitly `true`, and no blocker is present. |
| `PREVIEW_REVIEW` | All four primary artifacts exist, but one or more gates are false/missing or blockers remain. |
| `INCOMPLETE` | At least one primary artifact is missing. |

Creating a ZIP is only a packaging operation. It does not establish musical correctness, visual correctness, source confirmation, or deployment readiness. The app may provide a diagnostic package for incomplete/REVIEW runs, but the manifest must not promote them to release-ready.

## Integrity and safety

Archive member names are reduced to safe basenames before writing. Core deliverables are normalized to one shared stem. The completed ZIP is reopened and checked with `ZipFile.testzip()` before being offered for download. Individual downloads remain available separately.
