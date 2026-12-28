#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ScoreFlow Streamlit app: Score Reader OMR -> MusicXML -> Verovio -> PDF."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager, nullcontext
from pathlib import Path
from uuid import uuid4

import streamlit as st
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parent
CORE = ROOT / "core"
ENGINE = CORE / "score_to_pdf_flexible.py"
DIRECT_VEROVIO_RENDERER = ROOT / "scoreflow_direct_verovio.py"
sys.path.insert(0, str(CORE))

from score_reader_omr import (  # noqa: E402
    parse_page_selection,
    recognize_to_musicxml,
    score_reader_diagnostics,
)

from musicxml_qa import validate_and_repair_musicxml  # noqa: E402
from source_preprocessor import preprocess_inputs_for_omr  # noqa: E402
from lyrics_ocr import recover_lyrics_from_source  # noqa: E402
from chord_ocr import recover_chords_from_source, normalize_musicxml_chord_display  # noqa: E402
from pdf_visual_qa import (  # noqa: E402
    TARGET_PAGE_SIZE_MM,
    inspect_pdf_layout,
    musicxml_chord_tokens,
    musicxml_lyric_word_sequences,
)
from source_metadata import extract_source_metadata, apply_source_metadata_to_musicxml  # noqa: E402
from omr_rest_reconcile import reconcile_unbacked_omr_rests  # noqa: E402
from scoreflow_layout_controller import apply_unified_score_layout  # noqa: E402
from scoreflow_spacing_optimizer import normalize_section_lyric_numbers  # noqa: E402
from musicxml_theory_qa import analyze_musicxml_theory  # noqa: E402
from scoreflow_manual_merge import apply_manual_measure_merges  # noqa: E402
from scoreflow_direct_verovio import _discover_text_font_file, _musicxml_lyric_texts  # noqa: E402
from scoreflow_agents.monitoring import render_agent_dashboard  # noqa: E402
from scoreflow_output_package import build_output_package  # noqa: E402

def _target_systems_per_page(
    profile: str,
    presentation_mode: str,
    standard_systems: int,
) -> int:
    """Honor the profile's published page cap; content-aware packing may use fewer."""
    if profile == "standard":
        return max(2, min(10, int(standard_systems)))
    return 3 if presentation_mode == "projection" else 4


def _parse_measure_numbers(raw: str) -> list[str]:
    """Parse comma-separated measure numbers and inclusive ranges (e.g. 1,4,8-10)."""
    values: set[str] = set()
    for chunk in (raw or "").split(","):
        item = chunk.strip()
        if not item:
            continue
        if "-" in item:
            left, right = (part.strip() for part in item.split("-", 1))
            if not left.isdigit() or not right.isdigit():
                raise ValueError(f"Invalid measure range: {item}")
            start, end = int(left), int(right)
            if start <= 0 or end < start or end - start > 500:
                raise ValueError(f"Invalid measure range: {item}")
            values.update(str(number) for number in range(start, end + 1))
        else:
            if not item.isdigit() or int(item) <= 0:
                raise ValueError(f"Invalid measure number: {item}")
            values.add(str(int(item)))
    return sorted(values, key=int)


def _parse_measure_pairs(raw: str) -> list[tuple[str, str]]:
    """Parse explicit adjacent fragment pairs: 4+5, 12+13."""
    pairs: list[tuple[str, str]] = []
    used: set[str] = set()
    for item in (raw or "").split(","):
        token = item.strip()
        if not token:
            continue
        match = re.fullmatch(r"(\d+)\s*\+\s*(\d+)", token)
        if not match:
            raise ValueError(f"Cặp ô nhịp không hợp lệ: {token}. Dùng dạng 4+5, 12+13.")
        first, second = match.groups()
        if int(second) != int(first) + 1:
            raise ValueError(f"Chỉ ghép hai ô liền kề: {token}.")
        if first in used or second in used:
            raise ValueError(f"Một ô nhịp xuất hiện trong nhiều cặp ghép: {token}.")
        used.update((first, second))
        pairs.append((first, second))
    return pairs


try:
    from verovio_renderer import verovio_diagnostics  # noqa: E402
    VEROVIO_STATUS = verovio_diagnostics()
except Exception as exc:
    VEROVIO_STATUS = {"available": False, "error": f"{type(exc).__name__}: {exc}"}

OMR_STATUS = score_reader_diagnostics()
MAX_OMR_PAGES = int(os.environ.get("SCOREFLOW_MAX_OMR_PAGES", "12"))
MAX_UPLOAD_BYTES = int(os.environ.get("SCOREFLOW_MAX_UPLOAD_MB", "50")) * 1024 * 1024

# Keep generated downloads in this browser session. Streamlit reruns the script
# after normal widget interactions, while TemporaryDirectory is cleaned up.
DOWNLOADS_KEY = "scoreflow_download_files"
PROCESS_LOG_KEY = "scoreflow_process_log"
CHECKPOINT_SESSION_KEY = "scoreflow_agent_checkpoint_session_id"


def _scoreflow_checkpoint_path() -> str:
    """Return a per-browser-session checkpoint path to prevent cross-user overwrites."""
    session_id = st.session_state.get(CHECKPOINT_SESSION_KEY)
    if not session_id:
        session_id = uuid4().hex
        st.session_state[CHECKPOINT_SESSION_KEY] = session_id
    configured = os.environ.get("SCOREFLOW_AGENT_CHECKPOINT")
    if configured:
        configured_path = Path(configured)
        if "{session_id}" in str(configured):
            return str(configured).replace("{session_id}", session_id)
        suffix = configured_path.suffix or ".json"
        return str(configured_path.with_name(
            f"{configured_path.stem}-{session_id}{suffix}"
        ))
    return str(ROOT / ".scoreflow_runs" / f"session-{session_id}.json")


def _store_download(files: list[dict], label: str, path: Path, mime: str) -> None:
    """Copy a generated artifact into session memory before its temp folder closes."""
    if path.is_file():
        files.append(
            {
                "label": label,
                "file_name": path.name,
                "mime": mime,
                "data": path.read_bytes(),
            }
        )


def _store_output_package(
    files: list[dict],
    package_stem: str,
    *,
    quality_gates: dict[str, bool | None],
    blockers: list[str] | None = None,
) -> dict:
    """Add a traceable ZIP package without promoting an unverified Preview."""
    payload, manifest = build_output_package(
        files,
        package_stem=package_stem,
        quality_gates=quality_gates,
        blockers=blockers or [],
    )
    files.append({
        "label": f"⬇️ Tải gói ScoreFlow · {manifest['status']}",
        "file_name": f"{package_stem}.scoreflow_package.zip",
        "mime": "application/zip",
        "data": payload,
    })
    return manifest


class _ProcessLogProgress:
    """Drop the visual progress bar while preserving its messages in Process log."""

    def __init__(self, lines: list[str], placeholder=None) -> None:
        self._lines = lines
        self._placeholder = placeholder

    def progress(self, value: float, text: str | None = None) -> None:
        message = text or f"Progress: {float(value):.0%}"
        self._lines.append(f"[PROGRESS] {message}")
        if self._placeholder is not None:
            self._placeholder.text("\n".join(self._lines)[-40000:])


class _ProcessLogStreamlit:
    """Capture transient Streamlit status/details instead of rendering many run steps."""

    _OUTPUT_METHODS = {
        "caption", "code", "error", "info", "json", "markdown",
        "subheader", "success", "text", "title", "warning", "write",
    }

    def __init__(self, delegate, lines: list[str], placeholder=None) -> None:
        self._delegate = delegate
        self._lines = lines
        self._placeholder = placeholder

    def _record(self, level: str, value) -> None:
        if isinstance(value, str):
            rendered = value
        else:
            try:
                rendered = json.dumps(value, ensure_ascii=False, default=str)
            except Exception:
                rendered = repr(value)
        limit = 12000 if level == "TEXT" else 5000
        if len(rendered) > limit:
            rendered = rendered[:limit] + " … [truncated]"
        self._lines.append(f"[{level}] {rendered}")
        if self._placeholder is not None:
            self._placeholder.text("\n".join(self._lines)[-40000:])

    def __getattr__(self, name: str):
        if name == "spinner":
            def _spinner(label, *args, **kwargs):
                self._record("RUN", label)
                return nullcontext()
            return _spinner

        if name == "expander":
            def _expander(label, *args, **kwargs):
                self._record("DETAIL", label)
                return nullcontext()
            return _expander

        if name == "progress":
            def _progress(value=0.0, text=None, *args, **kwargs):
                self._record("PROGRESS", text or f"Progress: {float(value):.0%}")
                return _ProcessLogProgress(self._lines, self._placeholder)
            return _progress

        if name in self._OUTPUT_METHODS:
            def _output(*args, **kwargs):
                value = " ".join(str(item) for item in args)
                if name == "json" and args:
                    value = args[0]
                self._record(name.upper(), value)
                return None
            return _output

        return getattr(self._delegate, name)


@contextmanager
def _capture_process_ui(lines: list[str], placeholder=None):
    """Temporarily route Streamlit run-step output into one text log."""
    global st
    original_st = st
    st = _ProcessLogStreamlit(original_st, lines, placeholder)
    try:
        yield
    finally:
        st = original_st

_OMR_WRITER_LOCK = __import__("threading").RLock()


def _recognize_with_source_notation(
    input_paths,
    output_path,
    *,
    page_layout,
    pages,
    json_output,
    progress_callback,
    source_meter,
    source_key_fifths,
):
    """Temporarily pass explicit source notation to Score Reader's writer.

    The upstream Interpreter constructor has no initial-meter parameter in
    Score Reader 0.2.5. Its write_musicxml() API does accept meter/key_fifths.
    This adapter changes only the exported attributes; note/rest durations
    remain untouched and the QA stage checks them against the selected meter.
    """
    import score_reader

    with _OMR_WRITER_LOCK:
        original_writer = score_reader.write_musicxml

        def configured_writer(document, path, *args, **kwargs):
            if source_meter is not None:
                kwargs["meter"] = source_meter
            if source_key_fifths is not None:
                kwargs["key_fifths"] = source_key_fifths
            return original_writer(document, path, *args, **kwargs)

        score_reader.write_musicxml = configured_writer
        try:
            return recognize_to_musicxml(
                input_paths,
                output_path,
                page_layout=page_layout,
                pages=pages,
                json_output=json_output,
                progress_callback=progress_callback,
            )
        finally:
            score_reader.write_musicxml = original_writer


st.set_page_config(page_title="ScoreFlow – Sheet Music Studio", page_icon="🎼", layout="wide")
if DOWNLOADS_KEY not in st.session_state:
    st.session_state[DOWNLOADS_KEY] = []
if PROCESS_LOG_KEY not in st.session_state:
    st.session_state[PROCESS_LOG_KEY] = []
st.title("🎼 ScoreFlow – Sheet Music Studio")
st.caption("Cloud edition · PDF/ảnh → Score Reader OMR → MusicXML → Verovio → PDF vector")
st.caption(f"Giới hạn Cloud mặc định: {MAX_UPLOAD_BYTES // (1024 * 1024)} MB tổng upload/lượt · tối đa {MAX_OMR_PAGES} trang OMR mỗi lượt.")
render_agent_dashboard(st, _scoreflow_checkpoint_path())

