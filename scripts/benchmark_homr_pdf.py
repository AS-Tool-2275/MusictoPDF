#!/usr/bin/env python3
"""Run the isolated HOMR backend against a local PDF or image.

The report is an execution/structure review artifact only. Without a separate
human-confirmed reference score it does not calculate recognition accuracy.
No result is auto-confirmed and the source file is never modified or uploaded.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import sys
import time

from scoreflow.recognition import HomrConfig, HomrMusicRecognitionEngine, MusicRecognitionAgent
from scoreflow.source import SourceAnalyzerConfig, analyze_source


def build_report(source, artifact, *, elapsed_seconds: float, timeout_seconds: int) -> dict[str, object]:
    serialized = artifact.to_dict()
    status_counts = Counter(item.status.value for item in artifact.candidates)
    return {
        "schema_version": 1,
        "status": "REVIEW_REQUIRED" if artifact.candidates else "NO_SYMBOLS_RETURNED",
        "source": source.to_dict(),
        "engine": {
            "id": artifact.producer_id,
            "timeout_seconds_per_page": timeout_seconds,
            "elapsed_seconds": round(elapsed_seconds, 3),
        },
        "recognition": {
            "candidate_count": len(artifact.candidates),
            "measure_candidate_count": len(artifact.measure_candidates),
            "status_counts": dict(status_counts),
            "warnings": list(artifact.warnings),
            "artifact": serialized,
        },
        "accuracy": {
            "status": "NOT_MEASURED_NO_HUMAN_GROUND_TRUTH",
            "note": (
                "A successful OMR run and structurally valid candidates do not establish "
                "pitch, rhythm, measure, lyric, chord or musical-equivalence accuracy."
            ),
        },
        "safety": {
            "all_model_candidates_require_human_review": True,
            "source_modified": False,
            "source_uploaded": False,
            "automatic_music_repairs_performed": False,
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Benchmark HOMR on a local PDF/image through ScoreFlow's review-first adapter."
    )
    parser.add_argument("--input", required=True, type=Path, help="Source PDF, PNG, JPEG or TIFF")
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("scoreflow_homr_benchmark.json"),
        help="JSON report path (default: ./scoreflow_homr_benchmark.json)",
    )
    parser.add_argument(
        "--executable",
        default=None,
        help="HOMR executable; defaults to SCOREFLOW_HOMR_EXECUTABLE or 'homr'",
    )
    parser.add_argument("--dpi", type=int, default=200)
    parser.add_argument("--timeout", type=int, default=900, help="Per-page timeout in seconds")
    parser.add_argument("--max-pages", type=int, default=20)
    args = parser.parse_args()

    if not args.input.is_file():
        parser.error(f"--input does not exist or is not a file: {args.input}")
    if args.timeout < 1:
        parser.error("--timeout must be positive")

    configured = args.executable or os.environ.get("SCOREFLOW_HOMR_EXECUTABLE", "").strip()
    if configured:
        executable = configured
    elif shutil.which("homr"):
        executable = "homr"
    elif shutil.which("uv"):
        executable = "uv"
    elif shutil.which("uvx"):
        executable = "uvx"
    else:
        executable = "homr"
    started = time.monotonic()
    try:
        source = analyze_source(
            args.input.read_bytes(),
            args.input.name,
            config=SourceAnalyzerConfig(dpi=args.dpi, max_pages=args.max_pages),
        )
        engine = HomrMusicRecognitionEngine(
            HomrConfig(executable=executable, timeout_seconds=args.timeout)
        )
        artifact = MusicRecognitionAgent(engine).recognize(source)
        report = build_report(
            source,
            artifact,
            elapsed_seconds=time.monotonic() - started,
            timeout_seconds=args.timeout,
        )
    except Exception as exc:
        report = {
            "schema_version": 1,
            "status": "FAILED",
            "source_path": str(args.input.resolve()),
            "engine_executable": executable,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "accuracy": {"status": "NOT_MEASURED"},
            "safety": {
                "source_modified": False,
                "source_uploaded": False,
                "automatic_music_repairs_performed": False,
            },
        }
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2), file=sys.stderr)
        return 3

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if artifact.candidates else 2


if __name__ == "__main__":
    raise SystemExit(main())
