"""Read-only Streamlit view for ScoreFlow DAG checkpoint telemetry."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

STAGE_LABELS = {
    "source_metadata": "Source metadata OCR",
    "source_preprocess": "Source preprocessing",
    "omr": "OMR recognition",
    "lyrics_ocr": "Lyrics OCR",
    "omr_rest_reconciliation": "Rest reconciliation",
    "section_lyric_normalization": "Section / lyric normalization",
    "source_metadata_apply": "Apply source metadata",
    "chord_ocr": "Chord OCR",
    "typography_resolution": "Typography resolution",
    "layout": "Unified layout",
    "musicxml_qa": "MusicXML QA",
    "musicxml_theory_qa": "Music theory QA",
    "musicxml_integrity_qa": "MusicXML integrity QA",
    "render_pdf": "PDF rendering",
    "pdf_visual_qa": "PDF visual QA",
    "independent_validator": "Independent validation",
    "knowledge_research": "Knowledge research",
    "knowledge_curator": "Knowledge curation & experience",
}

STAGE_MODES = {
    "source_metadata": "Độc lập",
    "source_preprocess": "Độc lập",
    "knowledge_research": "Độc lập · Research",
    "knowledge_curator": "Tiếp sức · Curator",
    "musicxml_theory_qa": "Độc lập sau QA",
    "musicxml_integrity_qa": "Độc lập sau QA",
}

STATUS_LABELS = {
    "PENDING": "Waiting",
    "RUNNING": "Running",
    "PASS": "Pass",
    "SKIPPED": "Skipped",
    "REVIEW": "Review",
    "FAIL": "Fail",
    "BLOCKED": "Blocked",
}


def load_checkpoint(path: str | Path) -> dict[str, Any] | None:
    """Load a checkpoint defensively; an absent/invalid file is not a run."""
    target = Path(path)
    if not target.is_file():
        return None
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, dict) and isinstance(payload.get("tasks"), dict) else None


def render_agent_dashboard(st, checkpoint_path: str | Path) -> None:
    """Render the latest persisted DAG state without fabricating activity."""
    with st.expander("🤖 Agent Monitoring · DAG V2", expanded=False):
        st.caption("Trạng thái lấy từ checkpoint của orchestrator; không phải tiến độ suy đoán.")
        payload = load_checkpoint(checkpoint_path)
        if payload is None:
            st.info("Chưa có lần chạy DAG nào được ghi nhận. Luồng Streamlit hiện tại vẫn dùng pipeline legacy; dashboard sẽ hiển thị dữ liệu khi DAG được nối vào nút xử lý.")
            return

        tasks = payload["tasks"]
        counts = {key: 0 for key in STATUS_LABELS}
        rows = []
        for name, label in STAGE_LABELS.items():
            item = tasks.get(name, {})
            status = str(item.get("status", "PENDING")).upper()
            if status not in counts:
                status = "PENDING"
            counts[status] += 1
            duration = item.get("duration_ms")
            rows.append({
                "Agent / Stage": label,
                "Coordination": STAGE_MODES.get(name, "Tiếp sức"),
                "Status": STATUS_LABELS[status],
                "Duration (s)": round(float(duration) / 1000, 2) if duration is not None else "—",
                "Error": item.get("error") or "",
            })

        total = len(STAGE_LABELS)
        completed = sum(counts[key] for key in ("PASS", "REVIEW", "FAIL", "BLOCKED", "SKIPPED"))
        c1, c2, c3 = st.columns(3)
        c1.metric("Completed", f"{completed}/{total}")
        c2.metric("Running", counts["RUNNING"])
        c3.metric("Needs attention", counts["REVIEW"] + counts["FAIL"] + counts["BLOCKED"])
        st.progress(min(completed / total, 1.0))
        st.caption(
            f"Run: {payload.get('run_id', 'unknown')} · "
            f"Status: {payload.get('status', 'UNKNOWN')} · "
            f"Updated: {payload.get('updated_at', 'unknown')}"
        )
        st.dataframe(rows, use_container_width=True, hide_index=True)
        if counts["RUNNING"]:
            st.warning("Có stage đang chạy. Làm mới trang để đọc checkpoint mới nhất.")
        if counts["REVIEW"] or counts["FAIL"] or counts["BLOCKED"]:
            with st.expander("Stage cần xem lại", expanded=True):
                for row in rows:
                    if row["Status"] in {"Review", "Fail", "Blocked"}:
                        st.write(f"**{row['Agent / Stage']} — {row['Status']}**")
                        if row["Error"]:
                            st.code(row["Error"])