with st.sidebar:
    st.header("0. Processing engine")
    processing_engine = st.selectbox(
        "Luồng xử lý",
        ["Production – Legacy ổn định", "Multi-Agent DAG (Preview)"],
        index=0,
        help=(
            "Production tiếp tục dùng pipeline sequential hiện tại. "
            "Multi-Agent DAG chạy 18 stage có checkpoint, QA và independent validation; "
            "PDF/ảnh chỉ được release PASS khi có nguồn MusicXML đã xác nhận."
        ),
    )
    st.header("1. Định dạng đầu ra")
    profile = st.selectbox(
        "Engraving profile",
        ["2027", "2026", "standard"],
        index=0,
        format_func=lambda v: {
            "2027": "Format 2027 – Landscape 16:9",
            "2026": "Format 2026 – Portrait",
            "standard": "Standard – tùy chỉnh",
        }[v],
    )
    systems = st.slider("Systems per page (chỉ Standard)", 2, 10, 4, disabled=profile != "standard")
    renderer = st.selectbox(
        "PDF renderer",
        ["verovio", "auto", "python"],
        index=0,
        format_func=lambda v: {
            "auto": "Auto – Verovio ưu tiên",
            "verovio": "Verovio – engraving chính",
            "python": "Python Vector – fallback Format 2027",
        }[v],
        help="Nghiệm thu/production: chọn Verovio. Auto ưu tiên Verovio. Python Vector là fallback thử nghiệm cho Format 2027/Standard, chỉ dùng Preview; không dùng để nghiệm thu phát hành.",
    )
    if renderer == "python":
        st.warning("Python Vector đang ở chế độ fallback thử nghiệm. Dùng Verovio để nghiệm thu PDF; không phát hành kết quả chỉ dựa trên renderer fallback.")

    st.header("2. OMR – PDF / ảnh")
    meter_labels = [
        "— BẮT BUỘC xác nhận nhịp nguồn —",
        "2-2",
        "2-4",
        "3-4",
        "4-4",
        "5-4",
        "3-8",
        "6-8",
        "7-8",
        "9-8",
        "12-8",
    ]
    source_meter_label = st.selectbox(
        "Nhịp nguồn",
        meter_labels,
        index=0,
        help="Bắt buộc chọn đúng nhịp được in trên PDF/ảnh. Không chọn sẽ chặn OMR để tránh Score Reader tự ghi 4/4. Lựa chọn chỉ đặt time signature; không kéo giãn hoặc thay đổi duration nốt.",
    )
    # The first option is a non-numeric placeholder. Parse only actual
    # meter choices so UI copy can change without breaking the OMR startup.
    source_meter = (
        tuple(int(value) for value in source_meter_label.split("-"))
        if source_meter_label in meter_labels[1:]
        else None
    )
    key_options = {
        "Chưa xác nhận (giữ metadata OMR)": None,
        "0 sharps/flats / C major–A minor (0)": 0,
        "1 flat / F major–D minor (-1)": -1,
        "2 flats / Bb major–G minor (-2)": -2,
        "3 flats / Eb major–C minor (-3)": -3,
        "4 flats / Ab major–F minor (-4)": -4,
        "5 flats / Db major–Bb minor (-5)": -5,
        "6 flats / Gb major–Eb minor (-6)": -6,
        "7 flats / Cb major–Ab minor (-7)": -7,
        "1 sharp / G major–E minor (+1)": 1,
        "2 sharps / D major–B minor (+2)": 2,
        "3 sharps / A major–F# minor (+3)": 3,
        "4 sharps / E major–C# minor (+4)": 4,
        "5 sharps / B major–G# minor (+5)": 5,
        "6 sharps / F# major–D# minor (+6)": 6,
        "7 sharps / C# major–A# minor (+7)": 7,
    }
    source_key_label = st.selectbox(
        "Hóa biểu nguồn",
        list(key_options),
        index=0,
        help="Chọn số dấu thăng/giáng ở đầu khuông. Auto không ép C major; nó giữ key signature do OMR tạo. Ví dụ source Hồng Ân Chúa có 1 dấu giáng. Override chỉ ghi key signature, không tự đổi cao độ.",
    )
    source_key_fifths = key_options[source_key_label]
    if source_meter is None:
        st.error("Chưa xác nhận nhịp nguồn. ScoreFlow sẽ không chạy OMR với nhịp mặc định 4/4.")
    if source_key_fifths is None:
        st.caption("Hóa biểu chưa xác nhận: giữ metadata OMR nhưng không cho đánh dấu bản nhạc release-ready.")
    if OMR_STATUS.get("available"):
        st.success(
            f"Score Reader {OMR_STATUS.get('package_version')} · "
            f"Java {OMR_STATUS.get('java_version')}"
        )
    else:
        st.warning("Score Reader chưa sẵn sàng trên server.")
        for reason in OMR_STATUS.get("reasons", []):
            st.caption(f"• {reason}")
    page_layout = st.selectbox(
        "Cách đọc trang ảnh",
        ["auto", "single", "spread", "left", "right", "rotate-left", "rotate-right", "rotate-180"],
        index=0,
        help="Auto tự tìm trang đôi/lật ngang. Chọn Single khi mỗi file là một trang riêng.",
    )

    st.header("3. MusicXML QA")
    st.success("MusicXML QA Engine 2.1 · lxml + Partitura + music21")
    st.caption(
        "Kiểm tra schema, duration/type, dots, tuplets, ties và measure cursor. "
        "Không tự chèn nốt lặng để lấp ô nhịp; với PDF/ảnh, rest biên chỉ bị loại khi đối chiếu OMR xác nhận không có rest nguồn. "
        "MusicXML tải lên được giữ nguyên rest/nốt nguồn; safe repair chỉ bổ sung note type khi suy ra chính xác."
    )

    st.header("4. Ranh giới phiên khúc / điệp khúc")
    enable_partial_measures = st.checkbox(
        "Cho phép ô nhịp biên đoạn thiếu nhịp (không tự lấp rest)",
        value=False,
        help=(
            "Khi bật và nhập số ô bên dưới, ScoreFlow sẽ rà các rest ở đầu/cuối ô. "
            "Rest hiển thị nhưng không có bằng chứng rest tương ứng trong OMR sẽ được loại bỏ; "
            "rest nội bộ, rest ẩn và rest OMR nhận diện được sẽ được giữ. "
            "Các ô thiếu nhịp được đánh dấu implicit trong MusicXML QA."
        ),
    )
    partial_measure_text = st.text_input(
        "Số ô nhịp partial có chủ ý",
        value="",
        placeholder="Ví dụ: 1, 8, 9, 16",
        disabled=not enable_partial_measures,
        help="Nhập số ô nhịp cách nhau bằng dấu phẩy; hỗ trợ khoảng như 1,8-9,16.",
    )
    section_start_text = st.text_input(
        "Ô nhịp bắt đầu section mới",
        value="",
        placeholder="Ví dụ: 9, 17, 25",
        help="Đánh dấu đầu điệp khúc/phiên khúc mới để không gộp nhầm qua ranh giới này.",
    )
    auto_merge_split_measures = st.checkbox(
        "Cho phép tự gộp fragment khi đủ điều kiện an toàn (không khuyến nghị)",
        value=False,
        help="Mặc định tắt. ScoreFlow không tự chèn nốt lặng để lấp nhịp. Chỉ bật tự gộp nếu bạn chấp nhận gộp các cặp fragment được xác minh an toàn; lựa chọn thủ công bên dưới luôn được ưu tiên.",
    )
    manual_merge_enabled = st.checkbox(
        "Bật chế độ chọn ô nhịp để ghép thủ công",
        value=False,
        help="Mặc định tắt. Bạn chỉ bật khi đã xác định rõ các cặp ô bị OMR tách.",
    )
    manual_merge_text = st.text_input(
        "Các cặp ô cần ghép (đánh số theo MusicXML)",
        value="",
        placeholder="Ví dụ: 7+8, 16+17",
        disabled=not manual_merge_enabled,
        help="Chỉ ghép hai ô liền kề cùng thiếu nhịp và tổng trường độ bằng chính xác một ô. Không tạo hoặc xóa nốt, nốt lặng hay lời ca.",
    )

    st.header("5. Cách tối ưu khi trình chiếu")
    presentation_mode = st.selectbox(
        "Ưu tiên người xem",
        ["balanced", "arranger", "projection"],
        index=0,
        format_func=lambda value: {
            "balanced": "Cân bằng – người đàn và ca viên",
            "arranger": "Người đàn – ưu tiên chi tiết nốt",
            "projection": "Sân khấu – chữ lớn, ít hệ/trang",
        }[value],
        help="Balanced: khoảng 33 pt theo mẫu 2027, 4 hệ/trang. Arranger: khoảng 29,5 pt, 4 hệ/trang. Projection: khoảng 36,8 pt, 3 hệ/trang. Các lựa chọn này áp dụng cho cả PDF/ảnh lẫn MusicXML.",
    )
    layout_strategy = "unified"
    st.caption("Engraving style: Encore Vocal · Automation: Automatic. Một khuông giai điệu, nhiều phiên khúc và hợp âm; giữ nguyên cấu trúc nốt/rest từ nguồn.")
    st.caption(
        "Dàn trang hợp nhất tự chọn đúng một nguồn quyết định ngắt hệ: "
        "giữ break nguồn khi OMR ánh xạ 1:1; nếu không, dùng DP theo câu nhạc. "
        "Cả hai trường hợp dùng cùng phép đo font, lời nhiều khổ, hợp âm và kiểm tra bất biến nội dung."
    )

    st.header("5. Tuỳ chọn engraving")
    lyric_font = os.environ.get("SCOREFLOW_LYRIC_FONT", "")
    lyric_font_source_family = os.environ.get("SCOREFLOW_LYRIC_FONT_FAMILY", "Noto Sans Condensed")
    music_font = os.environ.get("NOTOMUSIC_FONT", "")
    st.caption("Cloud tự dò font hệ thống. Có thể cấu hình SCOREFLOW_LYRIC_FONT qua Secrets nếu server có font riêng được cấp phép.")

    st.header("6. Trạng thái renderer")
    if VEROVIO_STATUS.get("available"):
        st.success(f"Verovio {VEROVIO_STATUS.get('version')} available")
    else:
        st.warning("Verovio chưa sẵn sàng; Auto sẽ dùng fallback phù hợp.")
        if VEROVIO_STATUS.get("error"):
            st.caption(str(VEROVIO_STATUS["error"]))
    st.caption("Không cần Audiveris. OMR dùng Score Reader; engraving dùng Verovio.")

st.header("Chọn file nguồn")
uploaded = st.file_uploader(
    "Chọn một PDF, một MusicXML/MXL hoặc nhiều ảnh trang theo đúng thứ tự",
    type=["musicxml", "xml", "mxl", "pdf", "png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp", "gif"],
    accept_multiple_files=True,
)
output_name = st.text_input("Tên file PDF đầu ra", value="score_final")

dag_reference_musicxml = None
dag_input_suffixes = [Path(item.name).suffix.lower() for item in uploaded] if uploaded else []
dag_input_is_musicxml = (
    len(dag_input_suffixes) == 1
    and dag_input_suffixes[0] in {".musicxml", ".xml", ".mxl"}
)
if processing_engine == "Multi-Agent DAG (Preview)" and uploaded and not dag_input_is_musicxml:
    st.subheader("MusicXML đối chứng cho kiểm định nguồn")
    dag_reference_musicxml = st.file_uploader(
        "Tải MusicXML đối chứng đã được xác minh (không bắt buộc)",
        type=["musicxml", "xml"],
        accept_multiple_files=False,
        key="scoreflow_dag_confirmed_source_musicxml",
        help=(
            "Tải MusicXML đáng tin cậy của chính bản PDF/ảnh này để independent validator "
            "đối chiếu pitch, duration, rests, accidental, tie/slur, divisions, key/time "
            "và repeats. File đối chứng chỉ dùng kiểm định, không đưa vào OMR. "
            "Không có file đối chứng thì kết quả chỉ là Preview/REVIEW."
        ),
    )

