"""Traceable ZIP packaging for ScoreFlow session outputs.

A package may contain partial deliverables. Its manifest explicitly records
missing artifacts and QA status; packaging never upgrades a REVIEW artifact
to release-ready.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import PurePosixPath
from typing import Any, Iterable


def _safe_name(value: Any) -> str:
    name = PurePosixPath(str(value or "artifact.bin").replace("\\\\", "/")).name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return name or "artifact.bin"


def _bytes(value: Any) -> bytes:
    if isinstance(value, bytes):
        return value
    if isinstance(value, bytearray):
        return bytes(value)
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, str):
        return value.encode("utf-8")
    raise TypeError("Artifact data must be bytes-like or text.")


def build_output_package(
    artifacts: Iterable[dict[str, Any]],
    *,
    package_stem: str = "scoreflow_output",
    quality_gates: dict[str, bool | None] | None = None,
    blockers: Iterable[str] = (),
) -> tuple[bytes, dict[str, Any]]:
    """Build and verify a ZIP; partial packages are allowed but never mislabelled."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", str(package_stem or "scoreflow_output")).strip("._")
    stem = stem or "scoreflow_output"
    gates = dict(quality_gates or {})
    blocker_list = [str(x).strip() for x in blockers if str(x).strip()]
    entries: list[tuple[str, bytes, str, str]] = []
    seen: set[str] = set()

    for index, item in enumerate(artifacts):
        if not isinstance(item, dict):
            raise TypeError(f"Artifact {index} must be a dictionary.")
        name = _safe_name(item.get("file_name") or item.get("name"))
        payload = _bytes(item.get("data", b""))
        if not payload:
            continue
        candidate = name
        counter = 2
        while candidate.casefold() in seen:
            path = PurePosixPath(name)
            candidate = f"{path.stem}_{counter}{''.join(path.suffixes)}"
            counter += 1
        seen.add(candidate.casefold())
        role = str(item.get("role") or "diagnostic")
        entries.append((candidate, payload, str(item.get("mime") or "application/octet-stream"), role))

    required = ("presentation_pdf_or_vector_pdf",)
    has_pdf = any(name.casefold().endswith(".pdf") for name, *_ in entries)
    all_gates_pass = bool(gates) and all(value is True for value in gates.values())
    if not entries or not has_pdf:
        status = "INCOMPLETE"
    elif all_gates_pass and not blocker_list:
        status = "RELEASE_READY"
    else:
        status = "PREVIEW_REVIEW"

    manifest = {
        "package": "ScoreFlow Output Package",
        "schema_version": "1.0.0",
        "package_stem": stem,
        "status": status,
        "release_ready": status == "RELEASE_READY",
        "required_artifacts": list(required),
        "required_artifacts_present": {"presentation_pdf_or_vector_pdf": has_pdf},
        "quality_gates": gates,
        "blockers": blocker_list + ([] if has_pdf else ["No PDF deliverable included."]),
        "artifacts": [
            {"path": name, "role": role, "mime": mime, "size_bytes": len(payload),
             "sha256": hashlib.sha256(payload).hexdigest()}
            for name, payload, mime, role in entries
        ],
    }
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name, payload, _mime, _role in entries:
            archive.writestr(name, payload)
        archive.writestr("package_manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True))
    result = output.getvalue()
    with zipfile.ZipFile(io.BytesIO(result), "r") as archive:
        bad = archive.testzip()
        if bad:
            raise RuntimeError(f"ZIP verification failed: {bad}")
    return result, manifest
