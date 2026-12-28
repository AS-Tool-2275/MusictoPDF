#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build a traceable ZIP bundle for ScoreFlow output artifacts.

The archive always distinguishes the four primary deliverables from diagnostic
reports. A successful ZIP build does not imply a release-ready musical score:
release readiness is derived from required artifact presence and explicit QA
gates supplied by the pipeline.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from pathlib import PurePosixPath
from typing import Any, Iterable

_CORE_ROLES = ("musicxml", "pdf", "spacing_optimizer", "render_report")
_CORE_SUFFIXES = {
    "musicxml": (".musicxml", ".xml", ".mxl"),
    "pdf": (".pdf",),
    "spacing_optimizer": (".spacing_optimizer.json", ".layout.json"),
    "render_report": (".render_report.json", ".render_pdf.json"),
}


def _safe_basename(value: Any) -> str:
    """Return a safe archive basename; never trust a user-supplied path."""
    raw = str(value or "").replace("\\", "/")
    name = PurePosixPath(raw).name
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("._")
    return name or "artifact.bin"


def _role_for_name(name: str) -> str | None:
    lowered = name.casefold()
    for role, suffixes in _CORE_SUFFIXES.items():
        if any(lowered.endswith(suffix) for suffix in suffixes):
            return role
    return None


def _entry_bytes(entry: dict[str, Any]) -> bytes:
    value = entry.get("data", b"")
    if isinstance(value, bytes):
        return value
    if isinstance(value, bytearray):
        return bytes(value)
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, str):
        return value.encode("utf-8")
    raise TypeError(f"Unsupported artifact payload type: {type(value).__name__}")


def build_output_package(
    artifacts: Iterable[dict[str, Any]],
    *,
    package_stem: str = "score_final",
    quality_gates: dict[str, bool | None] | None = None,
    blockers: Iterable[str] = (),
) -> tuple[bytes, dict[str, Any]]:
    """Create an output ZIP and manifest from in-memory Streamlit downloads.

    Core deliverables are normalized into the archive root with a shared stem.
    All remaining files are placed under reports/. A package can be created for
    incomplete/REVIEW runs, but it is only RELEASE_READY when all four core
    artifacts exist and every explicitly supplied QA gate is True.
    """
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", str(package_stem or "score_final"))
    stem = stem.strip("._") or "score_final"
    supplied_gates = dict(quality_gates or {})
    blocker_list = [str(item).strip() for item in blockers if str(item).strip()]

    normalized: list[dict[str, Any]] = []
    for index, entry in enumerate(artifacts):
        if not isinstance(entry, dict):
            raise TypeError(f"Artifact entry {index} must be a dictionary.")
        name = _safe_basename(entry.get("file_name") or entry.get("name"))
        payload = _entry_bytes(entry)
        normalized.append({
            "name": name,
            "data": payload,
            "mime": str(entry.get("mime") or "application/octet-stream"),
            "role": _role_for_name(name),
            "label": str(entry.get("label") or name),
        })

    selected: dict[str, dict[str, Any]] = {}
    for role in _CORE_ROLES:
        candidates = [item for item in normalized if item["role"] == role]
        if candidates:
            # Prefer a single, canonical output over source/intermediate files.
            def rank(item: dict[str, Any]) -> tuple[int, int, str]:
                lowered = item["name"].casefold()
                source_penalty = 1 if any(tag in lowered for tag in ("source", "original", "omr")) else 0
                final_bonus = 0 if any(tag in lowered for tag in ("final", "qa", "release")) else 1
                return source_penalty, final_bonus, lowered
            selected[role] = sorted(candidates, key=rank)[0]

    core_present = {role: role in selected for role in _CORE_ROLES}
    all_gates_pass = bool(supplied_gates) and all(value is True for value in supplied_gates.values())
    if not all(core_present.values()):
        package_status = "INCOMPLETE"
    elif all_gates_pass and not blocker_list:
        package_status = "RELEASE_READY"
    else:
        package_status = "PREVIEW_REVIEW"

    archive_entries: list[tuple[str, bytes, str, str]] = []
    consumed_ids: set[int] = set()
    for role in _CORE_ROLES:
        item = selected.get(role)
        if item is None:
            continue
        consumed_ids.add(id(item))
        suffix = {
            "musicxml": ".mxl" if item["name"].casefold().endswith(".mxl") else ".musicxml",
            "pdf": ".pdf",
            "spacing_optimizer": ".spacing_optimizer.json",
            "render_report": ".render_report.json",
        }[role]
        archive_entries.append((f"{stem}{suffix}", item["data"], item["mime"], role))

    report_names: set[str] = set()
    for item in normalized:
        if id(item) in consumed_ids:
            continue
        candidate = item["name"]
        if candidate in report_names or candidate.casefold() in {
            f"{stem}{suffix}".casefold()
            for suffix in (".musicxml", ".pdf", ".spacing_optimizer.json", ".render_report.json")
        }:
            base = PurePosixPath(candidate).stem
            extension = "".join(PurePosixPath(candidate).suffixes)
            candidate = f"{base}_{len(report_names) + 1}{extension}"
        report_names.add(candidate)
        archive_entries.append((f"reports/{candidate}", item["data"], item["mime"], item["role"] or "diagnostic_report"))

    artifact_manifest = [
        {
            "path": path,
            "role": role,
            "mime": mime,
            "size_bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest(),
        }
        for path, payload, mime, role in archive_entries
    ]
    effective_blockers = list(blocker_list)
    missing_roles = [role for role, present in core_present.items() if not present]
    if missing_roles:
        effective_blockers.append("Missing required deliverables: " + ", ".join(missing_roles))
    failed_gates = [name for name, value in supplied_gates.items() if value is not True]
    if failed_gates:
        effective_blockers.append("QA gates not PASS: " + ", ".join(failed_gates))
    manifest = {
        "package": "ScoreFlow Output Package",
        "schema_version": "1.0.0",
        "package_stem": stem,
        "status": package_status,
        "release_ready": package_status == "RELEASE_READY",
        "required_artifacts": list(_CORE_ROLES),
        "required_artifacts_present": core_present,
        "quality_gates": supplied_gates,
        "blockers": effective_blockers,
        "artifacts": artifact_manifest,
    }

    output = io.BytesIO()
    with zipfile.ZipFile(output, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path, payload, _mime, _role in archive_entries:
            archive.writestr(path, payload)
        archive.writestr(
            "package_manifest.json",
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True),
        )
    payload = output.getvalue()
    # Confirm the archive can be reopened and contains no corrupted members.
    with zipfile.ZipFile(io.BytesIO(payload), mode="r") as verification:
        damaged_member = verification.testzip()
        if damaged_member is not None:
            raise RuntimeError(f"Output package verification failed at {damaged_member!r}.")
    return payload, manifest