if uploaded:
    st.write("**Thứ tự file đã chọn**")
    for i, item in enumerate(uploaded, 1):
        st.write(f"{i}. `{item.name}` · {item.size / 1024:.1f} KB")
    suffixes = [Path(f.name).suffix.lower() for f in uploaded]
    music_exts = {".musicxml", ".xml", ".mxl"}
    is_musicxml = len(uploaded) == 1 and suffixes[0] in music_exts
    is_pdf = len(uploaded) == 1 and suffixes[0] == ".pdf"
    is_images = all(ext in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".gif"} for ext in suffixes)
    if is_musicxml:
        st.info("MusicXML/MXL: bỏ qua OMR, chuyển thẳng sang bước kiểm tra và engraving.")
    elif is_pdf:
        st.info("PDF: Score Reader sẽ nhận diện toàn bộ trang hoặc trang do bạn chỉ định.")
        pages_text = st.text_input("Trang PDF cần đọc (ví dụ 1,3 hoặc 1-4; để trống = tất cả)", value="")
    elif is_images:
        st.info("Ảnh: Score Reader đọc theo đúng thứ tự danh sách phía trên.")
        pages_text = ""
    else:
        pages_text = ""
        st.error("Chỉ chọn một PDF, nhiều ảnh theo thứ tự, hoặc một file MusicXML/MXL. Không trộn các loại input.")
else:
    pages_text = ""
    is_musicxml = False
    is_pdf = False
    is_images = False

try:
    allowed_partial_measures = (
        _parse_measure_numbers(partial_measure_text)
        if enable_partial_measures else []
    )
    section_start_measures = _parse_measure_numbers(section_start_text)
    manual_merge_pairs = _parse_measure_pairs(manual_merge_text) if manual_merge_enabled else []
    measure_settings_valid = True
except ValueError as exc:
    allowed_partial_measures = []
    section_start_measures = []
    manual_merge_pairs = []
    measure_settings_valid = False
    st.sidebar.error(str(exc))

run = st.button(
    "🎼 Nhận diện & tạo PDF",
    type="primary",
    disabled=not uploaded or not measure_settings_valid or (not is_musicxml and source_meter is None),
    use_container_width=True,
)

process_log: list[str] = []
process_log_placeholder = None
if run and uploaded and processing_engine == "Multi-Agent DAG (Preview)":
    process_log = []
    st.session_state[DOWNLOADS_KEY] = []
    try:
        if profile != "2027":
            raise ValueError("Multi-Agent DAG hiện khóa theo acceptance contract 16:9 Format 2027; chọn Format 2027 để chạy.")
        if renderer not in {"auto", "verovio"} or not VEROVIO_STATUS.get("available"):
            raise ValueError("Multi-Agent DAG hiện chỉ phát hành preview bằng Verovio; hãy chọn Auto/Verovio và xác nhận Verovio available.")
        if manual_merge_pairs:
            raise ValueError("Multi-Agent DAG chưa nối thao tác ghép measure thủ công; dùng Production – Legacy cho lượt có manual merge.")
        suffixes = [Path(item.name).suffix.lower() for item in uploaded]
        music_exts = {".musicxml", ".xml"}
        is_dag_musicxml = len(uploaded) == 1 and suffixes[0] in music_exts
        is_dag_mxl = len(uploaded) == 1 and suffixes[0] == ".mxl"
        is_dag_pdf = len(uploaded) == 1 and suffixes[0] == ".pdf"
        is_dag_images = all(ext in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".gif"} for ext in suffixes)
        if is_dag_mxl:
            raise ValueError("DAG adapter chưa có bước unpack .mxl an toàn; chọn file .musicxml/.xml đã giải nén hoặc dùng Production – Legacy.")
        if not (is_dag_musicxml or is_dag_pdf or is_dag_images):
            raise ValueError("Multi-Agent DAG nhận một PDF, một MusicXML/XML hoặc nhiều ảnh theo thứ tự; không trộn loại input.")
        if not is_dag_musicxml and not OMR_STATUS.get("available"):
            raise RuntimeError("Score Reader OMR chưa sẵn sàng trong runtime hiện tại.")
        if not is_dag_musicxml and source_meter is None:
            raise ValueError("Đã chặn DAG OMR vì chưa xác nhận nhịp nguồn.")
        if sum(item.size for item in uploaded) > MAX_UPLOAD_BYTES:
            raise ValueError(f"Tổng upload vượt giới hạn {MAX_UPLOAD_BYTES // (1024 * 1024)} MB/lượt.")
        if is_dag_images and len(uploaded) > MAX_OMR_PAGES:
            raise ValueError(f"Vượt giới hạn {MAX_OMR_PAGES} ảnh OMR/lượt.")
        process_log.append("[DAG] Khởi tạo pipeline 18 stage; giữ Verovio làm renderer.")
        with tempfile.TemporaryDirectory(prefix="scoreflow_agent_dag_") as td:
            work = Path(td)
            input_paths = []
            for index, item in enumerate(uploaded, 1):
                safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(item.name).name)
                staged = work / f"{index:02d}_{safe_name}"
                staged.write_bytes(item.getvalue())
                input_paths.append(staged)
            confirmed_reference_path = None
            if dag_reference_musicxml is not None:
                if sum(item.size for item in uploaded) + dag_reference_musicxml.size > MAX_UPLOAD_BYTES:
                    raise ValueError("Tổng input và MusicXML đối chứng vượt giới hạn upload.")
                confirmed_reference_path = work / "confirmed_source.musicxml"
                confirmed_reference_path.write_bytes(dag_reference_musicxml.getvalue())
            selected_pdf_pages = None
            if is_dag_pdf:
                selected = parse_page_selection(pages_text)
                total_pages = len(PdfReader(str(input_paths[0])).pages)
                selected_pdf_pages = selected if selected is not None else list(range(1, total_pages + 1))
                if not selected_pdf_pages:
                    raise ValueError("Không có trang PDF được chọn.")
                if len(selected_pdf_pages) > MAX_OMR_PAGES:
                    raise ValueError(f"PDF có {total_pages} trang; giới hạn OMR là {MAX_OMR_PAGES} trang/lượt.")
                if any(page < 1 or page > total_pages for page in selected_pdf_pages):
                    raise ValueError(f"Trang chọn vượt phạm vi PDF ({total_pages} trang).")
            target_systems = _target_systems_per_page(profile, presentation_mode, systems)
            base_lyric_size = {
                "balanced": 32.95,
                "arranger": 29.5,
                "projection": 36.75,
            }[presentation_mode]
            explicit_font = lyric_font.strip() or None
            config = {
                "source_paths": [str(path) for path in input_paths],
                "workdir": str(work),
                "input_kind": "musicxml" if is_dag_musicxml else ("pdf" if is_dag_pdf else "image"),
                "selected_pdf_pages": selected_pdf_pages,
                "language": "vie+eng",
                "dpi": 300,
                "source_music_content_confirmed": False,
                "confirmed_source_musicxml_path": (
                    str(input_paths[0]) if is_dag_musicxml
                    else (str(confirmed_reference_path) if confirmed_reference_path is not None else None)
                ),
                "partial_measures": list(allowed_partial_measures),
                "section_start_measures": list(section_start_measures),
                "auto_merge_split_measures": bool(auto_merge_split_measures and not manual_merge_pairs),
                "omr_options": {
                    "page_layout": page_layout,
                    "pages": None,
                    "source_meter": source_meter if not is_dag_musicxml else None,
                    "source_key_fifths": source_key_fifths if not is_dag_musicxml else None,
                    "progress_callback": None,
                },
                "layout_options": {
                    "page_width_mm": 406.4,
                    "page_height_mm": 228.6,
                    "margin_mm": 6.35,
                    "systems_per_page": target_systems,
                    "lyric_font_size_pt": base_lyric_size,
                    "lyric_font_family": lyric_font_source_family,
                    "lyric_font_path": explicit_font,
                    "auto_fit_lyric_size": True,
                    "minimum_lyric_font_size_pt": round(base_lyric_size * 0.85, 2),
                    "preserve_source_breaks": True,
                    "engraving_style": "encore_vocal",
                    "automation_mode": "automatic",
                },
                "qa_options": {
                    "allowed_partial_measures": list(allowed_partial_measures),
                    "section_start_measures": list(section_start_measures),
                    "auto_merge_split_measures": bool(auto_merge_split_measures and not manual_merge_pairs),
                    "time_signature_override": source_meter if not is_dag_musicxml else None,
                    "key_fifths_override": source_key_fifths if not is_dag_musicxml else None,
                },
                "render_options": {
                    "page_width_mm": 406.4,
                    "page_height_mm": 228.6,
                    "margin_mm": 6.35,
                    "systems_per_page": target_systems,
                    "text_font_family": lyric_font_source_family,
                    "text_font_file": explicit_font,
                    "lyric_font_size_pt": base_lyric_size,
                },
                "pdf_qa_options": {
                    "expected_page_size_mm": [406.4, 228.6],
                    "page_size_tolerance_mm": 0.5,
                },
            }
            from scoreflow_agents import build_runtime_handlers, build_scoreflow_orchestrator
            handlers = build_runtime_handlers(omr_runner=_recognize_with_source_notation)
            orchestrator = build_scoreflow_orchestrator(handlers, max_workers=4)
            checkpoint_path = _scoreflow_checkpoint_path()
            result = orchestrator.run(
                inputs={"scoreflow": config},
                checkpoint_path=checkpoint_path,
            )
            process_log.append(f"[DAG] Run {result.run_id} · overall status={result.status.value}")
            for stage_name, stage_result in result.results.items():
                line = (
                    f"[{stage_result.status.value}] {stage_name} · "
                    f"{(stage_result.duration_ms or 0) / 1000:.2f}s"
                )
                if stage_result.error:
                    line += f" · {stage_result.error}"
                process_log.append(line)
            validator_result = result.results.get("independent_validator")
            validator_manifest = validator_result.output if validator_result and isinstance(validator_result.output, dict) else {}
            validator_report = validator_manifest.get("report", {}) if isinstance(validator_manifest, dict) else {}
            if isinstance(validator_report, dict) and validator_report:
                process_log.append(
                    "[INTEGRITY] "
                    f"pitch/duration={validator_report.get('pitched_event_signature_preserved')} · "
                    f"lyrics/note mapping={validator_report.get('lyric_assignment_preserved')} · "
                    f"protected semantics={validator_report.get('protected_music_semantics_preserved')} · "
                    f"chord/direction semantics={validator_report.get('engraving_annotations_preserved')} · "
                    f"source confirmed={validator_report.get('source_content_confirmed')}"
                )
            artifacts = validator_manifest.get("artifacts", {}) if isinstance(validator_manifest, dict) else {}
            download_files = []
            final_pdf = Path(artifacts["pdf"]) if artifacts.get("pdf") else None
            final_xml = Path(artifacts["musicxml"]) if artifacts.get("musicxml") else None
            if final_pdf is not None and final_pdf.is_file():
                label = "⬇️ Tải PDF – Release PASS" if result.status.value == "PASS" else "⬇️ Tải PDF Preview – cần review"
                _store_download(download_files, label, final_pdf, "application/pdf")
            if final_xml is not None and final_xml.is_file():
                _store_download(
                    download_files,
                    "Tải MusicXML đã QA",
                    final_xml,
                    "application/vnd.recordare.musicxml+xml",
                )
            for report_file in sorted(work.glob("*.json")):
                _store_download(
                    download_files,
                    f"Tải report · {report_file.stem}",
                    report_file,
                    "application/json",
                )
            def _stage_pass(stage_name: str) -> bool:
                stage = result.results.get(stage_name)
                return bool(
                    stage is not None
                    and getattr(stage.status, "value", stage.status) == "PASS"
                )

            validator_stage_pass = _stage_pass("independent_validator")
            package_gates = {
                "pipeline_status_pass": result.status.value == "PASS",
                "layout_pass": _stage_pass("layout"),
                "musicxml_qa_pass": _stage_pass("musicxml_qa"),
                "render_pdf_pass": _stage_pass("render_pdf"),
                "pdf_visual_qa_pass": _stage_pass("pdf_visual_qa"),
                "independent_validator_pass": validator_stage_pass,
                "source_content_confirmed": validator_report.get("source_content_confirmed") is True,
            }
            package_blockers = [
                f"{name} is not PASS."
                for name, passed in package_gates.items()
                if not passed
            ]
            package_manifest = _store_output_package(
                download_files,
                output_stem,
                quality_gates=package_gates,
                blockers=package_blockers,
            )
            process_log.append(
                f"[PACKAGE] {package_manifest['status']} · "
                f"core={sum(package_manifest['required_artifacts_present'].values())}/4 · "
                f"diagnostics={len(package_manifest['artifacts'])}"
            )
            st.session_state[DOWNLOADS_KEY] = download_files
            process_log.append(
                f"[SUMMARY] PDF={'available' if final_pdf and final_pdf.is_file() else 'not generated'} · "
                f"MusicXML={'available' if final_xml and final_xml.is_file() else 'not generated'} · "
                f"downloads={len(download_files)}"
            )
            if result.status.value != "PASS":
                process_log.append("[RELEASE] Không đánh dấu bản nhạc release-ready; kiểm tra các stage REVIEW/FAIL/BLOCKED.")
    except Exception as process_exc:
        process_log.append(f"[FATAL] {type(process_exc).__name__}: {process_exc}")
        st.session_state[DOWNLOADS_KEY] = []
    st.session_state[PROCESS_LOG_KEY] = process_log
    st.rerun()
elif run and uploaded:
    with st.expander("Process log", expanded=True):
        process_log_placeholder = st.empty()
    try:
        with _capture_process_ui(process_log, process_log_placeholder):
            if not is_musicxml and source_meter is None:
                raise ValueError(
                    "Đã chặn OMR: chưa xác nhận nhịp nguồn. Score Reader 0.2.5 mặc định xuất 4/4; "
                    "ScoreFlow không được phép dùng giá trị mặc định này như nhịp đã xác minh."
                )
            suffixes = [Path(f.name).suffix.lower() for f in uploaded]
            music_exts = {".musicxml", ".xml", ".mxl"}
            is_musicxml = len(uploaded) == 1 and suffixes[0] in music_exts
            is_pdf = len(uploaded) == 1 and suffixes[0] == ".pdf"
            is_images = all(ext in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp", ".gif"} for ext in suffixes)
            output_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(output_name).name).strip("._") or "score_final"

            if sum(item.size for item in uploaded) > MAX_UPLOAD_BYTES:
                st.error(f"Tổng dung lượng upload vượt giới hạn Cloud ({MAX_UPLOAD_BYTES // (1024 * 1024)} MB/lượt). Hãy nén hoặc chia nhỏ file.")
            elif is_images and len(uploaded) > MAX_OMR_PAGES:
                st.error(f"Bản Cloud giới hạn {MAX_OMR_PAGES} ảnh mỗi lượt OMR. Hãy chia thành nhiều lượt.")
            elif not (is_musicxml or is_pdf or is_images):
                st.error("Input không hợp lệ: chọn một PDF, một MusicXML/MXL hoặc nhiều ảnh theo thứ tự.")
            elif not is_musicxml and not OMR_STATUS.get("available"):
                st.error("Không thể chạy OMR: Score Reader chưa sẵn sàng. Xem các yêu cầu Python 3.11 và Java 17+ ở sidebar.")
            elif renderer == "python" and profile == "2026":
                st.error("Python Vector hiện chỉ hỗ trợ Format 2027/Standard. Dùng Auto hoặc Verovio cho Format 2026.")
            elif profile == "2026" and renderer == "auto" and not VEROVIO_STATUS.get("available"):
                st.error("Format 2026 cần Verovio. Kiểm tra requirements.txt và trạng thái Verovio ở sidebar rồi khởi động lại app.")
            else:
                with tempfile.TemporaryDirectory(prefix="scoreflow_streamlit_") as td:
                    work = Path(td)
                    input_paths: list[Path] = []
                    for i, item in enumerate(uploaded, 1):
                        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(item.name).name)
                        staged = work / f"{i:02d}_{safe_name}"
                        staged.write_bytes(item.getvalue())
                        input_paths.append(staged)

                    out_pdf = work / f"{output_stem}.pdf"
                    musicxml_out = work / f"{output_stem}.musicxml"
                    layout_json = work / f"{output_stem}.layout.json"
                    render_json = work / f"{output_stem}.render_report.json"
                    omr_json = work / f"{output_stem}.omr.json"
                    omr_report = None
                    source_preprocess_report = None
                    source_metadata_report = None
                    source_metadata_apply_report = None
                    global_rest_report = None
                    layout_preserve_report = None
                    spacing_report = None
                    typography_report = None
                    manual_merge_report = None
                    lyrics_report = None
                    section_number_report = None
                    chords_report = None
                    chord_display_report = None
                    source_for_render: Path
                    source_system_count: int | None = None
                    source_systems_per_page: list[int] | None = None

                    if is_musicxml:
                        source_for_render = input_paths[0]
                    else:
                        try:
                            selected_pages = parse_page_selection(pages_text if is_pdf else None)
                            pages_to_process = None
                            if is_pdf:
                                total_pdf_pages = len(PdfReader(str(input_paths[0])).pages)
                                pages_to_process = selected_pages if selected_pages is not None else list(range(1, total_pdf_pages + 1))
                                if len(pages_to_process) > MAX_OMR_PAGES:
                                    raise ValueError(
                                        f"PDF có {total_pdf_pages} trang; Cloud giới hạn {MAX_OMR_PAGES} trang OMR mỗi lượt. "
                                        "Hãy nhập ví dụ 1-6 hoặc 7-12 để chọn từng phần."
                                    )
                                if any(page > total_pdf_pages for page in pages_to_process):
                                    raise ValueError(f"Số trang chọn vượt tổng số {total_pdf_pages} trang của PDF.")

                            # Metadata/credits are extracted from every selected source
                            # page, including pages with no music staff. This is separate
                            # from lyrics OCR and never feeds the lyric-note aligner.
                            source_metadata_json = work / f"{output_stem}.source_metadata.json"
                            try:
                                with st.spinner("Đang đọc tiêu đề, tác giả và thông tin nguồn ngoài khuông nhạc..."):
                                    source_metadata_report = extract_source_metadata(
                                        input_paths,
                                        source_metadata_json,
                                        selected_pdf_pages=None if is_pdf else pages_to_process,
                                        language="vie+eng",
                                        dpi=300,
                                    )
                                st.write("**Source Metadata / Credits OCR**")
                                st.json({
                                    "status": source_metadata_report.get("status"),
                                    "metadata_fields_status": source_metadata_report.get("metadata_fields_status"),
                                    "header_ocr_evidence_available": source_metadata_report.get("header_ocr_evidence_available"),
                                    "title": source_metadata_report.get("title"),
                                    "composer": source_metadata_report.get("composer"),
                                    "source_url": source_metadata_report.get("source_url"),
                                    "email": source_metadata_report.get("email"),
                                    "channels": source_metadata_report.get("channels"),
                                    "links": source_metadata_report.get("links"),
                                    "copyright_disclaimer": source_metadata_report.get("copyright_disclaimer"),
                                    "credits": source_metadata_report.get("credits"),
                                    "other_text": source_metadata_report.get("other_text"),
                                    "pages_processed": source_metadata_report.get("pages_processed"),
                                    "warnings": source_metadata_report.get("warnings"),
                                })
                            except Exception as metadata_exc:
                                source_metadata_report = {
                                    "engine": "ScoreFlow Source Metadata OCR",
                                    "status": "REVIEW",
                                    "error": f"{type(metadata_exc).__name__}: {metadata_exc}",
                                }
                                st.warning(f"Metadata OCR chưa hoàn tất: {type(metadata_exc).__name__}: {metadata_exc}")

                            preprocess_dir = work / "source_preprocessed"
                            with st.spinner("Đang phân tích khuông và làm sạch riêng bản sao OMR; bản gốc được giữ nguyên..."):
                                source_preprocess_report = preprocess_inputs_for_omr(
                                    input_paths,
                                    preprocess_dir,
                                    selected_pdf_pages=pages_to_process,
                                    dpi=300,
                                    language="vie+eng",
                                )
                            source_systems_per_page = [
                                int(page.get("staff_systems", 0))
                                for page in source_preprocess_report.get("pages", [])
                                if page.get("status") != "SKIPPED"
                            ]
                            source_system_count = sum(source_systems_per_page)
                            if source_system_count <= 0:
                                raise ValueError("Không phát hiện được hệ thống khuông nhạc trong file nguồn.")
                            st.info(
                                f"Source Analyzer: {source_system_count} hệ thống khuông trên "
                                f"{len(source_systems_per_page)} trang có nhạc. "
                                f"Đã tạo {source_preprocess_report.get('pages_sent_to_omr', 0)} ảnh OMR; "
                                "lời ca và ký hiệu hợp âm được mask trên bản sao OMR, còn source gốc được giữ cho OCR riêng."
                            )
                            with st.expander("Chi tiết Source Analyzer", expanded=False):
                                st.json({
                                    "status": source_preprocess_report.get("status"),
                                    "source_staff_systems": source_system_count,
                                    "source_systems_per_page": source_systems_per_page,
                                    "pages": source_preprocess_report.get("pages"),
                                    "principle": source_preprocess_report.get("principle"),
                                })

                            progress_bar = st.progress(0.0, text="Đang khởi tạo Score Reader OMR...")

                            def update_progress(done: int, total: int, page_number: int) -> None:
                                ratio = min(1.0, done / max(1, total))
                                progress_bar.progress(
                                    ratio,
                                    text=f"Đang nhận diện trang sạch {page_number} ({done}/{total})...",
                                )

                            omr_inputs = [Path(value) for value in source_preprocess_report["omr_input_paths"]]
                            with st.spinner("Score Reader đang nhận diện nốt trên bản sao đã mask lyric/chord labels; bản nguồn gốc được giữ nguyên..."):
                                omr_report = _recognize_with_source_notation(
                                    omr_inputs,
                                    musicxml_out,
                                    page_layout=page_layout,
                                    pages=None,
                                    json_output=omr_json,
                                    progress_callback=update_progress,
                                    source_meter=source_meter,
                                    source_key_fifths=source_key_fifths,
                                )
                            omr_report["source_meter_override"] = (
                                list(source_meter) if source_meter is not None else "not_applicable_musicxml_or_blocked"
                            )
                            omr_report["source_key_fifths"] = source_key_fifths
                            omr_report["source_key_label"] = source_key_label
                            omr_report["source_staff_systems"] = source_system_count
                            omr_report["source_systems_per_page"] = source_systems_per_page
                            omr_report["source_preprocessor_status"] = source_preprocess_report.get("status")
                            progress_bar.progress(1.0, text="OMR hoàn tất. Đang OCR lời trên source gốc...")

                            lyrics_musicxml = work / f"{output_stem}.lyrics.musicxml"
                            lyric_sources = source_preprocess_report.get("lyric_source_paths", [])
                            try:
                                with st.spinner("Đang nhận diện lời tiếng Việt từ source gốc và căn âm tiết theo note..."):
                                    lyrics_report = recover_lyrics_from_source(
                                        lyric_sources,
                                        omr_json,
                                        musicxml_out,
                                        lyrics_musicxml,
                                        selected_pdf_pages=source_preprocess_report.get("lyric_source_pdf_pages"),
                                        language="vie+eng",
                                        dpi=300,
                                    )
                                if lyrics_musicxml.is_file():
                                    source_for_render = lyrics_musicxml
                                else:
                                    source_for_render = musicxml_out

                                # Default OMR policy: never pad measures with generated rests.
                                # Reconcile every boundary rest against source OMR evidence first.
                                # This step is skipped for uploaded MusicXML because there is no
                                # independent OMR provenance to justify deleting an event.
                                if not is_musicxml and omr_json.is_file() and source_for_render.is_file():
                                    global_reconciled_xml = work / f"{output_stem}.omr_rest_reconciled.musicxml"
                                    try:
                                        global_rest_report = reconcile_unbacked_omr_rests(
                                            source_for_render,
                                            omr_json,
                                            global_reconciled_xml,
                                            partial_measures=allowed_partial_measures,
                                        )
                                        if global_reconciled_xml.is_file() and global_rest_report.get("pitched_event_signature_preserved"):
                                            source_for_render = global_reconciled_xml
                                        st.write("**Unified OMR Rest Reconciliation – một pass cho toàn bài và ô partial đã chọn**")
                                        st.json(global_rest_report)
                                        removed = global_rest_report.get("summary", {}).get("unsupported_boundary_rests_removed", 0)
                                        partial_removed = global_rest_report.get("summary", {}).get("explicit_partial_boundary_rests_removed", 0)
                                        if removed:
                                            st.info(
                                                f"Đã loại {removed} rest đệm biên không có bằng chứng OMR "
                                                f"({partial_removed} rest thuộc ô partial được cho phép). "
                                                "Không tạo nốt hoặc rest thay thế; rest nội bộ và rest ẩn được giữ nguyên."
                                            )
                                        if global_rest_report.get("status") != "PASS":
                                            st.warning(
                                                "Có rest không đủ bằng chứng để tự xử lý. Rest đó được giữ nguyên và PDF chỉ là preview."
                                            )
                                    except Exception as global_rest_exc:
                                        global_rest_report = {
                                            "engine": "ScoreFlow Global OMR Rest Provenance Reconciliation",
                                            "status": "REVIEW",
                                            "error": f"{type(global_rest_exc).__name__}: {global_rest_exc}",
                                        }
                                        st.warning(
                                            f"Đối chiếu rest toàn bài chưa hoàn tất: "
                                            f"{type(global_rest_exc).__name__}: {global_rest_exc}"
                                        )

                                st.write("**Lyrics OCR / Note Alignment**")
                                st.json({
                                    "status": lyrics_report.get("status"),
                                    "title": lyrics_report.get("title"),
                                    "composer": lyrics_report.get("composer"),
                                    "lyric_words_detected": lyrics_report.get("lyric_words_detected"),
                                    "lyric_words_inserted": lyrics_report.get("lyric_words_inserted"),
                                    "alignment_ratio": lyrics_report.get("alignment_ratio"),
                                    "melisma_extenders_added": lyrics_report.get("melisma_extenders_added"),
                                    "sections": lyrics_report.get("sections"),
                                    "unresolved_words": lyrics_report.get("unresolved_words"),
                                    "error": lyrics_report.get("error"),
                                })
                                if lyrics_report.get("status") != "PASS":
                                    st.warning(
                                        "Lyrics OCR/Alignment còn vị trí cần soát. Chỉ những âm tiết căn được vào note mới được ghi vào MusicXML; "
                                        "không tự sinh lời cho phần chưa chắc chắn."
                                    )
                                # The fourth OCR row is the chorus in this workflow. Normalize
                                # its MusicXML lyric number to row 1 only inside the declared
                                # chorus measure range, so it starts at the top lyric lane.
                                chorus_sections = [
                                    section for section in (lyrics_report or {}).get("sections", [])
                                    if str(section.get("section_id", "")).casefold() == "chorus"
                                ]
                                if chorus_sections and source_for_render is not None and source_for_render.is_file():
                                    normalized_sections_xml = work / f"{output_stem}.section_lyrics.musicxml"
                                    try:
                                        section_number_report = normalize_section_lyric_numbers(
                                            source_for_render,
                                            normalized_sections_xml,
                                            (lyrics_report or {}).get("sections", []),
                                            section_id="chorus",
                                            display_lyric_number="1",
                                        )
                                        if section_number_report.get("status") == "PASS" and normalized_sections_xml.is_file():
                                            source_for_render = normalized_sections_xml
                                            for section in (lyrics_report or {}).get("sections", []):
                                                if str(section.get("section_id", "")).casefold() == "chorus":
                                                    section["source_lyric_number"] = section.get("lyric_number", 4)
                                                    section["lyric_number"] = 1
                                                    section["display_lyric_number"] = 1
                                            lyrics_report["section_number_normalization"] = section_number_report
                                            st.write("**Section-aware Lyrics Layout**")
                                            st.json(section_number_report)
                                        else:
                                            section_number_report = {
                                                "engine": "ScoreFlow Section-aware Lyrics Layout",
                                                "status": "REVIEW",
                                                "reason": "Chorus lyric rows could not be safely normalized.",
                                            }
                                            lyrics_report["section_number_normalization"] = section_number_report
                                            st.warning("Không thể đưa điệp khúc về dòng lời đầu tiên một cách an toàn.")
                                    except Exception as section_exc:
                                        section_number_report = {
                                            "engine": "ScoreFlow Section-aware Lyrics Layout",
                                            "status": "REVIEW",
                                            "error": f"{type(section_exc).__name__}: {section_exc}",
                                        }
                                        lyrics_report["section_number_normalization"] = section_number_report
                                        st.warning(
                                            "Chuẩn hóa dòng lời điệp khúc chưa hoàn tất: "
                                            f"{type(section_exc).__name__}: {section_exc}"
                                        )

                            except Exception as lyric_exc:
                                lyrics_report = {
                                    "engine": "ScoreFlow Vietnamese Lyrics OCR",
                                    "status": "REVIEW",
                                    "error": f"{type(lyric_exc).__name__}: {lyric_exc}",
                                    "lyric_words_inserted": 0,
                                    "allowed_incomplete_measures": [],
                                    "sections": [],
                                }
                                source_for_render = musicxml_out
                                st.warning(f"Lyrics OCR chưa hoàn tất: {type(lyric_exc).__name__}: {lyric_exc}")

                            # Keep non-lyric metadata in MusicXML identification/miscellaneous
                            # fields. Do not place titles, links or credits on lyric syllables.
                            if source_metadata_report:
                                try:
                                    metadata_musicxml = work / f"{output_stem}.metadata.musicxml"
                                    source_metadata_apply_report = apply_source_metadata_to_musicxml(
                                        source_for_render,
                                        metadata_musicxml,
                                        source_metadata_report,
                                    )
                                    source_for_render = metadata_musicxml
                                    source_metadata_json.write_text(
                                        json.dumps(source_metadata_report, ensure_ascii=False, indent=2),
                                        encoding="utf-8",
                                    )
                                    process_log.append(
                                        "[METADATA] "
                                        f"title={source_metadata_report.get('title') or 'NOT_PROVIDED'} · "
                                        f"composer={source_metadata_report.get('composer') or 'NOT_PROVIDED'} · "
                                        f"resolution={(source_metadata_apply_report or {}).get('title_resolution', {}).get('status', 'UNKNOWN')}"
                                    )
                                except Exception as metadata_apply_exc:
                                    st.warning(
                                        "Không gắn được metadata vào MusicXML: "
                                        f"{type(metadata_apply_exc).__name__}: {metadata_apply_exc}"
                                    )

                            chords_musicxml = work / f"{output_stem}.chords.musicxml"
                            chords_json = work / f"{output_stem}.chord_ocr.json"
                            try:
                                with st.spinner("Đang OCR hợp âm trên vùng phía trên từng khuông và gắn vào MusicXML..."):
                                    chords_report = recover_chords_from_source(
                                        lyric_sources,
                                        omr_json,
                                        source_for_render,
                                        chords_musicxml,
                                        chords_json,
                                        selected_pdf_pages=source_preprocess_report.get("lyric_source_pdf_pages"),
                                        language="vie+eng",
                                        dpi=300,
                                    )
                                if chords_musicxml.is_file():
                                    source_for_render = chords_musicxml
                                st.write("**Chord OCR / Harmony Reconstruction**")
                                st.json({
                                    "status": chords_report.get("status"),
                                    "chords_detected": chords_report.get("chords_detected"),
                                    "chords_inserted": chords_report.get("chords_inserted"),
                                    "unresolved": chords_report.get("unresolved"),
                                    "error": chords_report.get("error"),
                                })
                                if chords_report.get("status") == "REVIEW":
                                    st.warning("Một số hợp âm chưa parse/map chắc chắn. Các mục này được giữ trong Chord OCR report và không tự suy diễn.")
                            except Exception as chord_exc:
                                chords_report = {
                                    "engine": "ScoreFlow Chord OCR",
                                    "status": "REVIEW",
                                    "error": f"{type(chord_exc).__name__}: {chord_exc}",
                                    "chords_detected": 0,
                                    "chords_inserted": 0,
                                    "unresolved": [],
                                }
                                st.warning(f"Chord OCR chưa hoàn tất: {type(chord_exc).__name__}: {chord_exc}")

                            # Explicit manual merges are opt-in. The function is deliberately
                            # incapable of inserting a note or rest and records an event hash.
                            if manual_merge_pairs and source_for_render is not None:
                                manual_merge_xml = work / f"{output_stem}.manual_merge.musicxml"
                                try:
                                    lyric_sections = (lyrics_report or {}).get("sections", [])
                                    detected_section_starts = [
                                        item.get("start_measure") for item in lyric_sections
                                        if item.get("start_measure") is not None
                                    ]
                                    manual_merge_report = apply_manual_measure_merges(
                                        source_for_render,
                                        manual_merge_xml,
                                        manual_merge_pairs,
                                        section_start_measures=list(section_start_measures) + detected_section_starts,
                                        allowed_partial_measures=allowed_partial_measures,
                                    )
                                    st.write("**Manual Measure Merge – ghép fragment do người dùng chọn**")
                                    st.json(manual_merge_report)
                                    if manual_merge_report.get("summary", {}).get("merged", 0) > 0 and manual_merge_report.get("music_event_hash_preserved"):
                                        source_for_render = manual_merge_xml
                                        st.success("Đã ghép đúng các cặp được chọn; không thêm/xóa nốt hoặc nốt lặng.")
                                    elif manual_merge_report.get("summary", {}).get("rejected", 0):
                                        st.warning("Có cặp không đủ điều kiện ghép; ScoreFlow giữ nguyên các ô đó.")
                                except Exception as merge_exc:
                                    manual_merge_report = {
                                        "engine": "ScoreFlow Manual Measure Merge",
                                        "status": "REVIEW",
                                        "error": f"{type(merge_exc).__name__}: {merge_exc}",
                                    }
                                    st.warning(f"Ghép ô thủ công chưa hoàn tất: {type(merge_exc).__name__}: {merge_exc}")

                            st.success("OMR hoàn tất – đã tạo MusicXML; Source Analyzer, Metadata OCR, Lyrics OCR, Chord OCR và Layout Preservation đã chạy.")
                            st.json({k: omr_report.get(k) for k in [
                                "engine", "engine_version", "pages", "measures", "events",
                                "lyric_elements", "lyric_text_count", "lyrics_detected",
                                "timing_review_count", "clef_inferred_count", "duration_fallback_count", "warning_count",
                                "source_meter_override", "source_key_fifths", "source_staff_systems",
                            ]})
                            if omr_report.get("timing_review_measures") or omr_report.get("warnings") or omr_report.get("clef_inferred_count") or omr_report.get("duration_fallback_count"):
                                st.warning("Score Reader phát hiện các vị trí cần soát lại. Đừng xem MusicXML OMR là bản cuối khi chưa đối chiếu source.")
                                with st.expander("Chi tiết OMR cần review", expanded=True):
                                    st.json({k: omr_report.get(k) for k in [
                                        "timing_review_measures", "warnings", "review_note"
                                    ]})
                        except Exception as exc:
                            st.error(f"Source preprocessing / OMR thất bại: {type(exc).__name__}: {exc}")
                            source_for_render = None

                    # Normalize chord display for every input type. PDF/image runs
                    # have already passed through Chord OCR; uploaded MusicXML must
                    # receive the same Unicode-safe display treatment before layout.
                    if source_for_render is not None:
                        chord_display_xml = work / f"{output_stem}.unicode_chords.musicxml"
                        try:
                            chord_display_report = normalize_musicxml_chord_display(
                                source_for_render,
                                chord_display_xml,
                            )
                            if chord_display_xml.is_file():
                                source_for_render = chord_display_xml
                            st.write("**Unicode Chord Display – Harmony / Text Reconciliation**")
                            st.json(chord_display_report)
                        except Exception as chord_display_exc:
                            chord_display_report = {
                                "engine": "ScoreFlow Unicode Chord Display",
                                "status": "REVIEW",
                                "error": f"{type(chord_display_exc).__name__}: {chord_display_exc}",
                            }
                            st.warning(
                                "Chuẩn hóa cách hiển thị hợp âm chưa hoàn tất: "
                                f"{type(chord_display_exc).__name__}: {chord_display_exc}"
                            )

                    # Layout and typography are a shared post-OMR stage. Uploaded
                    # MusicXML must not bypass the user's layout/font settings.
                    if source_for_render is not None:
                        target_systems_per_page = _target_systems_per_page(
                            profile, presentation_mode, systems
                        )
                        # One physical unit across UI, optimizer and PDF: this value
                        # is the actual lyric size in the resulting PDF, measured in pt.
                        base_lyric_size = (
                            {
                                "balanced": 32.95,
                                "arranger": 29.5,
                                "projection": 36.75,
                            }[presentation_mode]
                            if profile == "2027"
                            else {
                                "balanced": 14.0,
                                "arranger": 12.5,
                                "projection": 16.0,
                            }[presentation_mode]
                        )
                        target_lyric_size = round(base_lyric_size, 2)
                        try:
                            required_lyric_text = " ".join(_musicxml_lyric_texts(source_for_render))
                            resolved_lyric_font_path = _discover_text_font_file(
                                lyric_font_source_family,
                                lyric_font.strip() or None,
                                required_text=required_lyric_text,
                            )
                            font_resolution_status = "PASS"
                            st.caption(f"Unicode lyric font: {resolved_lyric_font_path.name}")
                        except Exception as font_exc:
                            resolved_lyric_font_path = None
                            font_resolution_status = "REVIEW"
                            st.warning(
                                "Không phân giải được font Unicode cho lời ca: "
                                f"{type(font_exc).__name__}: {font_exc}"
                            )

                        if profile == "2026":
                            target_page_width_mm, target_page_height_mm, target_margin_mm = 210.0, 297.0, 10.0
                        else:
                            target_page_width_mm, target_page_height_mm, target_margin_mm = 406.4, 228.6, 6.35
                        optimized_xml = work / f"{output_stem}.unified_layout.musicxml"
                        try:
                            with st.spinner("Đang chạy Unified Layout: V1 phrase flow + V2 full content geometry..."):
                                spacing_report = apply_unified_score_layout(
                                    source_for_render,
                                    optimized_xml,
                                    omr_json_path=str(omr_json) if (not is_musicxml and omr_json.is_file()) else None,
                                    page_width_mm=target_page_width_mm,
                                    page_height_mm=target_page_height_mm,
                                    margin_mm=target_margin_mm,
                                    systems_per_page=target_systems_per_page,
                                    lyric_font_size_pt=target_lyric_size,
                                    lyric_font_family=lyric_font_source_family,
                                    lyric_font_path=str(resolved_lyric_font_path) if resolved_lyric_font_path else None,
                                    auto_fit_lyric_size=(profile == "2027"),
                                    minimum_lyric_font_size_pt=(base_lyric_size * 0.85),
                                    preserve_source_breaks=True,
                                    engraving_style="encore_vocal",
                                    automation_mode="automatic",
                                )
                            layout_preserve_report = spacing_report.get("source_layout_report")
                            inserted_lyric_words = int((lyrics_report or {}).get("lyric_words_inserted", 0) or 0)
                            planned_systems = spacing_report.get("system_distance_mm_by_system", []) or []
                            planned_verse_rows = max(
                                (int(item.get("lyric_verse_rows", 0) or 0) for item in planned_systems),
                                default=0,
                            )
                            positioned_lyrics = spacing_report.get("lyric_vertical_positioning", []) or []
                            if inserted_lyric_words > 0 and (planned_verse_rows == 0 or not positioned_lyrics):
                                spacing_report["status"] = "REVIEW"
                                spacing_report["lyric_geometry_status"] = "MISSING"
                                spacing_report["lyric_geometry_error"] = (
                                    "Lyrics OCR inserted words, but unified layout did not create per-system "
                                    "lyric rows and vertical positions."
                                )
                            else:
                                spacing_report["lyric_geometry_status"] = (
                                    "PASS" if inserted_lyric_words > 0 and planned_verse_rows > 0
                                    else "NOT_APPLICABLE"
                                )

                            if optimized_xml.is_file() and spacing_report.get("status") == "PASS":
                                source_for_render = optimized_xml
                                target_lyric_size = float(
                                    spacing_report.get("lyric_font_size_pt", target_lyric_size)
                                )
                            st.write("**Unified V1/V2 Layout – one layout authority**")
                            st.json({
                                "status": spacing_report.get("status"),
                                "layout_authority": spacing_report.get("layout_authority"),
                                "source_layout_status": spacing_report.get("source_layout_status"),
                                "source_layout_fallback_reason": spacing_report.get("source_layout_fallback_reason"),
                                "system_starts_1based": spacing_report.get("system_starts_1based"),
                                "measures_per_system": spacing_report.get("measures_per_system"),
                                "systems_per_page_actual": spacing_report.get("systems_per_page_actual"),
                                "lyric_font_family": lyric_font_source_family,
                                "lyric_font_size_pt": spacing_report.get("lyric_font_size_pt"),
                                "lyric_scale_percent": spacing_report.get("lyric_scale_percent"),
                                "phrase_aware_break_count": len(spacing_report.get("system_break_rationales", [])),
                                "lyric_rows_max": planned_verse_rows,
                                "vertical_spacing_mode": spacing_report.get("vertical_spacing_mode"),
                                "music_content_changed": spacing_report.get("music_content_changed"),
                            })
                            if spacing_report.get("status") != "PASS":
                                st.warning("Unified Layout chưa PASS; PDF preview không đủ điều kiện phát hành.")
                        except Exception as layout_exc:
                            spacing_report = {
                                "engine": "ScoreFlow Unified V1/V2 Layout Controller",
                                "status": "REVIEW",
                                "error": f"{type(layout_exc).__name__}: {layout_exc}",
                                "music_content_changed": False,
                            }
                            layout_preserve_report = None
                            st.warning(
                                f"Unified Layout chưa hoàn tất: {type(layout_exc).__name__}: {layout_exc}"
                            )

                    theory_report = None
                    if source_for_render is not None and source_for_render.is_file():
                        try:
                            theory_report = analyze_musicxml_theory(source_for_render)
                            st.write("**Music Theory & Engraving Preflight – Clef / Key / Meter / Beaming / Repeat theo từng khuông**")
                            st.json(theory_report)
                        except Exception as theory_exc:
                            theory_report = {
                                "status": "REVIEW",
                                "error": f"{type(theory_exc).__name__}: {theory_exc}",
                            }
                            st.warning(f"Music theory preflight chưa hoàn tất: {type(theory_exc).__name__}: {theory_exc}")

                    qa_report = None
                    qa_json = work / f"{output_stem}.musicxml_qa.json"
                    if source_for_render is not None:
                        qa_xml = work / f"{output_stem}.qa.musicxml"
                        try:
                            with st.spinner("ScoreFlow đang kiểm tra MusicXML (schema, duration, tie, tuplet)..."):
                                lyrics_boundaries_trusted = bool(
                                    lyrics_report and lyrics_report.get("status") == "PASS"
                                    and not lyrics_report.get("unresolved_words")
                                )
                                detected_partial = (
                                    lyrics_report.get("allowed_incomplete_measures", [])
                                    if lyrics_boundaries_trusted else []
                                )
                                detected_section_starts = [
                                    section.get("start_measure")
                                    for section in (lyrics_report.get("sections", []) if lyrics_boundaries_trusted else [])
                                    if section.get("start_measure") is not None
                                ]
                                qa_allowed_partial = sorted(
                                    {str(value) for value in allowed_partial_measures}
                                    | {str(value) for value in detected_partial},
                                    key=lambda value: int(value),
                                )
                                qa_section_starts = sorted(
                                    {str(value) for value in section_start_measures}
                                    | {str(value) for value in detected_section_starts},
                                    key=lambda value: int(value),
                                )
                                qa_report = validate_and_repair_musicxml(
                                    source_for_render,
                                    qa_xml,
                                    qa_json,
                                    allowed_partial_measures=qa_allowed_partial,
                                    section_start_measures=qa_section_starts,
                                    auto_merge_split_measures=(auto_merge_split_measures and not bool(manual_merge_pairs)),
                                    omr_json_path=str(omr_json) if not is_musicxml and omr_json.is_file() else None,
                                    # Preserve the attributes already stored in uploaded MusicXML/MXL.
                                    time_signature_override=source_meter if not is_musicxml else None,
                                    key_fifths_override=source_key_fifths if not is_musicxml else None,
                                )
                            source_for_render = qa_xml
                            summary = qa_report.get("summary", {})
                            if qa_report.get("timing_analysis"):
                                st.info(
                                    f"Timing QA: {len(qa_report['timing_analysis'].get('partial_measures', []))} ô partial có chủ ý · "
                                    f"{len(qa_report['timing_analysis'].get('split_measure_merges', []))} cặp đã ghép an toàn · "
                                    "0 nốt lặng được tự chèn."
                                )
                            counts = qa_report.get("counts", {})
                            if qa_report.get("status") == "PASS":
                                st.success(
                                    f"MusicXML QA: PASS · {summary.get('parts', 0)} part · "
                                    f"{summary.get('measures', 0)} measures · "
                                    f"{summary.get('safe_repairs', 0)} safe repairs."
                                )
                            else:
                                st.warning(
                                    f"MusicXML QA cần review: {counts.get('errors', 0)} lỗi, "
                                    f"{counts.get('warnings', 0)} cảnh báo, "
                                    f"{summary.get('unrepresentable_missing_type', 0)} duration không thể suy ra an toàn."
                                )
                            with st.expander("Chi tiết MusicXML QA", expanded=qa_report.get("status") != "PASS"):
                                st.json({
                                    "summary": summary,
                                    "schema_validation": qa_report.get("schema_validation"),
                                    "independent_parsers": qa_report.get("independent_parsers"),
                                    "counts": counts,
                                    "repairs": qa_report.get("repairs"),
                                    "warnings": qa_report.get("warnings"),
                                    "timing_analysis": qa_report.get("timing_analysis"),
                                })
                        except Exception as exc:
                            st.warning(
                                f"MusicXML QA không hoàn tất ({type(exc).__name__}: {exc}). "
                                "ScoreFlow giữ nguyên MusicXML nguồn và tiếp tục render; hãy review thủ công."
                            )
                            qa_report = None

                        direct_verovio = bool(
                            renderer in {"auto", "verovio"}
                            and VEROVIO_STATUS.get("available")
                            and DIRECT_VEROVIO_RENDERER.is_file()
                        )
                        if direct_verovio:
                            # The direct renderer consumes optimized MusicXML, sets
                            # breaks=encoded, and exports a copy normalized to the exact
                            # canonical Unicode font family used by the PDF.
                            if spacing_report is not None:
                                layout_json.write_text(
                                    json.dumps(spacing_report, ensure_ascii=False, indent=2),
                                    encoding="utf-8",
                                )
                            elif layout_preserve_report is not None:
                                layout_json.write_text(
                                    json.dumps(layout_preserve_report, ensure_ascii=False, indent=2),
                                    encoding="utf-8",
                                )
                            elif typography_report is not None:
                                layout_json.write_text(
                                    json.dumps(typography_report, ensure_ascii=False, indent=2),
                                    encoding="utf-8",
                                )
                            page_width_mm = 210.0 if profile == "2026" else 406.4
                            page_height_mm = 297.0 if profile == "2026" else 228.6
                            margin_mm = 10.0 if profile == "2026" else 6.35
                            cmd = [
                                sys.executable, str(DIRECT_VEROVIO_RENDERER), str(source_for_render),
                                "--out", str(out_pdf), "--report", str(render_json),
                                "--page-width-mm", str(page_width_mm),
                                "--page-height-mm", str(page_height_mm),
                                "--margin-mm", str(margin_mm),
                                "--systems-per-page", str(target_systems_per_page),
                                "--text-font-family", lyric_font_source_family,
                                "--normalized-musicxml-out", str(musicxml_out),
                                "--lyric-font-size-pt", str(target_lyric_size),
                            ]
                            if resolved_lyric_font_path is not None:
                                cmd += ["--text-font-file", str(resolved_lyric_font_path)]
                        else:
                            cmd = [
                                sys.executable, str(ENGINE), str(source_for_render),
                                "--out", str(out_pdf), "--profile", profile, "--renderer", renderer,
                                "--musicxml-out", str(musicxml_out), "--layout-json", str(layout_json),
                                "--render-report", str(render_json),
                            ]
                        if not direct_verovio and resolved_lyric_font_path is not None and renderer in {"auto", "verovio", "python"}:
                            cmd += ["--lyric-font-file", str(resolved_lyric_font_path)]
                        if not direct_verovio and music_font.strip() and renderer == "python":
                            cmd += ["--music-font-file", music_font.strip()]
                        if not direct_verovio and profile == "standard":
                            cmd += ["--systems-per-page", str(systems)]

                        with st.spinner("Đang kiểm tra MusicXML và dựng PDF..."):
                            try:
                                proc = subprocess.run(
                                    cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900
                                )
                            except subprocess.TimeoutExpired:
                                st.error("Quá thời gian xử lý (15 phút). Hãy thử file ít trang hơn hoặc chạy trên máy local.")
                                proc = None

                        if proc is not None:
                            log_text = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
                            if log_text:
                                with st.expander("Process log", expanded=proc.returncode != 0):
                                    st.text(log_text[-20000:])
                            if proc.returncode != 0:
                                st.error("Engraving thất bại. Xem Process log để biết nguyên nhân.")
                            elif not out_pdf.is_file() or out_pdf.stat().st_size < 1000:
                                st.error("Pipeline trả về thành công nhưng không tìm thấy PDF hợp lệ.")
                            else:
                                # Independent visual QA scans the rendered PDF itself, not only
                                # the renderer's SVG/layout report.
                                pdf_visual_report = None
                                if spacing_report and spacing_report.get("status") == "PASS":
                                    expected_system_count = spacing_report.get("system_count")
                                    expected_distribution = spacing_report.get("systems_per_page_actual")
                                elif layout_preserve_report and layout_preserve_report.get("status") == "PASS":
                                    expected_system_count = layout_preserve_report.get("source_system_count")
                                    page_count = max(1, (expected_system_count + target_systems_per_page - 1) // target_systems_per_page)
                                    base = expected_system_count // page_count
                                    extra = expected_system_count % page_count
                                    expected_distribution = [base + (1 if index < extra else 0) for index in range(page_count)]
                                elif source_system_count is not None:
                                    expected_system_count = source_system_count
                                    page_count = max(1, (source_system_count + target_systems_per_page - 1) // target_systems_per_page)
                                    base = source_system_count // page_count
                                    extra = source_system_count % page_count
                                    expected_distribution = [base + (1 if index < extra else 0) for index in range(page_count)]
                                else:
                                    expected_system_count = None
                                    expected_distribution = None
                                # Always inspect the actual PDF, even for MusicXML-only
                                # inputs. Missing source-system inventory suppresses only
                                # the comparison, never text/page geometry QA.
                                lyric_word_sequences = musicxml_lyric_word_sequences(source_for_render)
                                # Keep the MusicXML syllable inventory stable;
                                # completed words are added inside PDF QA's classifier.
                                lyric_inventory = _musicxml_lyric_texts(source_for_render)
                                pdf_visual_report = inspect_pdf_layout(
                                    out_pdf,
                                    expected_system_count=expected_system_count,
                                    expected_systems_per_page=expected_distribution,
                                    lyric_tokens=lyric_inventory,
                                    lyric_word_sequences=lyric_word_sequences,
                                    chord_tokens=musicxml_chord_tokens(source_for_render),
                                    expected_page_size_mm=TARGET_PAGE_SIZE_MM,
                                )
                                st.write("**PDF Visual QA – kiểm tra từ trang PDF thật**")
                                st.json({
                                    "status": pdf_visual_report.get("status"),
                                    "expected_system_count": pdf_visual_report.get("expected_system_count"),
                                    "actual_system_count": pdf_visual_report.get("actual_system_count"),
                                    "expected_systems_per_page": pdf_visual_report.get("expected_systems_per_page"),
                                    "actual_systems_per_page": pdf_visual_report.get("actual_systems_per_page"),
                                    "lyric_tokens_checked": sum(
                                        page.get("text_geometry", {}).get("lyric_tokens_checked", 0)
                                        for page in pdf_visual_report.get("page_details", [])
                                    ),
                                    "warnings": pdf_visual_report.get("warnings"),
                                    "lyric_chord_clearance_issue_count": pdf_visual_report.get("lyric_chord_clearance_issue_count"),
                                    "text_geometry_status": pdf_visual_report.get("text_geometry_status"),
                                    "page_edge_clearance_issue_count": pdf_visual_report.get("page_edge_clearance_issue_count"),
                                    "fused_lyric_word_count": pdf_visual_report.get("fused_lyric_word_count"),
                                    "minimum_page_edge_clearance_pt": pdf_visual_report.get("minimum_page_edge_clearance_pt"),
                                })
                                pdf_visual_json = work / f"{output_stem}.pdf_visual_qa.json"
                                pdf_visual_json.write_text(
                                    json.dumps(pdf_visual_report, ensure_ascii=False, indent=2),
                                    encoding="utf-8",
                                )

                                report_data = {}
                                if render_json.is_file():
                                    try:
                                        report_data = json.loads(render_json.read_text(encoding="utf-8"))
                                    except Exception:
                                        report_data = {}

                                release_blockers = []
                                if pdf_visual_report.get("page_size_mismatches"):
                                    release_blockers.append("PDF có trang sai khổ 16:9 (406,4 × 228,6 mm).")
                                if pdf_visual_report.get("underfilled_pages"):
                                    release_blockers.append("Có trang quá rỗng: các khuông đang tập trung vào một vùng nhỏ của trang.")
                                if pdf_visual_report.get("page_edge_clearance_issue_count", 0):
                                    release_blockers.append("Lời ca/hợp âm nằm sát mép trang, không đạt lề an toàn 6,35 mm.")
                                if pdf_visual_report.get("fused_lyric_word_count", 0):
                                    release_blockers.append("Có từ lời ca bị dính liền trong PDF; cần khôi phục khoảng cách giữa các từ.")
                                if theory_report is None or theory_report.get("status") != "PASS":
                                    release_blockers.append("Music Theory Preflight chưa xác nhận được clef/key/meter cho các khuông.")
                                if pdf_visual_report.get("lyric_chord_clearance_issue_count", 0):
                                    release_blockers.append("Lời ca và hợp âm trên cùng trang chưa đạt khoảng cách an toàn, trong cùng hệ hoặc giữa các hệ.")
                                if pdf_visual_report.get("staff_lyric_clearance_issue_count", 0):
                                    release_blockers.append("Lời ca còn quá gần hoặc chạm khuông nhạc/nốt nhạc.")
                                if pdf_visual_report.get("tight_word_gap_count", 0):
                                    release_blockers.append("Khoảng cách giữa các từ lời ca chưa đạt tối thiểu 3 mm.")
                                if report_data.get("status") != "PASS":
                                    release_blockers.append("Renderer chưa PASS.")
                                if direct_verovio:
                                    if report_data.get("musicxml_counts_preserved") is not True:
                                        release_blockers.append("Renderer chưa chứng minh bảo toàn số lượng sự kiện MusicXML.")
                                    content_verification = report_data.get("pdf_content_verification") or {}
                                    if content_verification.get("status") != "PASS" or content_verification.get("svg_lyrics_complete") is not True:
                                        release_blockers.append("Đối chiếu nội dung lời ca giữa MusicXML và SVG chưa PASS.")
                                elif report_data.get("music_content_hash_preserved") is False:
                                    release_blockers.append("Renderer fallback báo nội dung âm nhạc đã thay đổi.")
                                if section_number_report is not None and section_number_report.get("status") != "PASS":
                                    release_blockers.append("Section-aware Lyrics Layout chưa PASS.")
                                if not is_musicxml:
                                    if source_meter is None:
                                        release_blockers.append(
                                            "Chưa xác nhận nhịp nguồn; Score Reader 0.2.5 mặc định 4/4."
                                        )
                                    if source_key_fifths is None:
                                        release_blockers.append(
                                            "Chưa xác nhận hóa biểu nguồn; Score Reader 0.2.5 mặc định 0 dấu."
                                        )
                                    if not lyrics_report or int(lyrics_report.get("lyric_words_inserted", 0)) == 0:
                                        release_blockers.append("Chưa khôi phục được lời ca từ source.")
                                    elif lyrics_report.get("status") != "PASS":
                                        release_blockers.append("Lyrics OCR/Alignment còn từ hoặc dòng cần review.")
                                if chords_report is not None and chords_report.get("status") != "PASS":
                                    release_blockers.append("Chord OCR còn hợp âm chưa xác minh hoặc chưa gắn được.")
                                if chord_display_report is not None and chord_display_report.get("status") != "PASS":
                                    release_blockers.append("Unicode Chord Display chưa PASS.")
                                if font_resolution_status != "PASS":
                                    release_blockers.append("Không xác nhận được cùng một file font Unicode cho optimizer và renderer.")
                                if direct_verovio:
                                    if report_data.get("all_pages_match_target_size") is not True:
                                        release_blockers.append("PDF vector chưa xác nhận đúng kích thước trang vật lý theo profile.")
                                    if report_data.get("text_font_family_alias") != lyric_font_source_family:
                                        release_blockers.append("Renderer chưa xác nhận đúng font Unicode đã cấu hình.")
                                    if not report_data.get("registered_font_family"):
                                        release_blockers.append("Font Unicode chưa được đăng ký trong Verovio.")
                                if qa_report is None or qa_report.get("status") != "PASS":
                                    release_blockers.append("MusicXML QA chưa PASS.")
                                if global_rest_report is not None and global_rest_report.get("status") != "PASS":
                                    release_blockers.append("Global OMR Rest Provenance Reconciliation chưa PASS.")
                                if spacing_report is not None and spacing_report.get("status") != "PASS":
                                    release_blockers.append("Content-Aware Spacing Optimizer chưa PASS.")
                                if spacing_report is not None and layout_strategy == "unified" and spacing_report.get("status") == "PASS" and not direct_verovio:
                                    release_blockers.append("PDF chưa dùng Direct Verovio breaks=encoded; renderer fallback có thể tự bố trí lại hệ/trang.")
                                if manual_merge_report is not None and manual_merge_report.get("status") != "PASS":
                                    release_blockers.append("Manual Measure Merge còn cặp cần review.")
                                if pdf_visual_report is None or pdf_visual_report.get("status") != "PASS":
                                    release_blockers.append("PDF Visual QA chưa PASS; không chấp nhận bỏ qua kiểm tra trang.")
                                elif pdf_visual_report.get("text_geometry_status") not in {"PASS", None}:
                                    release_blockers.append("PDF text geometry còn va chạm/khoảng cách chữ cần review.")
                                if not is_musicxml and (
                                    source_metadata_apply_report is None
                                    or not source_metadata_apply_report.get("title")
                                ):
                                    release_blockers.append(
                                        "Tên bài chưa được xác minh từ metadata nguồn/header; placeholder đã được loại khỏi MusicXML."
                                    )
                                if release_blockers:
                                    st.warning(
                                        "Đã tạo PDF preview, nhưng CHƯA ĐỦ ĐIỀU KIỆN phát hành chính thức:\n- "
                                        + "\n- ".join(release_blockers)
                                    )
                                else:
                                    st.success("PDF preview đã vượt qua các kiểm tra tự động; vẫn cần người dùng soát bản nhạc với source.")

                                if report_data:
                                    st.json({k: report_data.get(k) for k in [
                                        "renderer", "verovio_version", "pages", "systems", "systems_per_page",
                                        "noteheads", "lyrics", "all_pages_match_target_size", "music_content_hash_preserved", "warnings",
                                    ] if k in report_data})
                                # Save bytes before TemporaryDirectory is removed. The download
                                # panel below is rendered on every rerun from Session State.
                                download_files = []
                                _store_download(download_files, "⬇️ Tải PDF", out_pdf, "application/pdf")
                                final_musicxml_path = musicxml_out if musicxml_out.is_file() else (qa_xml if qa_report is not None and qa_xml.is_file() else source_for_render)
                                _store_download(
                                    download_files,
                                    "Tải MusicXML đã QA",
                                    final_musicxml_path,
                                    "application/vnd.recordare.musicxml+xml",
                                )
                                if musicxml_out.is_file() and final_musicxml_path != musicxml_out:
                                    _store_download(
                                        download_files,
                                        "Tải MusicXML OMR gốc",
                                        musicxml_out,
                                        "application/vnd.recordare.musicxml+xml",
                                    )
                                if not is_musicxml:
                                    _store_download(
                                        download_files,
                                        "Tải OMR recognition JSON",
                                        omr_json,
                                        "application/json",
                                    )
                                if omr_report:
                                    omr_report_path = work / f"{output_stem}.omr_report.json"
                                    omr_report_path.write_text(
                                        json.dumps(omr_report, ensure_ascii=False, indent=2),
                                        encoding="utf-8",
                                    )
                                    _store_download(
                                        download_files,
                                        "Tải OMR report",
                                        omr_report_path,
                                        "application/json",
                                    )
                                _store_download(
                                    download_files,
                                    "Tải Layout report",
                                    layout_json,
                                    "application/json",
                                )
                                _store_download(
                                    download_files,
                                    "Tải Render report",
                                    render_json,
                                    "application/json",
                                )
                                _store_download(
                                    download_files,
                                    "Tải MusicXML QA report",
                                    qa_json,
                                    "application/json",
                                )
                                if chords_report is not None and chords_json.is_file():
                                    _store_download(
                                        download_files,
                                        "Tải Chord OCR report",
                                        chords_json,
                                        "application/json",
                                    )
                                if chord_display_report is not None:
                                    chord_display_json = work / f"{output_stem}.unicode_chords.json"
                                    chord_display_json.write_text(
                                        json.dumps(chord_display_report, ensure_ascii=False, indent=2),
                                        encoding="utf-8",
                                    )
                                    _store_download(
                                        download_files,
                                        "Tải Unicode Chord Display report",
                                        chord_display_json,
                                        "application/json",
                                    )
                                if manual_merge_report is not None:
                                    manual_merge_json = work / f"{output_stem}.manual_merge.json"
                                    manual_merge_json.write_text(json.dumps(manual_merge_report, ensure_ascii=False, indent=2), encoding="utf-8")
                                    _store_download(download_files, "Tải Manual Measure Merge report", manual_merge_json, "application/json")
                                if typography_report is not None:
                                    typography_json = work / f"{output_stem}.typography_profile.json"
                                    typography_json.write_text(
                                        json.dumps(typography_report, ensure_ascii=False, indent=2),
                                        encoding="utf-8",
                                    )
                                    _store_download(
                                        download_files,
                                        "Tải Unicode Typography Profile report",
                                        typography_json,
                                        "application/json",
                                    )
                                if spacing_report is not None:
                                    spacing_json = work / f"{output_stem}.spacing_optimizer.json"
                                    spacing_json.write_text(json.dumps(spacing_report, ensure_ascii=False, indent=2), encoding="utf-8")
                                    _store_download(download_files, "Tải Content-Aware Spacing report", spacing_json, "application/json")
                                if layout_preserve_report is not None:
                                    layout_preserve_json = work / f"{output_stem}.layout_preserve.json"
                                    layout_preserve_json.write_text(
                                        json.dumps(layout_preserve_report, ensure_ascii=False, indent=2),
                                        encoding="utf-8",
                                    )
                                    _store_download(
                                        download_files,
                                        "Tải Source System Layout report",
                                        layout_preserve_json,
                                        "application/json",
                                    )
                                if global_rest_report is not None:
                                    global_rest_json = work / f"{output_stem}.global_rest_reconcile.json"
                                    global_rest_json.write_text(
                                        json.dumps(global_rest_report, ensure_ascii=False, indent=2),
                                        encoding="utf-8",
                                    )
                                    _store_download(
                                        download_files,
                                        "Tải Global OMR Rest Reconciliation report",
                                        global_rest_json,
                                        "application/json",
                                    )
                                if source_metadata_report:
                                    if not source_metadata_json.is_file():
                                        source_metadata_json.write_text(
                                            json.dumps(source_metadata_report, ensure_ascii=False, indent=2),
                                            encoding="utf-8",
                                        )
                                    _store_download(
                                        download_files,
                                        "Tải Source Metadata / Credits report",
                                        source_metadata_json,
                                        "application/json",
                                    )
                                if source_preprocess_report:
                                    source_preprocess_json = work / f"{output_stem}.source_preprocess.json"
                                    source_preprocess_json.write_text(
                                        json.dumps(source_preprocess_report, ensure_ascii=False, indent=2),
                                        encoding="utf-8",
                                    )
                                    _store_download(
                                        download_files,
                                        "Tải Source Analyzer report",
                                        source_preprocess_json,
                                        "application/json",
                                    )
                                if lyrics_report:
                                    lyrics_json = work / f"{output_stem}.lyrics_ocr.json"
                                    lyrics_json.write_text(
                                        json.dumps(lyrics_report, ensure_ascii=False, indent=2),
                                        encoding="utf-8",
                                    )
                                    _store_download(
                                        download_files,
                                        "Tải Lyrics OCR / Alignment report",
                                        lyrics_json,
                                        "application/json",
                                    )
                                _store_download(
                                    download_files,
                                    "Tải PDF Visual QA report",
                                    pdf_visual_json,
                                    "application/json",
                                )
                                package_manifest = _store_output_package(
                                    download_files,
                                    output_stem,
                                    quality_gates={
                                        "pdf_present": out_pdf.is_file(),
                                        "musicxml_qa_pass": bool(qa_report and qa_report.get("status") == "PASS"),
                                        "spacing_optimizer_pass": bool(spacing_report and spacing_report.get("status") == "PASS"),
                                        "render_report_pass": bool(report_data and report_data.get("status") == "PASS"),
                                        "pdf_visual_qa_pass": bool(pdf_visual_report and pdf_visual_report.get("status") == "PASS"),
                                        "release_blockers_clear": not release_blockers,
                                        "lyrics_ocr_pass": True if is_musicxml else bool(lyrics_report and lyrics_report.get("status") == "PASS"),
                                        "chord_ocr_pass": True if chords_report is None else chords_report.get("status") == "PASS",
                                        "rest_reconcile_pass": True if global_rest_report is None else global_rest_report.get("status") == "PASS",
                                    },
                                    blockers=release_blockers,
                                )
                                process_log.append(
                                    f"[PACKAGE] {package_manifest['status']} · "
                                    f"core={sum(package_manifest['required_artifacts_present'].values())}/4 · "
                                    f"diagnostics={len(package_manifest['artifacts'])}"
                                )
                                st.session_state[DOWNLOADS_KEY] = download_files
                                st.info(
                                    f"Đã lưu {len(download_files)} file đầu ra trong phiên làm việc hiện tại. "
                                    "Bạn có thể tải từng file mà không cần chạy OMR lại."
                                )

    except Exception as process_exc:
        process_log.append(f"[FATAL] {type(process_exc).__name__}: {process_exc}")
    if process_log_placeholder is not None and process_log:
        process_log_placeholder.text("\n".join(process_log)[-40000:])
    st.session_state[PROCESS_LOG_KEY] = process_log

stored_process_log = st.session_state.get(PROCESS_LOG_KEY, [])
if stored_process_log and process_log_placeholder is None:
    with st.expander("Process log", expanded=True):
        st.text("\n".join(stored_process_log)[-40000:])

saved_downloads = st.session_state.get(DOWNLOADS_KEY, [])
if saved_downloads:
    st.markdown("---")
    st.subheader("📦 File đầu ra đã tạo")
    total_download_bytes = sum(len(item["data"]) for item in saved_downloads)
    st.caption(
        f"{len(saved_downloads)} file · {total_download_bytes / (1024 * 1024):.1f} MB. "
        "File được giữ trong phiên hiện tại; refresh trang hoặc kết thúc phiên sẽ xóa bộ nhớ tạm."
    )
    for index, item in enumerate(saved_downloads):
        st.download_button(
            label=item["label"],
            data=item["data"],
            file_name=item["file_name"],
            mime=item["mime"],
            key=f"scoreflow_saved_download_{index}_{item['file_name']}",
            on_click="ignore",
            use_container_width=True,
        )
    if st.button("🗑️ Xóa các file đầu ra", key="scoreflow_clear_saved_downloads"):
        st.session_state[DOWNLOADS_KEY] = []
        st.rerun()

st.markdown("---")
st.markdown(
    "**ScoreFlow Cloud:** PDF/ảnh → Score Reader OMR → MusicXML → kiểm tra → tối ưu nốt/lời/hợp âm → Verovio → PDF vector. "
    "MusicXML/MXL được bỏ qua OMR. Luôn soát cao độ, trường độ, dấu hóa, slur/tie, nốt láy và lời ca trước khi phát hành."
)
