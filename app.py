"""ScoreFlow Streamlit entry point for the Python-native rebuild."""
from __future__ import annotations

from hashlib import sha256
import base64
from html import escape as html_escape
from io import BytesIO
import os
from fractions import Fraction
import json
import re
import shutil
import zipfile

import streamlit as st
from PIL import Image

from scoreflow.source import SourceAnalysisError, analyze_source
from scoreflow.recognition import (
    PaddleTextOCRConfig,
    PaddleTextRecognitionAgent,
    TextRecognitionAgentConfig,
    RecognitionStatus,
    TextRecognitionArtifact,
    TextRole,
    TextReviewDecision,
    apply_text_reviews,
    render_text_overlay,
    render_music_overlay,
    JSONMusicRecognitionEngine,
    HomrConfig,
    HomrExecutionError,
    HomrMusicRecognitionEngine,
    MusicEnginePayloadError,
    MusicRecognitionAgent,
    MusicReviewDecision,
    apply_music_reviews,
    LyricAnchor,
    ChordAnchor,
    MusicXMLBridgeError,
    build_score_from_reviewed_music,
)
from scoreflow.engraving.font_manager import FontAssetError, validate_font_assets
from scoreflow.engraving.flags import FlagRenderer
from scoreflow.engraving.python_renderer import EngravingError, render_score_pdf
from scoreflow.domain.models import (
    Accidental, Clef, ClefSign, Duration, KeySignature, LyricSpan, LyricSyllable, Pitch, TimeSignature,
)
from scoreflow.domain.musicxml import (
    MusicXMLCodecError,
    UnsupportedMusicXMLFeature,
    import_musicxml,
    export_musicxml,
)
from scoreflow.domain.validation import validate_score
from scoreflow.presentation import (
    PresentationExportError,
    export_source_preserving_pdf,
    render_pdf_preview,
    export_staff_systems_presentation_pdf,
    count_pdf_pages,
    export_vector_preserving_pdf,
    inspect_vector_music_content,
    audit_vector_preservation,
    VectorPreservationError,
)
from scoreflow.output_package import build_output_package
from scoreflow.source_layout_map import build_source_layout_map, attach_source_layout
from scoreflow.recognition.legacy_adapters import (
    LegacyRecognitionUnavailable,
    recognize_text_with_legacy_tesseract,
    propose_omr_masked_pages,
)
from scoreflow.engraving.pdf_visual_qa import inspect_rendered_pdf
from scoreflow.engraving.benchmark import (
    benchmark_renderers,
    render_musicxml_source_preview,
)
from scoreflow.pipeline.dag import session_process_log
from scoreflow.recognition.reconciliation import propose_anchor_reconciliation

st.set_page_config(
    page_title="ScoreFlow",
    page_icon="🎼",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("ScoreFlow")
st.caption("Phân tích bản nhạc · kiểm duyệt nhận dạng · xuất PDF 16:9")
st.caption("Quy trình được chia thành các bước rõ ràng. Bạn có thể tải PDF trình chiếu ngay sau khi phân tích nguồn; MusicXML chỉ bắt buộc cho PDF vector.")


@st.cache_resource(show_spinner=False)
def get_text_agent(device: str) -> PaddleTextRecognitionAgent:
    config = TextRecognitionAgentConfig(ocr=PaddleTextOCRConfig(device=device))
    return PaddleTextRecognitionAgent(config=config)


def render_image_preview_html(image_bytes: bytes, caption: str, *, max_dimension: int = 1600) -> str:
    """Build a bounded, self-contained JPEG preview without importing a new package export."""
    if not isinstance(image_bytes, bytes) or not image_bytes:
        raise PresentationExportError("Không có dữ liệu ảnh để xem trước.")
    if not isinstance(caption, str):
        raise PresentationExportError("Chú thích ảnh xem trước không hợp lệ.")
    if not 320 <= max_dimension <= 4096:
        raise PresentationExportError("Kích thước ảnh xem trước không hợp lệ.")
    try:
        with Image.open(BytesIO(image_bytes)) as source:
            source.load()
            preview = source.convert("RGB")
        preview.thumbnail(
            (max_dimension, max_dimension),
            Image.Resampling.LANCZOS,
        )
        buffer = BytesIO()
        preview.save(buffer, format="JPEG", quality=88, optimize=True, progressive=True)
    except (OSError, ValueError) as exc:
        raise PresentationExportError("Không thể giải mã ảnh xem trước.") from exc

    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    safe_caption = html_escape(caption, quote=True)
    return (
        '<figure style="margin:0;width:100%;display:flex;flex-direction:column;'
        'align-items:center;gap:.5rem;">'
        f'<img src="data:image/jpeg;base64,{encoded}" alt="{safe_caption}" '
        'style="display:block;max-width:100%;max-height:72vh;width:auto;'
        'height:auto;object-fit:contain;margin:0 auto;">'
        f'<figcaption style="text-align:center;color:#808495;font-size:.9rem;">'
        f'{safe_caption}</figcaption></figure>'
    )


def show_image_preview(image_bytes: bytes, caption: str) -> bool:
    """Render a responsive preview without depending on Streamlit's media URL."""
    try:
        st.html(render_image_preview_html(image_bytes, caption))
        return True
    except PresentationExportError as exc:
        st.warning(f"Không thể hiển thị ảnh xem trước ({caption}): {exc}")
        return False


def invalidate_omr_generated_score() -> None:
    """Drop a bridge-generated score when its reviewed recognition inputs change."""
    if st.session_state.get("canonical_musicxml_bridge_attestations") is None:
        return
    for key in (
        "source_layout_mapping",
        "source_layout_map_report",
        "canonical_score",
        "canonical_score_render",
        "canonical_musicxml_bytes",
        "canonical_musicxml_sha256",
        "canonical_musicxml_name",
        "canonical_musicxml_bridge_attestations",
        "canonical_musicxml_review_attested",
        "canonical_musicxml_reviewer",
        "canonical_musicxml_source",
    ):
        st.session_state.pop(key, None)


st.markdown(
    """
    **Từ PDF đến file thành quả — bắt đầu bằng cách tải bản nhạc nguồn.**

    1. **Phân tích nguồn:** kiểm tra trang, ảnh và vị trí khuông nhạc.
    2. **Nhận diện & kiểm duyệt:** OCR cho lời ca; OMR cho nốt nhạc (cần engine OMR tương thích).
    3. **Tải PDF trình chiếu 16:9:** có thể xuất trực tiếp từ PDF nguồn, không cần MusicXML.
    4. **Tái khắc PDF vector:** tự dùng MusicXML đã tạo/nạp trong phiên; chỉ upload nếu muốn thay bằng file khác.

    **Lưu ý:** PDF trình chiếu giữ hình ảnh gốc; PDF vector là bản dàn trang lại từ MusicXML. Hiện app chưa tự chuyển PDF thành MusicXML hoàn chỉnh.
    """
)
with st.expander("Tôi nên chọn đầu ra nào?", expanded=False):
    st.markdown(
        "- **PDF trình chiếu 16:9:** dùng khi cần đưa bản nhạc gốc lên TV/màn hình; nội dung không được nhận dạng hay dàn trang lại.\n"
        "- **PDF vector 16:9:** dùng khi đã có MusicXML hợp lệ và muốn ScoreFlow dàn trang lại thành bản nhạc vector.\n"
        "- **OCR/OMR JSON:** là dữ liệu trung gian phục vụ kiểm tra, không phải bản nhạc hoàn chỉnh."
    )

uploaded = st.file_uploader(
    "Tải bản nhạc nguồn lên",
    type=["pdf", "png", "jpg", "jpeg", "tif", "tiff"],
    accept_multiple_files=False,
)

if uploaded is not None:
    uploaded_bytes = uploaded.getvalue()
    uploaded_sha256 = sha256(uploaded_bytes).hexdigest()
    if st.session_state.get("selected_source_sha256") != uploaded_sha256:
        st.session_state.pop("source_analysis", None)
        st.session_state.pop("text_recognition_artifact", None)
        st.session_state.pop("music_recognition_artifact", None)
        st.session_state.pop("canonical_score", None)
        st.session_state.pop("canonical_score_render", None)
        st.session_state.pop("canonical_musicxml_bytes", None)
        st.session_state.pop("canonical_musicxml_sha256", None)
        st.session_state.pop("canonical_musicxml_name", None)
        st.session_state.pop("canonical_musicxml_bridge_attestations", None)
        st.session_state.pop("canonical_musicxml_review_attested", None)
        st.session_state.pop("canonical_musicxml_reviewer", None)
        st.session_state.pop("canonical_musicxml_source", None)
        st.session_state.pop("presentation_pdf_bytes", None)
        st.session_state.pop("presentation_pdf_name", None)
        st.session_state.pop("presentation_vector_audit_report", None)
        st.session_state.pop("_vector_profile", None)
        st.session_state.pop("_vector_profile_sha256", None)
        st.session_state.pop("source_layout_mapping", None)
        st.session_state.pop("source_layout_map_report", None)
        st.session_state.pop("legacy_omr_mask_pages", None)
        st.session_state.pop("legacy_omr_mask_report", None)
        st.session_state["selected_source_sha256"] = uploaded_sha256

    st.caption(f"Tệp đã chọn: {uploaded.name}")
    if st.button("Phân tích nguồn", type="primary"):
        try:
            with st.spinner("Đang kiểm tra tệp và phân tích cấu trúc trang..."):
                st.session_state["source_analysis"] = analyze_source(uploaded_bytes, uploaded.name)
        except SourceAnalysisError as exc:
            st.session_state.pop("source_analysis", None)
            st.error(str(exc))
else:
    st.session_state.pop("source_analysis", None)
    st.session_state.pop("text_recognition_artifact", None)
    st.session_state.pop("music_recognition_artifact", None)
    st.session_state.pop("presentation_pdf_bytes", None)
    st.session_state.pop("presentation_pdf_name", None)
    st.session_state.pop("presentation_vector_audit_report", None)
    st.session_state.pop("_vector_profile", None)
    st.session_state.pop("_vector_profile_sha256", None)
    st.session_state.pop("source_layout_mapping", None)
    st.session_state.pop("source_layout_map_report", None)
    st.session_state.pop("legacy_omr_mask_pages", None)
    st.session_state.pop("legacy_omr_mask_report", None)
    st.session_state.pop("selected_source_sha256", None)

analysis = st.session_state.get("source_analysis")
vector_profile = None
if (
    analysis is not None
    and uploaded is not None
    and uploaded.name.lower().endswith(".pdf")
):
    if st.session_state.get("_vector_profile_sha256") != uploaded_sha256:
        try:
            st.session_state["_vector_profile"] = inspect_vector_music_content(uploaded_bytes)
        except VectorPreservationError:
            st.session_state["_vector_profile"] = None
        st.session_state["_vector_profile_sha256"] = uploaded_sha256
    vector_profile = st.session_state.get("_vector_profile")
if analysis is not None:
    report = analysis.to_dict()
    col1, col2, col3 = st.columns(3)
    col1.metric("Số trang", report["page_count"])
    col2.metric("Ứng viên khuông", report["staff_group_count"])
    col3.metric("Định dạng", report["source_format"])
    st.write(f"Source SHA-256: `{analysis.source_sha256}`")
    if analysis.staff_detection_status == "PASS":
        st.success("Đã phát hiện các nhóm 5 dòng khuông có bằng chứng hình học.")
    else:
        st.warning("Chưa phát hiện nhóm khuông đủ bằng chứng. Cần kiểm tra trang nguồn.")
    for page in analysis.pages:
        with st.expander(f"Trang {page.source_page_number} — {len(page.staff_groups)} nhóm khuông",
                         expanded=(page.page_index == 0)):
            show_image_preview(page.png_bytes, f"Raster trang {page.source_page_number}")
            st.write({
                "Kích thước ảnh": f"{page.pixel_width} × {page.pixel_height}",
                "DPI": page.dpi,
                "Góc xoay": page.rotation_degrees,
                "Hash ảnh dẫn xuất": page.image_sha256,
                "Ứng viên khuông": [item.to_dict() for item in page.staff_groups],
            })

    st.subheader("Bước 2 · Nhận diện văn bản và lời ca")
    st.caption("OCR đọc tiêu đề, tên tác giả, lời ca và các vùng chữ. Kết quả cần được người dùng kiểm tra trước khi xác nhận.")
    st.caption(
        "OCR lấy văn bản và polygon tọa độ; bộ phân loại chỉ đề xuất vai trò. "
        "Mọi kết quả vẫn ở trạng thái REVIEW để người dùng xác nhận."
    )
    ocr_device = st.selectbox("Thiết bị OCR", ["cpu", "gpu:0"], index=0, key="text_ocr_device")
    if st.button("Chạy nhận diện văn bản", type="primary", key="run_text_recognition"):
        try:
            with st.spinner("Đang chạy PaddleOCR PP-OCRv6 và phân loại ứng viên..."):
                text_agent = get_text_agent(ocr_device)
                st.session_state["text_recognition_artifact"] = text_agent.recognize(analysis)
        except RuntimeError as exc:
            st.warning(
                f"{exc} Vietnamese OCR là runtime tùy chọn. Trong môi trường Python 3.11, "
                "cài PaddlePaddle CPU trước, sau đó cài các dependency OCR:"
            )
            st.code(
                "python -m pip install paddlepaddle==3.2.0 "
                "-i https://www.paddlepaddle.org.cn/packages/stable/cpu/\n"
                "python -m pip install -r requirements-recognition.txt",
                language="bash",
            )
        except (ValueError, OSError) as exc:
            st.error(f"Text Recognition Agent không thể hoàn tất: {exc}")

    if st.button("Chạy Tesseract OCR bổ trợ (kết quả REVIEW)", key="run_legacy_tesseract_ocr"):
        try:
            with st.spinner("Đang đọc OCR TSV từ ảnh nguồn gốc..."):
                legacy_text = recognize_text_with_legacy_tesseract(analysis)
            st.session_state["text_recognition_artifact"] = legacy_text
            invalidate_omr_generated_score()
            st.success(
                f"Tesseract tạo {len(legacy_text.spans)} span ứng viên. "
                "Tất cả ở REVIEW và cần đối chiếu với ảnh nguồn."
            )
            st.rerun()
        except LegacyRecognitionUnavailable as exc:
            st.warning(str(exc))
        except (ValueError, OSError, RuntimeError) as exc:
            st.error(f"Legacy Tesseract adapter không thể hoàn tất: {exc}")

    text_artifact = st.session_state.get("text_recognition_artifact")
    if text_artifact is not None:
        artifact_summary = text_artifact.to_dict()
        st.success(f"Đã nhận diện {len(text_artifact.spans)} vùng chữ.")
        st.json({
            "producer_id": artifact_summary["producer_id"],
            "span_count": artifact_summary["span_count"],
            "role_counts": artifact_summary["role_counts"],
            "status_counts": artifact_summary["status_counts"],
        })

        st.markdown("**Kiểm duyệt kết quả OCR**")
        st.caption(
            "Chọn vai trò và CONFIRMED / REJECTED / REVIEW cho những span bạn thực sự đã xem. "
            "Văn bản OCR gốc và bằng chứng nguồn không bị chỉnh sửa."
        )
        reviewer_id = st.text_input(
            "Mã người kiểm duyệt (bắt buộc khi lưu)",
            key="text_reviewer_id",
            placeholder="Ví dụ: choir-review-01",
        )
        review_rows = [
            {
                "span_id": span.span_id,
                "text": span.text,
                "ocr_confidence": span.confidence,
                "role_confidence": span.role_confidence,
                "review_role": span.role.value,
                "decision": span.status.value,
                "page": span.evidence.page_index + 1,
                "bbox": (
                    f"x={span.evidence.bbox.x:.4f}, y={span.evidence.bbox.y:.4f}, "
                    f"w={span.evidence.bbox.width:.4f}, h={span.evidence.bbox.height:.4f}"
                ),
                "review_note": span.review_note or "",
            }
            for span in text_artifact.spans
        ]
        review_key = sha256(
            json.dumps(artifact_summary, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]
        edited_reviews = st.data_editor(
            review_rows,
            key=f"text_review_editor_{review_key}",
            use_container_width=True,
            hide_index=True,
            num_rows="fixed",
            column_config={
                "span_id": st.column_config.TextColumn("Span ID", disabled=True),
                "text": st.column_config.TextColumn("OCR nguyên bản", disabled=True, width="large"),
                "ocr_confidence": st.column_config.NumberColumn("OCR confidence", disabled=True, format="%.3f"),
                "role_confidence": st.column_config.NumberColumn("Role confidence", disabled=True, format="%.3f"),
                "review_role": st.column_config.SelectboxColumn(
                    "Vai trò xác nhận", options=[role.value for role in TextRole], required=True
                ),
                "decision": st.column_config.SelectboxColumn(
                    "Quyết định", options=[status.value for status in RecognitionStatus], required=True
                ),
                "page": st.column_config.NumberColumn("Trang", disabled=True),
                "bbox": st.column_config.TextColumn("Bounding box", disabled=True),
                "review_note": st.column_config.TextColumn("Ghi chú kiểm duyệt"),
            },
            disabled=["span_id", "text", "ocr_confidence", "role_confidence", "page", "bbox"],
        )
        if st.button("Lưu quyết định kiểm duyệt", key="save_text_review"):
            try:
                original_by_id = {span.span_id: span for span in text_artifact.spans}
                decisions = []
                for row in edited_reviews.to_dict(orient="records"):
                    span_id = str(row["span_id"])
                    original = original_by_id[span_id]
                    role_value = str(row["review_role"])
                    status_value = str(row["decision"])
                    note_value = str(row.get("review_note", "")).strip() or None
                    if (
                        role_value == original.role.value
                        and status_value == original.status.value
                        and note_value == original.review_note
                    ):
                        continue
                    decisions.append(TextReviewDecision(
                        span_id=span_id,
                        role=TextRole(role_value),
                        status=RecognitionStatus(status_value),
                        note=note_value,
                    ))
                if not decisions:
                    st.warning("Chưa có span nào thay đổi quyết định kiểm duyệt.")
                else:
                    reviewed = apply_text_reviews(
                        text_artifact, decisions, reviewer_id=reviewer_id
                    )
                    st.session_state["text_recognition_artifact"] = reviewed
                    invalidate_omr_generated_score()
                    st.success(f"Đã lưu {len(decisions)} quyết định kiểm duyệt.")
                    st.rerun()
            except (ValueError, KeyError) as exc:
                st.error(f"Không thể lưu kiểm duyệt: {exc}")

        st.markdown("**Xem bằng chứng trên trang nguồn**")
        for page in analysis.pages:
            overlay = render_text_overlay(page, text_artifact)
            show_image_preview(
                overlay,
                f"Trang {page.source_page_number} — polygon OCR và vai trò",
            )
        st.download_button(
            "Tải báo cáo Text Recognition JSON",
            data=json.dumps(text_artifact.to_dict(), ensure_ascii=False, indent=2).encode("utf-8"),
            file_name=uploaded.name.rsplit(".", 1)[0] + "_text_recognition.json",
            mime="application/json",
        )
        if st.button("Tạo ảnh OMR đề xuất mask lời ca", key="propose_legacy_omr_masks"):
            try:
                mask_pages, mask_report = propose_omr_masked_pages(analysis, text_artifact)
                st.session_state["legacy_omr_mask_pages"] = mask_pages
                st.session_state["legacy_omr_mask_report"] = mask_report
            except (ValueError, OSError, RuntimeError) as exc:
                st.error(f"Không thể tạo ảnh OMR đề xuất: {exc}")
        mask_pages = st.session_state.get("legacy_omr_mask_pages")
        mask_report = st.session_state.get("legacy_omr_mask_report")
        if mask_pages and mask_report:
            st.warning("Ảnh mask chỉ là bản đề xuất REVIEW; không tự động đưa vào OMR.")
            st.json(mask_report)
            mask_zip = BytesIO()
            with zipfile.ZipFile(mask_zip, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                for page_index, image_bytes in enumerate(mask_pages, start=1):
                    archive.writestr(f"omr_preview_page_{page_index:03d}.png", image_bytes)
                archive.writestr(
                    "mask_report.json",
                    json.dumps(mask_report, ensure_ascii=False, indent=2).encode("utf-8"),
                )
            st.download_button(
                "Tải ảnh OMR preview + mask report",
                data=mask_zip.getvalue(),
                file_name="ScoreFlow_OMR_Mask_Preview.zip",
                mime="application/zip",
                key="download_legacy_omr_masks",
            )

    st.subheader("Bước 3 · Nhận diện nốt nhạc (tùy chọn, cần OMR engine)")
    st.caption("Nếu chưa có OMR engine hoặc JSON tương thích, bạn vẫn có thể xuất PDF trình chiếu ở bước kế tiếp.")
    st.caption(
        "Nạp JSON do OMR engine xuất theo ScoreFlow Music OMR JSON v1. "
        "Python Agent kiểm tra source/page hash, chuẩn hóa ứng viên và giữ mọi kết quả ở REVIEW."
    )
    omr_upload = st.file_uploader(
        "Nạp kết quả OMR JSON",
        type=["json"],
        accept_multiple_files=False,
        key="music_omr_json_upload",
        help="JSON cần có schema_version=1, source_sha256, page_index, page_image_sha256 và bbox chuẩn hóa.",
    )
    if omr_upload is not None and st.button(
        "Phân tích kết quả OMR", type="primary", key="run_music_recognition"
    ):
        try:
            engine = JSONMusicRecognitionEngine(
                omr_upload.getvalue(), expected_source_sha256=analysis.source_sha256
            )
            music_agent = MusicRecognitionAgent(engine)
            st.session_state["music_recognition_artifact"] = music_agent.recognize(analysis)
            invalidate_omr_generated_score()
        except MusicEnginePayloadError as exc:
            st.error(f"OMR JSON không hợp lệ: {exc}")
        except (ValueError, TypeError, OSError) as exc:
            st.error(f"Music Recognition Agent không thể hoàn tất: {exc}")

    st.caption(
        "ScoreFlow ưu tiên HOMR CLI nếu đã được cấu hình; nếu chưa có, có thể chạy HOMR CPU qua uv "
        "trong môi trường Python tách biệt. HOMR/model không được cài vào core NumPy/Pillow runtime."
    )
    configured_homr = os.environ.get("SCOREFLOW_HOMR_EXECUTABLE", "").strip()
    if configured_homr:
        homr_executable = configured_homr
    elif shutil.which("homr"):
        homr_executable = "homr"
    elif shutil.which("uv"):
        homr_executable = "uv"
    elif shutil.which("uvx"):
        homr_executable = "uvx"
    else:
        homr_executable = "homr"
    homr_engine = HomrMusicRecognitionEngine(HomrConfig(executable=homr_executable))
    homr_path = homr_engine.resolve_executable()
    homr_available = homr_path is not None
    if homr_available and (homr_engine.uses_uv or homr_engine.uses_uvx):
        st.success(f"HOMR CPU sẵn sàng qua launcher cô lập: `{homr_path}`")
        st.info(
            "Lần chạy đầu sẽ tải HOMR CPU và model vào cache riêng. Thời gian chạy phụ thuộc "
            "tốc độ tải, tài nguyên Cloud và số trang. Các event vẫn ở REVIEW."
        )
    elif homr_available:
        st.success(f"HOMR CLI sẵn sàng: `{homr_path}`")
    else:
        st.info(
            "Không tìm thấy HOMR hoặc uv launcher trong môi trường này. Nút chạy đã bị khóa. "
            "Bạn vẫn có thể nạp OMR JSON tương thích ở trên; PDF trình chiếu không phụ thuộc HOMR. "
            "Có thể cấu hình SCOREFLOW_HOMR_EXECUTABLE nếu dùng launcher riêng."
        )
    homr_button_label = (
        "Chạy HOMR OMR · CPU cô lập"
        if homr_engine.uses_uv or homr_engine.uses_uvx
        else "Chạy HOMR OMR"
    )
    if st.button(
        homr_button_label,
        key="run_homr_backend",
        disabled=not homr_available,
        help=(
            "HOMR CPU chạy qua uv trong môi trường riêng; lần đầu có thể tải package/model."
            if homr_engine.uses_uv or homr_engine.uses_uvx
            else None if homr_available
            else "Cài uv trong runtime hoặc cấu hình SCOREFLOW_HOMR_EXECUTABLE."
        ),
    ):
        try:
            spinner_text = (
                "Đang chuẩn bị HOMR CPU cô lập và nhận diện từng trang; lần đầu có thể tải model..."
                if homr_engine.uses_uv or homr_engine.uses_uvx
                else "HOMR đang nhận diện từng trang; có thể mất vài phút..."
            )
            with st.spinner(spinner_text):
                homr_artifact = MusicRecognitionAgent(homr_engine).recognize(analysis)
            st.session_state["music_recognition_artifact"] = homr_artifact
            invalidate_omr_generated_score()
            st.success(
                f"HOMR hoàn tất: {len(homr_artifact.candidates)} ứng viên nốt/rest. "
                "Tất cả vẫn ở REVIEW."
            )
        except HomrExecutionError as exc:
            st.error(f"HOMR đã tìm thấy nhưng không thể hoàn tất: {exc}")
        except (ValueError, TypeError, OSError) as exc:
            st.error(f"Music Recognition Agent không thể hoàn tất với HOMR: {exc}")

    music_artifact = st.session_state.get("music_recognition_artifact")
    if music_artifact is not None:
        music_summary = music_artifact.to_dict()
        st.success(
            f"Đã nạp {music_summary['candidate_count']} ứng viên nốt/rest và "
            f"{music_summary['measure_candidate_count']} ứng viên measure."
        )
        st.json({
            "producer_id": music_summary["producer_id"],
            "candidate_count": music_summary["candidate_count"],
            "measure_candidate_count": music_summary["measure_candidate_count"],
            "warnings": music_summary["warnings"],
        })
        st.markdown("**Bằng chứng vị trí OMR trên bản nhạc nguồn**")
        st.caption(
            "Mỗi khung mang event ID và trạng thái để bạn đối chiếu với bản nguồn. "
            "Vị trí HOMR có thể chỉ là điểm chú ý xấp xỉ; hãy kiểm tra hình nốt thực tế."
        )
        for source_page in analysis.pages:
            try:
                music_overlay = render_music_overlay(source_page, music_artifact)
                show_image_preview(
                    music_overlay,
                    f"Trang {source_page.source_page_number} — event ID và trạng thái OMR",
                )
            except ValueError as exc:
                st.warning(f"Không thể dựng overlay OMR cho trang {source_page.source_page_number}: {exc}")

        if music_artifact.measure_candidates:
            st.markdown("**Cấu trúc measure / clef / key / meter — tất cả đang REVIEW**")
            st.dataframe(
                [
                    {
                        "measure_id": item.measure_id,
                        "measure": item.measure_number,
                        "staff": item.staff_index,
                        "confidence": item.confidence,
                        "clef": (
                            "" if item.clef is None else
                            f"{item.clef.sign.value} line {item.clef.line}"
                        ),
                        "key": (
                            "" if item.key_signature is None else
                            f"{item.key_signature.fifths} fifths · {item.key_signature.mode}"
                        ),
                        "meter": (
                            "" if item.time_signature is None else
                            f"{item.time_signature.numerator}/{item.time_signature.denominator}"
                        ),
                        "page": item.evidence.page_index + 1,
                    }
                    for item in music_artifact.measure_candidates
                ],
                use_container_width=True,
                hide_index=True,
            )
        st.markdown("**Kiểm duyệt và hiệu chỉnh OMR**")
        st.caption(
            "Pitch nhập dạng C4, F#4, Bb3, C##4 hoặc Bbb3; onset và duration là phân số quarter-note units; khuông và voice có thể hiệu chỉnh. "
            "(ví dụ 1/2, 1, 3/2). Chỉ CONFIRMED khi đã đối chiếu ảnh nguồn và nhập đủ pitch/duration. "
            "Pitch vi cung hoặc giá trị ngoài profile sẽ bị giữ nguyên dạng cảnh báo và không được tự đổi sang nốt tự nhiên."
        )
        music_reviewer = st.text_input(
            "Mã người kiểm duyệt OMR",
            key="music_reviewer_id",
            placeholder="Ví dụ: choir-review-01",
        )
        music_rows = []
        for item in music_artifact.candidates:
            pitch_value = ""
            if item.pitch is not None:
                accidental = (
                    "##" if item.pitch.alter == 2 else
                    "bb" if item.pitch.alter == -2 else
                    "#" if item.pitch.alter == 1 else
                    "b" if item.pitch.alter == -1 else
                    "" if item.pitch.alter == 0 else
                    f"[alter={item.pitch.alter}]"
                )
                pitch_value = f"{item.pitch.step}{accidental}{item.pitch.octave}"
            duration_value = (
                "" if item.duration is None else
                f"{item.duration.quarter_units.numerator}/{item.duration.quarter_units.denominator}"
            )
            music_rows.append({
                "event_id": item.event_id,
                "pitch": pitch_value,
                "duration": duration_value,
                "is_rest": item.is_rest,
                "chord_tone": item.chord_tone,
                "decision": item.status.value,
                "confidence": item.confidence,
                "page": item.evidence.page_index + 1,
                "staff": item.staff_index,
                "voice": item.voice,
                "measure": item.measure_number or "",
                "onset": f"{item.onset.numerator}/{item.onset.denominator}",
                "notated_type": item.notated_type or "",
                "dots": item.dots,
                "accidental": "" if item.accidental is None else item.accidental.value,
                "tie_start": item.tie_start,
                "tie_stop": item.tie_stop,
                "beams": json.dumps(
                    [{"group_id": group_id, "level": level, "state": state}
                     for group_id, level, state in item.beams],
                    ensure_ascii=False,
                ),
                "bbox": (
                    f"x={item.evidence.bbox.x:.4f}, y={item.evidence.bbox.y:.4f}, "
                    f"w={item.evidence.bbox.width:.4f}, h={item.evidence.bbox.height:.4f}"
                ),
                "review_note": item.review_note or "",
            })
        music_key = sha256(
            json.dumps(music_summary, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:12]
        edited_music = st.data_editor(
            music_rows,
            key=f"music_review_editor_{music_key}",
            use_container_width=True,
            hide_index=True,
            num_rows="fixed",
            column_config={
                "event_id": st.column_config.TextColumn("Event ID", disabled=True),
                "pitch": st.column_config.TextColumn("Pitch"),
                "duration": st.column_config.TextColumn("Duration"),
                "is_rest": st.column_config.CheckboxColumn("Rest"),
                "chord_tone": st.column_config.CheckboxColumn("Nốt hợp âm"),
                "decision": st.column_config.SelectboxColumn(
                    "Quyết định", options=["REVIEW", "CONFIRMED", "REJECTED"], required=True
                ),
                "confidence": st.column_config.NumberColumn("OMR confidence", disabled=True, format="%.3f"),
                "page": st.column_config.NumberColumn("Trang", disabled=True),
                "staff": st.column_config.NumberColumn("Khuông", min_value=1, step=1, required=True),
                "voice": st.column_config.TextColumn("Voice", required=True),
                "measure": st.column_config.TextColumn("Ô nhịp · cần xác nhận", required=True),
                "onset": st.column_config.TextColumn("Onset · quarter units", required=True),
                "notated_type": st.column_config.SelectboxColumn(
                    "Loại nốt", options=["", "maxima", "long", "breve", "whole", "half",
                                          "quarter", "eighth", "16th", "32nd", "64th",
                                          "128th", "256th", "512th", "1024th"],
                    required=False,
                ),
                "dots": st.column_config.NumberColumn("Chấm", min_value=0, max_value=4, step=1),
                "accidental": st.column_config.SelectboxColumn(
                    "Dấu hóa", options=["", "flat", "natural", "sharp", "double-flat", "double-sharp"],
                    required=False,
                ),
                "tie_start": st.column_config.CheckboxColumn("Tie bắt đầu"),
                "tie_stop": st.column_config.CheckboxColumn("Tie kết thúc"),
                "beams": st.column_config.TextColumn("Beam evidence", disabled=True),
                "bbox": st.column_config.TextColumn("Bằng chứng bbox", disabled=True),
                "review_note": st.column_config.TextColumn("Ghi chú"),
            },
            disabled=["event_id", "confidence", "page", "beams", "bbox"],
        )
        if st.button("Lưu kiểm duyệt OMR", key="save_music_review"):
            try:
                original_by_id = {item.event_id: item for item in music_artifact.candidates}
                decisions = []
                for row in edited_music.to_dict(orient="records"):
                    event_id = str(row["event_id"])
                    original = original_by_id[event_id]
                    status = RecognitionStatus(str(row["decision"]))
                    pitch_text = str(row.get("pitch", "")).strip()
                    duration_text = str(row.get("duration", "")).strip()
                    is_rest = bool(row.get("is_rest", False))
                    chord_tone = bool(row.get("chord_tone", False))
                    measure_number = str(row.get("measure", "")).strip() or None
                    staff_index = int(row.get("staff", original.staff_index))
                    voice = str(row.get("voice", original.voice)).strip()
                    onset_text = str(row.get("onset", "")).strip()
                    try:
                        onset_value = Fraction(onset_text)
                    except (ValueError, ZeroDivisionError) as exc:
                        raise ValueError(f"{event_id}: onset phải là phân số không âm hợp lệ.") from exc
                    if onset_value < 0:
                        raise ValueError(f"{event_id}: onset không được âm.")
                    if not voice:
                        raise ValueError(f"{event_id}: voice không được để trống.")
                    note = str(row.get("review_note", "")).strip() or None
                    pitch = None
                    duration = None
                    accidental_map = {
                        "": None,
                        "flat": Accidental.FLAT,
                        "natural": Accidental.NATURAL,
                        "sharp": Accidental.SHARP,
                        "double-flat": Accidental.DOUBLE_FLAT,
                        "double-sharp": Accidental.DOUBLE_SHARP,
                    }
                    accidental_value = str(row.get("accidental", "")).strip()
                    if accidental_value not in accidental_map:
                        raise ValueError(f"{event_id}: dấu hóa không được hỗ trợ.")
                    reviewed_accidental = accidental_map[accidental_value]
                    notated_type = str(row.get("notated_type", "")).strip()
                    dots = int(row.get("dots", 0) or 0)
                    tie_start = bool(row.get("tie_start", False))
                    tie_stop = bool(row.get("tie_stop", False))
                    if status is RecognitionStatus.CONFIRMED:
                        if not is_rest:
                            match = re.fullmatch(r"([A-G])([#b]{0,2})([0-9]+)", pitch_text)
                            if not match:
                                raise ValueError(
                                    f"{event_id}: pitch phải có dạng C4, F#4, Bb3, C##4 hoặc Bbb3."
                                )
                            step, accidental_text, octave_text = match.groups()
                            alter_map = {"": 0, "#": 1, "b": -1, "##": 2, "bb": -2}
                            pitch = Pitch(step, int(octave_text), Fraction(alter_map[accidental_text]))
                        try:
                            duration = Duration(Fraction(duration_text))
                        except (ValueError, ZeroDivisionError) as exc:
                            raise ValueError(f"{event_id}: duration phải là phân số dương hợp lệ.") from exc
                    else:
                        if pitch_text:
                            match = re.fullmatch(r"([A-G])([#b]{0,2})([0-9]+)", pitch_text)
                            if match:
                                step, accidental_text, octave_text = match.groups()
                                alter_map = {"": 0, "#": 1, "b": -1, "##": 2, "bb": -2}
                                pitch = Pitch(step, int(octave_text), Fraction(alter_map[accidental_text]))
                        if duration_text:
                            try:
                                duration = Duration(Fraction(duration_text))
                            except (ValueError, ZeroDivisionError):
                                duration = original.duration
                    changed = (
                        status != original.status
                        or is_rest != original.is_rest
                        or pitch != original.pitch
                        or duration != original.duration
                        or note != original.review_note
                        or measure_number != original.measure_number
                        or chord_tone != original.chord_tone
                        or reviewed_accidental != original.accidental
                        or notated_type != (original.notated_type or "")
                        or dots != original.dots
                        or tie_start != original.tie_start
                        or tie_stop != original.tie_stop
                        or onset_value != original.onset
                        or staff_index != original.staff_index
                        or voice != original.voice
                    )
                    if changed:
                        decisions.append(MusicReviewDecision(
                            event_id=event_id,
                            status=status,
                            reviewer_id=music_reviewer,
                            note=note,
                            pitch=pitch,
                            duration=duration,
                            is_rest=is_rest,
                            measure_number=measure_number,
                            chord_tone=chord_tone,
                            accidental=reviewed_accidental,
                            clear_accidental=not bool(accidental_value),
                            notated_type=notated_type,
                            dots=dots,
                            tie_start=tie_start,
                            tie_stop=tie_stop,
                            onset=onset_value,
                            staff_index=staff_index,
                            voice=voice,
                        ))
                if not decisions:
                    st.warning("Chưa có ứng viên OMR nào thay đổi.")
                else:
                    reviewed = apply_music_reviews(music_artifact, decisions)
                    st.session_state["music_recognition_artifact"] = reviewed
                    invalidate_omr_generated_score()
                    st.success(f"Đã lưu {len(decisions)} quyết định OMR.")
                    st.rerun()
            except (ValueError, KeyError) as exc:
                st.error(f"Không thể lưu kiểm duyệt OMR: {exc}")

        st.download_button(
            "Tải Music Recognition JSON",
            data=json.dumps(music_summary, ensure_ascii=False, indent=2).encode("utf-8"),
            file_name=uploaded.name.rsplit(".", 1)[0] + "_music_recognition.json",
            mime="application/json",
        )

        st.subheader("Tạo MusicXML từ OMR đã kiểm duyệt")
        st.caption(
            "Luồng này chuyển các event CONFIRMED sang canonical score. "
            "Mỗi event phải có ô nhịp, cao độ/trường độ chính xác và khóa nhạc của từng khuông. "
            "ScoreFlow đề xuất anchor lời/hợp âm dựa trên bằng chứng hình học cùng trang/khuông; "
            "mọi đề xuất vẫn ở REVIEW và phải được đối chiếu trước khi tạo MusicXML."
        )
        confirmed_text_artifact = st.session_state.get("text_recognition_artifact")
        default_lyric_rows = []
        default_chord_rows = []
        anchor_proposal_artifact = None
        proposal_by_span = {}
        st.session_state.pop("anchor_proposal_artifact", None)
        if confirmed_text_artifact is not None and music_artifact is not None:
            confirmed_anchor_spans = tuple(
                span for span in confirmed_text_artifact.spans
                if span.status is RecognitionStatus.CONFIRMED
                and span.role in {TextRole.LYRIC, TextRole.CHORD}
            )
            if confirmed_anchor_spans:
                try:
                    confirmed_anchor_text = TextRecognitionArtifact(
                        source_sha256=confirmed_text_artifact.source_sha256,
                        producer_id=confirmed_text_artifact.producer_id,
                        spans=confirmed_anchor_spans,
                    )
                    anchor_proposal_artifact = propose_anchor_reconciliation(
                        confirmed_anchor_text, music_artifact
                    )
                    proposal_by_span = {
                        item.span_id: item
                        for item in anchor_proposal_artifact.proposals
                    }
                    st.session_state["anchor_proposal_artifact"] = anchor_proposal_artifact
                except ValueError as exc:
                    st.warning(f"Không thể đề xuất anchor từ bằng chứng nguồn: {exc}")
                    st.session_state.pop("anchor_proposal_artifact", None)
        if confirmed_text_artifact is not None:
            for span in confirmed_text_artifact.spans:
                if span.status is not RecognitionStatus.CONFIRMED:
                    continue
                proposal = proposal_by_span.get(span.span_id)
                suggested_event_id = (
                    proposal.proposed_event_id
                    if proposal is not None and proposal.proposed_event_id is not None
                    else ""
                )
                proposal_status = (
                    "REVIEW" if proposal is not None and proposal.event_ids
                    else "UNRESOLVED"
                )
                proposal_confidence = (
                    round(proposal.confidence, 3) if proposal is not None else 0.0
                )
                proposal_reason = (
                    proposal.reason if proposal is not None
                    else "Chưa có đề xuất anchor; cần kiểm tra thủ công."
                )
                if span.role is TextRole.LYRIC:
                    tokens = span.text.split()
                    for token_index, token in enumerate(tokens):
                        # One source OCR box containing multiple syllables is not
                        # assigned to multiple notes by positional guesswork.
                        event_ids_value = (
                            suggested_event_id
                            if len(tokens) == 1 and proposal_status == "REVIEW"
                            else ""
                        )
                        default_lyric_rows.append({
                            "syllable": token,
                            "verse": span.verse_number,
                            "event_ids": event_ids_value,
                            "syllabic": span.syllabic or "single",
                            "anchor_status": proposal_status,
                            "anchor_confidence": proposal_confidence,
                            "anchor_reason": proposal_reason,
                            "source_span": span.span_id,
                        })
                elif span.role is TextRole.CHORD:
                    default_chord_rows.append({
                        "chord": span.text,
                        "event_id": suggested_event_id if proposal_status == "REVIEW" else "",
                        "anchor_status": proposal_status,
                        "anchor_confidence": proposal_confidence,
                        "anchor_reason": proposal_reason,
                        "source_span": span.span_id,
                    })

        if not default_lyric_rows:
            default_lyric_rows = [{
                "syllable": "", "verse": 1, "event_ids": "",
                "syllabic": "single", "anchor_status": "UNRESOLVED",
                "anchor_confidence": 0.0,
                "anchor_reason": "Chưa có đề xuất anchor; cần kiểm tra thủ công.",
                "source_span": "",
            }]
        if not default_chord_rows:
            default_chord_rows = [{
                "chord": "", "event_id": "", "anchor_status": "UNRESOLVED",
                "anchor_confidence": 0.0,
                "anchor_reason": "Chưa có đề xuất anchor; cần kiểm tra thủ công.",
                "source_span": "",
            }]

        with st.expander("1. Gắn lời ca vào nốt nhạc", expanded=True):
            st.caption(
                "Các anchor được đề xuất theo thứ tự trái→phải và hiển thị confidence/lý do. "
                "REVIEW không phải xác nhận. Box OCR chứa nhiều âm tiết, melisma, hoặc trường hợp "
                "không rõ verse/system phải được gắn event ID thủ công; nhiều ID phân cách bằng dấu phẩy."
            )
            lyric_editor = st.data_editor(
                default_lyric_rows,
                key=f"omr_lyric_anchor_editor_{music_key}",
                use_container_width=True,
                hide_index=True,
                num_rows="dynamic",
                column_config={
                    "syllable": st.column_config.TextColumn("Âm tiết lời ca", required=True),
                    "verse": st.column_config.NumberColumn("Phiên khúc", min_value=1, step=1, required=True),
                    "event_ids": st.column_config.TextColumn("Event ID(s) · ngăn cách bằng dấu phẩy"),
                    "syllabic": st.column_config.SelectboxColumn(
                        "Kiểu âm tiết", options=["single", "begin", "middle", "end"], required=True
                    ),
                    "anchor_status": st.column_config.TextColumn("Anchor status", disabled=True),
                    "anchor_confidence": st.column_config.NumberColumn("Anchor confidence", disabled=True, format="%.3f"),
                    "anchor_reason": st.column_config.TextColumn("Lý do đề xuất", disabled=True),
                    "source_span": st.column_config.TextColumn("OCR span", disabled=True),
                },
            )

        with st.expander("2. Gắn hợp âm vào nốt nhạc", expanded=False):
            st.caption(
                "Hợp âm được đề xuất anchor gần nhất trên cùng trang/khuông. "
                "Đề xuất vẫn ở REVIEW; trường hợp có nhiều notehead đồng vị trí cần chọn thủ công."
            )
            chord_editor = st.data_editor(
                default_chord_rows,
                key=f"omr_chord_anchor_editor_{music_key}",
                use_container_width=True,
                hide_index=True,
                num_rows="dynamic",
                column_config={
                    "chord": st.column_config.TextColumn("Ký hiệu hợp âm", required=True),
                    "event_id": st.column_config.TextColumn("Event ID neo"),
                    "anchor_status": st.column_config.TextColumn("Anchor status", disabled=True),
                    "anchor_confidence": st.column_config.NumberColumn("Anchor confidence", disabled=True, format="%.3f"),
                    "anchor_reason": st.column_config.TextColumn("Lý do đề xuất", disabled=True),
                    "source_span": st.column_config.TextColumn("OCR span", disabled=True),
                },
            )

        st.info(
            "Profile tạo ra một part MusicXML, hỗ trợ nhiều khuông trong cùng part. "
            "Nhịp và hóa biểu được áp dụng như mặc định toàn bản. Nếu bản nhạc đổi nhịp/hóa biểu giữa chừng "
            "hoặc có nhiều part độc lập, hãy dùng luồng nạp MusicXML đã kiểm duyệt ở Bước 4."
        )
        st.markdown("**3. Xác nhận cấu trúc bản nhạc**")
        score_title = st.text_input(
            "Tên bản nhạc",
            value=uploaded.name.rsplit(".", 1)[0],
            key=f"omr_score_title_{music_key}",
        )
        score_composer = st.text_input(
            "Nhạc sĩ / tác giả (nếu có)",
            key=f"omr_score_composer_{music_key}",
        )
        score_part_name = st.text_input(
            "Tên bè / part",
            key=f"omr_score_part_{music_key}",
            placeholder="Ví dụ: Soprano, Melody, Voice",
        )

        used_staff_numbers = sorted({
            item.staff_index for item in music_artifact.candidates
            if item.status is RecognitionStatus.CONFIRMED
        })
        clef_labels = {
            "— Chưa xác định —": None,
            "G2 · Khóa Sol": Clef(ClefSign.G, 2),
            "F4 · Khóa Fa": Clef(ClefSign.F, 4),
            "C3 · Khóa Đô dòng 3": Clef(ClefSign.C, 3),
            "C4 · Khóa Đô dòng 4": Clef(ClefSign.C, 4),
        }
        clefs_for_export = {}
        if used_staff_numbers:
            clef_columns = st.columns(min(3, len(used_staff_numbers)))
            for staff_position, staff_number in enumerate(used_staff_numbers):
                with clef_columns[staff_position % len(clef_columns)]:
                    selected_clef = st.selectbox(
                        f"Khóa nhạc · khuông {staff_number}",
                        list(clef_labels.keys()),
                        key=f"omr_clef_{music_key}_{staff_number}",
                    )
                    if clef_labels[selected_clef] is not None:
                        clefs_for_export[staff_number] = clef_labels[selected_clef]

        time_options = [
            "— Chưa xác định —", "Không ghi nhịp", "2/4", "3/4", "4/4",
            "2/2", "3/8", "6/8", "9/8", "12/8",
        ]
        selected_time = st.selectbox(
            "Nhịp (áp dụng toàn bản; chọn 'Không ghi nhịp' nếu nguồn không có)",
            time_options,
            key=f"omr_time_{music_key}",
        )
        time_value = (
            None if selected_time in {"— Chưa xác định —", "Không ghi nhịp"}
            else TimeSignature(*[int(value) for value in selected_time.split("/")], symbol=selected_time)
        )
        key_options = [
            "— Chưa xác định —", "Không ghi hóa biểu", "0 · Không thăng/giáng",
            "1 thăng", "2 thăng", "3 thăng", "4 thăng", "5 thăng", "6 thăng", "7 thăng",
            "1 giáng", "2 giáng", "3 giáng", "4 giáng", "5 giáng", "6 giáng", "7 giáng",
        ]
        selected_key = st.selectbox(
            "Hóa biểu (áp dụng toàn bản; chọn 'Không ghi hóa biểu' nếu nguồn không có)",
            key_options,
            key=f"omr_key_{music_key}",
        )
        if selected_key in {"— Chưa xác định —", "Không ghi hóa biểu"}:
            key_value = None
        elif selected_key == "0 · Không thăng/giáng":
            key_value = KeySignature(0, "major")
        else:
            key_count = int(selected_key.split()[0])
            key_value = KeySignature(key_count if "thăng" in selected_key else -key_count, "major")

        selected_key_mode = st.selectbox(
            "Kiểu hóa biểu",
            ["major", "minor"],
            key=f"omr_key_mode_{music_key}",
            help="Đây là mode của hóa biểu trong MusicXML, không tự suy ra từ giai điệu.",
        )
        if key_value is not None:
            key_value = KeySignature(key_value.fifths, selected_key_mode)

        time_reviewed = selected_time != "— Chưa xác định —"
        key_reviewed = selected_key != "— Chưa xác định —"
        lyrics_reviewed = st.checkbox(
            "Đã đối chiếu tất cả lời ca: mọi âm tiết được gắn event ID hoặc nguồn thực sự không có lời.",
            key=f"omr_lyrics_reviewed_{music_key}",
        )
        chords_reviewed = st.checkbox(
            "Đã đối chiếu tất cả hợp âm: mọi hợp âm được gắn event ID hoặc nguồn thực sự không có hợp âm.",
            key=f"omr_chords_reviewed_{music_key}",
        )

        if st.button(
            "Tạo MusicXML 4.0 từ OMR đã kiểm duyệt",
            type="primary",
            key=f"build_musicxml_from_omr_{music_key}",
        ):
            try:
                lyric_anchors = []
                for row in lyric_editor.to_dict(orient="records"):
                    text_value = str(row.get("syllable", "")).strip()
                    event_values = str(row.get("event_ids", "")).strip()
                    if not text_value and not event_values:
                        continue
                    if not text_value or not event_values:
                        raise ValueError("Mỗi âm tiết lời ca cần có nội dung và event ID.")
                    event_ids = tuple(value.strip() for value in event_values.split(",") if value.strip())
                    verse_value = row.get("verse")
                    if verse_value is None or not str(verse_value).strip():
                        raise ValueError(
                            f"Âm tiết {text_value!r} chưa có số phiên khúc xác nhận; "
                            "không tự mặc định thành phiên khúc 1."
                        )
                    lyric_anchors.append(LyricAnchor(
                        text=text_value,
                        verse_number=int(verse_value),
                        event_ids=event_ids,
                        syllabic=str(row.get("syllabic", "single")),
                    ))

                chord_anchors = []
                for row in chord_editor.to_dict(orient="records"):
                    chord_text = str(row.get("chord", "")).strip()
                    event_id = str(row.get("event_id", "")).strip()
                    if not chord_text and not event_id:
                        continue
                    if not chord_text or not event_id:
                        raise ValueError("Mỗi hợp âm cần ký hiệu và một event ID neo.")
                    if "," in event_id:
                        raise ValueError("Mỗi hợp âm chỉ được neo vào một event ID.")
                    chord_anchors.append(ChordAnchor(chord_text, event_id))

                with st.spinner("Đang kiểm tra event đã xác nhận, anchor lời/hợp âm và tạo MusicXML..."):
                    bridged_score = build_score_from_reviewed_music(
                        music_artifact,
                        title=score_title,
                        composer=score_composer,
                        part_name=score_part_name,
                        clefs=clefs_for_export,
                        time_signature=time_value,
                        key_signature=key_value,
                        time_signature_reviewed=time_reviewed,
                        key_signature_reviewed=key_reviewed,
                        lyric_anchors=tuple(lyric_anchors),
                        chord_anchors=tuple(chord_anchors),
                        lyrics_reviewed=lyrics_reviewed,
                        chords_reviewed=chords_reviewed,
                        source_name=uploaded.name,
                        reviewer_id=music_reviewer,
                    )
                    source_layout_mapping = build_source_layout_map(
                        analysis, music_artifact, bridged_score
                    )
                    st.session_state["source_layout_mapping"] = source_layout_mapping
                    st.session_state["source_layout_map_report"] = source_layout_mapping.to_dict()
                    if source_layout_mapping.status == "PASS":
                        bridged_score = attach_source_layout(bridged_score, source_layout_mapping)
                    bridged_musicxml = export_musicxml(bridged_score)
                    # Re-import once to verify that the generated interchange is readable.
                    verified_score = import_musicxml(bridged_musicxml)
                    if len(verified_score.measures) != len(bridged_score.measures):
                        raise MusicXMLCodecError("MusicXML round-trip changed the measure count.")
                st.session_state["canonical_score"] = bridged_score
                st.session_state["canonical_musicxml_bytes"] = bridged_musicxml
                st.session_state["canonical_musicxml_sha256"] = sha256(bridged_musicxml).hexdigest()
                st.session_state["canonical_musicxml_name"] = uploaded.name.rsplit(".", 1)[0] + "_ScoreFlow.musicxml"
                st.session_state["canonical_musicxml_source"] = "omr_bridge"
                st.session_state["canonical_musicxml_bridge_attestations"] = {
                    "lyrics_reviewed": lyrics_reviewed,
                    "chords_reviewed": chords_reviewed,
                }
                st.session_state.pop("canonical_score_render", None)
                st.session_state.pop("canonical_musicxml_review_attested", None)
                st.session_state.pop("canonical_musicxml_reviewer", None)
                st.success("Đã tạo MusicXML 4.0 và kiểm tra khả năng đọc lại. Tiếp tục ở Bước 4 để Semantic QA và render vector PDF.")
                st.rerun()
            except (MusicXMLBridgeError, MusicXMLCodecError, ValueError, TypeError, ZeroDivisionError) as exc:
                st.error(f"Chưa thể tạo MusicXML an toàn: {exc}")

    st.subheader("Bước 3 · Tải PDF trình chiếu 16:9")
    st.caption("Xuất trực tiếp từ ảnh nguồn; không cần OCR, OMR hoặc MusicXML.")
    presentation_modes = [
        "Giữ nguyên trang nguồn · 1 slide/trang",
        "Tách theo hệ thống khuông · 1 hệ thống/slide",
    ]
    if vector_profile and vector_profile.get("has_recognized_music_font"):
        presentation_modes.append("Giữ notation vector · 1 slide/trang")
    presentation_mode = st.radio(
        "Cách bố trí slide",
        presentation_modes,
        horizontal=False,
        key="presentation_export_mode",
    )
    if presentation_mode.startswith("Tách theo"):
        st.info(
            "ScoreFlow dùng vị trí hình học của các nhóm khuông để tách trang. "
            "Không di chuyển, thêm, xóa hay nhận dạng lại nốt nhạc. "
            "Nếu bản nhiều bè bị tách sai cụm, hãy quay lại chế độ giữ nguyên trang."
        )
    elif presentation_mode.startswith("Giữ notation vector"):
        st.info(
            "Giữ nguyên nội dung PDF dạng vector trên từng slide 16:9. "
            "Chế độ này không tái dàn lại lời/hợp âm và không tạo MusicXML."
        )
    else:
        st.info(
            "Giữ nguyên toàn bộ hình ảnh từng trang và căn vào khung 16:9. "
            "Đây là bản trình chiếu bảo toàn ảnh, không phải bản tái khắc vector."
        )
    if not presentation_mode.startswith("Giữ notation vector"):
        st.session_state.pop("presentation_vector_audit_report", None)
    try:
        if presentation_mode.startswith("Giữ notation vector"):
            presentation_pdf = export_vector_preserving_pdf(
                uploaded_bytes, source_name=uploaded.name
            )
            vector_report = audit_vector_preservation(uploaded_bytes, presentation_pdf)
            st.session_state["presentation_vector_audit_report"] = vector_report.to_dict()
            if vector_report.status == "FAIL":
                raise VectorPreservationError(
                    "Vector Preservation Gate báo FAIL: " + "; ".join(vector_report.notes)
                )
            suffix = "_ScoreFlow_16x9_Vector.pdf"
        elif presentation_mode.startswith("Tách theo"):
            presentation_pdf = export_staff_systems_presentation_pdf(analysis)
            suffix = "_ScoreFlow_16x9_Systems.pdf"
        else:
            presentation_pdf = export_source_preserving_pdf(analysis)
            suffix = "_ScoreFlow_16x9.pdf"
        output_page_count = count_pdf_pages(presentation_pdf)
        st.session_state["presentation_pdf_bytes"] = presentation_pdf
        st.session_state["presentation_pdf_name"] = uploaded.name.rsplit(".", 1)[0] + suffix
    except (PresentationExportError, VectorPreservationError) as exc:
        st.error(f"Không thể xuất PDF: {exc}")
    else:
        output_name = uploaded.name.rsplit(".", 1)[0] + suffix
        vector_report = st.session_state.get("presentation_vector_audit_report")
        if presentation_mode.startswith("Giữ notation vector") and vector_report:
            if vector_report.get("status") == "PASS":
                st.success(
                    f"Vector Preservation Gate: PASS · "
                    f"{vector_report.get('recognized_music_glyph_count', 0)} glyph nhạc được đối chiếu."
                )
            else:
                st.warning(
                    "PDF đã xuất nhưng kiểm định notation ở trạng thái REVIEW: "
                    + "; ".join(vector_report.get("notes", []))
                )
        else:
            st.success(
                f"Đã tạo PDF trình chiếu: {output_page_count} slide · tỷ lệ 16:9."
            )
        st.caption("Xem trước slide đầu của file PDF kết quả:")
        try:
            preview_png = render_pdf_preview(presentation_pdf)
            show_image_preview(preview_png, "PDF đầu ra · slide 1 · 16:9")
        except PresentationExportError as exc:
            st.warning(f"PDF đã được tạo nhưng không thể dựng ảnh xem trước: {exc}")
        # Preview failure must never hide a valid, downloadable PDF.
        st.download_button(
            "Tải PDF trình chiếu 16:9",
            data=presentation_pdf,
            file_name=output_name,
            mime="application/pdf",
            type="primary",
        )

st.divider()
st.subheader("Bước 4 · Tái khắc PDF vector 16:9")
st.caption(
    "ScoreFlow tự dùng MusicXML đã tạo từ OMR hoặc đã nạp trước đó trong phiên làm việc. "
    "Bạn không cần upload lại file. Chỉ mở phần thay thế khi muốn dùng một MusicXML khác. "
    "Đầu ra giữ nguyên các event, pitch, duration, lyric và quan hệ notation trong canonical score. "
    "OMR JSON vẫn chỉ là dữ liệu ứng viên; cần chuyển đổi và kiểm duyệt riêng trước khi tạo MusicXML. "
    "PDF xuất từ ảnh nguồn ở Bước 3 là luồng bảo toàn ảnh riêng, không phải bản tái khắc."
)
canonical_musicxml_bytes = st.session_state.get("canonical_musicxml_bytes")
canonical_musicxml_name = st.session_state.get("canonical_musicxml_name", "ScoreFlow.musicxml")
score_xml_upload = None
if canonical_musicxml_bytes:
    musicxml_source = st.session_state.get("canonical_musicxml_source")
    if musicxml_source == "omr_bridge":
        st.success("Đã có MusicXML 4.0 tạo từ OMR đã kiểm duyệt ở bước trên. Bước 4 sẽ sử dụng trực tiếp file này.")
    else:
        st.success(f"Đang sử dụng MusicXML trong phiên làm việc: {canonical_musicxml_name}")
    st.caption("Bạn có thể tiếp tục Semantic QA và tái khắc ngay bên dưới.")
    with st.expander("Thay bằng một file MusicXML khác (không bắt buộc)", expanded=False):
        score_xml_upload = st.file_uploader(
            "Chọn MusicXML thay thế",
            type=["musicxml", "xml"],
            accept_multiple_files=False,
            key="canonical_musicxml_upload",
            help="Chỉ dùng khi bạn muốn thay MusicXML hiện tại. Profile hỗ trợ MusicXML 4.0 score-partwise, một part.",
        )
else:
    st.info("Chưa có MusicXML trong phiên. Tải file đã kiểm duyệt tại đây hoặc quay lại bước OMR để tạo MusicXML.")
    score_xml_upload = st.file_uploader(
        "Tải MusicXML đã kiểm duyệt",
        type=["musicxml", "xml"],
        accept_multiple_files=False,
        key="canonical_musicxml_upload",
        help="Hỗ trợ MusicXML 4.0 score-partwise, một part.",
    )

score_xml_hash = st.session_state.get("canonical_musicxml_sha256")
if score_xml_upload is not None:
    score_xml_bytes = score_xml_upload.getvalue()
    score_xml_hash = sha256(score_xml_bytes).hexdigest()
    if st.session_state.get("canonical_musicxml_sha256") != score_xml_hash:
        st.session_state.pop("canonical_score", None)
        st.session_state.pop("canonical_score_render", None)
        st.session_state.pop("unsupported_musicxml_bytes", None)
        st.session_state.pop("unsupported_musicxml_name", None)
        st.session_state.pop("direct_verovio_preview", None)
        st.session_state.pop("direct_verovio_preview_report", None)
        st.session_state.pop("canonical_musicxml_review_attested", None)
        st.session_state.pop("canonical_musicxml_reviewer", None)
        st.session_state.pop("canonical_musicxml_bridge_attestations", None)
        st.session_state.pop("source_layout_mapping", None)
        st.session_state.pop("source_layout_map_report", None)
        st.session_state["canonical_musicxml_sha256"] = score_xml_hash
        st.session_state["canonical_musicxml_bytes"] = score_xml_bytes
        st.session_state["canonical_musicxml_name"] = score_xml_upload.name
        st.session_state["canonical_musicxml_source"] = "external_upload"

    if st.button("Đọc và kiểm tra MusicXML", key="load_canonical_musicxml"):
        try:
            with st.spinner("Đang nạp MusicXML vào canonical domain model..."):
                score = import_musicxml(score_xml_bytes)
                st.session_state["canonical_score"] = score
                st.session_state["canonical_musicxml_bytes"] = score_xml_bytes
                st.session_state.pop("canonical_score_render", None)
                st.session_state.pop("unsupported_musicxml_bytes", None)
                st.session_state.pop("unsupported_musicxml_name", None)
                st.session_state.pop("direct_verovio_preview", None)
                st.session_state.pop("direct_verovio_preview_report", None)
        except UnsupportedMusicXMLFeature as exc:
            st.session_state.pop("canonical_score", None)
            st.session_state["unsupported_musicxml_bytes"] = score_xml_bytes
            st.session_state["unsupported_musicxml_name"] = score_xml_upload.name
            st.error(f"MusicXML có ngữ nghĩa chưa được hỗ trợ trong canonical model: {exc}")
        except MusicXMLCodecError as exc:
            st.session_state.pop("canonical_score", None)
            st.session_state.pop("unsupported_musicxml_bytes", None)
            st.session_state.pop("direct_verovio_preview", None)
            st.error(f"MusicXML không hợp lệ: {exc}")
        except (ValueError, TypeError, OSError) as exc:
            st.session_state.pop("canonical_score", None)
            st.error(f"Không thể nạp MusicXML: {exc}")

        unsupported_xml = st.session_state.get("unsupported_musicxml_bytes")
        if unsupported_xml:
            st.warning(
                "Canonical ScoreFlow chưa mô hình hóa toàn bộ cấu trúc của file. "
                "Có thể tạo bản xem trước trực tiếp bằng Verovio; bản này luôn REVIEW, "
                "không thay thế semantic QA và không được gắn RELEASE_READY."
            )
            if st.button(
                "Tạo Verovio source preview · REVIEW",
                key="render_unsupported_musicxml_preview",
            ):
                try:
                    with st.spinner("Đang render trực tiếp MusicXML gốc bằng Verovio..."):
                        preview_pdf, preview_report = render_musicxml_source_preview(unsupported_xml)
                        preview_qa = inspect_rendered_pdf(preview_pdf, expected_lyrics=())
                        preview_report["pdf_visual_qa"] = preview_qa
                        preview_report["release_ready"] = False
                        st.session_state["direct_verovio_preview"] = preview_pdf
                        st.session_state["direct_verovio_preview_report"] = preview_report
                except (RuntimeError, ValueError, OSError) as exc:
                    st.error(f"Verovio không thể tạo source preview: {exc}")
            direct_preview = st.session_state.get("direct_verovio_preview")
            direct_preview_report = st.session_state.get("direct_verovio_preview_report")
            if direct_preview and direct_preview_report:
                st.warning("Đây là source preview có watermark REVIEW; canonical semantic validation chưa chạy.")
                st.json(direct_preview_report)
                try:
                    direct_preview_png = render_pdf_preview(direct_preview)
                    show_image_preview(direct_preview_png, "Verovio direct source preview · REVIEW")
                except PresentationExportError as exc:
                    st.warning(f"Không thể xem trước trang đầu: {exc}")
                safe_base = st.session_state.get("unsupported_musicxml_name", "source.musicxml").rsplit(".", 1)[0]
                st.download_button(
                    "Tải Verovio source preview · REVIEW",
                    data=direct_preview,
                    file_name=safe_base + "_Verovio_Source_REVIEW.pdf",
                    mime="application/pdf",
                    key="download_direct_verovio_source_preview",
                )

canonical_musicxml_bytes = st.session_state.get("canonical_musicxml_bytes")
if canonical_musicxml_bytes:
    st.download_button(
        "Tải MusicXML 4.0 đã tạo / đã nạp",
        data=canonical_musicxml_bytes,
        file_name=st.session_state.get("canonical_musicxml_name", "ScoreFlow.musicxml"),
        mime="application/vnd.recordare.musicxml+xml",
        key="download_canonical_musicxml",
    )

rendered = None
canonical_score = st.session_state.get("canonical_score")
source_layout_report_for_ui = st.session_state.get("source_layout_map_report")
if source_layout_report_for_ui:
    if source_layout_report_for_ui.get("status") == "PASS":
        st.success("Source Layout Map PASS: các measure đã được nối với hệ thống khuông nguồn.")
    else:
        st.warning("Source Layout Map REVIEW: chưa thể xác nhận đầy đủ điểm ngắt hệ thống khuông nguồn.")
    st.json(source_layout_report_for_ui)
if canonical_score is not None:
    canonical_events = [
        event for measure in canonical_score.measures for event in measure.events
    ]
    canonical_lyrics = [
        lyric for measure in canonical_score.measures
        for event in measure.events for lyric in event.lyrics
    ]
    validation = validate_score(canonical_score)
    metric_cols = st.columns(4)
    metric_cols[0].metric("Measures", len(canonical_score.measures))
    metric_cols[1].metric("Notes / rests", len(canonical_events))
    metric_cols[2].metric("Lyrics", len(canonical_lyrics) + len(canonical_score.lyric_spans))
    metric_cols[3].metric("Semantic QA", validation.status)
    st.write({
        "Title": canonical_score.title or "(không có title)",
        "Composer": canonical_score.composer or "(không có composer)",
        "Part": canonical_score.part_name or canonical_score.part_id or "P1",
        "Source SHA-256": canonical_score.source_sha256 or "(không có)",
        "Clefs": {
            str(staff): f"{clef.sign.value} line {clef.line}"
            for staff, clef in canonical_score.clefs.items()
        },
    })
    if validation.status == "PASS":
        st.success("Semantic QA PASS trong phạm vi validator hiện tại.")
    elif validation.status == "REVIEW":
        st.warning(
            "Score có quan hệ chưa được xác nhận. ScoreFlow chỉ tạo preview có watermark REVIEW, "
            "không gắn nhãn release-ready."
        )
        st.json([{
            "code": issue.code,
            "severity": issue.severity,
            "message": issue.message,
            "event_ids": list(issue.event_ids),
        } for issue in validation.issues])
    else:
        st.error("Semantic QA FAIL. Không cho phép render hoặc tải PDF.")

    reviewer_id = st.text_input(
        "Mã người kiểm duyệt bản nhạc",
        key="canonical_musicxml_reviewer",
        placeholder="Ví dụ: reviewer-01",
        help="Ghi nhận người chịu trách nhiệm đối chiếu nốt, nhịp, lời ca và ký hiệu với bản nguồn.",
    )
    review_attested = st.checkbox(
        "Tôi đã đối chiếu MusicXML với bản nguồn và xác nhận nội dung âm nhạc",
        key="canonical_musicxml_review_attested",
        help="Đây là xác nhận của người dùng, không phải kết quả tự động của OMR hoặc Semantic QA.",
    )
    if validation.status != "FAIL" and st.button(
        "Dàn trang và tạo PDF vector 16:9",
        type="primary",
        key="render_canonical_score",
        disabled=not (review_attested and reviewer_id.strip()),
    ):
        try:
            with st.spinner("Đang đo font, bố trí lyrics theo note anchors và render vector PDF..."):
                rendered_artifact = render_score_pdf(canonical_score)
                expected_lyrics = tuple(
                    lyric.text
                    for measure in canonical_score.measures
                    for event in measure.events
                    for lyric in event.lyrics
                ) + tuple(span.text for span in canonical_score.lyric_spans)
                expected_chords = tuple(
                    chord.text
                    for measure in canonical_score.measures
                    for chord in measure.chords
                )
                visual_qa = inspect_rendered_pdf(
                    rendered_artifact.pdf_bytes,
                    expected_lyrics=expected_lyrics,
                    expected_chords=expected_chords,
                    expected_system_count=rendered_artifact.report.get("system_count"),
                    expected_systems_per_page=rendered_artifact.report.get("systems_per_page"),
                )
                rendered_artifact.report["pdf_visual_qa"] = visual_qa
                source_layout_report = st.session_state.get("source_layout_map_report")
                source_layout_required = (
                    st.session_state.get("canonical_musicxml_source") == "omr_bridge"
                )
                source_layout_pass = (
                    not source_layout_required
                    or bool(source_layout_report and source_layout_report.get("status") == "PASS")
                )
                rendered_artifact.report["source_layout_map"] = (
                    source_layout_report or {"status": "NOT_REQUIRED"}
                )
                rendered_artifact.report["human_review_attestation"] = {
                    "confirmed": True,
                    "reviewer_id": reviewer_id.strip(),
                    "musicxml_sha256": score_xml_hash or st.session_state.get("canonical_musicxml_sha256", ""),
                }
                rendered_artifact.report["release_ready"] = (
                    rendered_artifact.report["status"] == "PASS"
                    and review_attested
                    and bool(reviewer_id.strip())
                    and visual_qa.get("release_ready") is True
                    and source_layout_pass
                    and rendered_artifact.report.get("layout_status") == "PASS"
                )
                if not visual_qa.get("release_ready"):
                    rendered_artifact.report.setdefault("release_blockers", []).append(
                        "Independent PDF visual QA did not PASS."
                    )
                if not source_layout_pass:
                    rendered_artifact.report.setdefault("release_blockers", []).append(
                        "Source Layout Map is REVIEW; source-system layout is not verified."
                    )
                if rendered_artifact.report.get("layout_status") != "PASS":
                    rendered_artifact.report.setdefault("release_blockers", []).append(
                        "Layout authority is REVIEW; no verified source-system break map is available."
                    )
                rendered_artifact.report["preview_only"] = not rendered_artifact.report["release_ready"]
                st.session_state["canonical_score_render"] = rendered_artifact
        except EngravingError as exc:
            st.session_state.pop("canonical_score_render", None)
            st.error(f"Không thể tái khắc an toàn: {exc}")
        except (ValueError, TypeError, OSError) as exc:
            st.session_state.pop("canonical_score_render", None)
            st.error(f"Renderer không thể hoàn tất: {exc}")

    rendered = st.session_state.get("canonical_score_render")
    if rendered is not None:
        report = rendered.report
        if report["release_ready"]:
            st.success(
                f"PDF vector đã sẵn sàng: {report['page_count']} trang · "
                f"{report['system_count']} systems · Semantic hash preserved."
            )
            pdf_label = "Tải PDF bản nhạc vector 16:9"
        else:
            st.warning(
                f"Đã tạo preview REVIEW: {report['page_count']} trang. "
                "File có watermark REVIEW và không được đánh dấu release-ready."
            )
            pdf_label = "Tải PDF preview REVIEW 16:9"
        show_image_preview(
            rendered.preview_png,
            "Trang đầu — Python-native vector engraving",
        )
        st.json(report)
        source_musicxml_name = (
            score_xml_upload.name if score_xml_upload
            else st.session_state.get("canonical_musicxml_name", "scoreflow.musicxml")
        )
        base_name = source_musicxml_name.rsplit(".", 1)[0]
        st.download_button(
            pdf_label,
            data=rendered.pdf_bytes,
            file_name=base_name + "_ScoreFlow_Vector_16x9.pdf",
            mime="application/pdf",
            type="primary" if report["release_ready"] else "secondary",
        )
        st.download_button(
            "Tải báo cáo Engraving JSON",
            data=json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8"),
            file_name=base_name + "_engraving_report.json",
            mime="application/json",
        )

st.divider()
st.subheader("Benchmark renderer · Python-native vs Verovio")
st.caption(
    "Benchmark dùng cùng canonical score và MusicXML. Không tự chọn renderer; "
    "cần so sánh PDF thực tế và rà soát ký hiệu âm nhạc trước khi quyết định."
)
if canonical_score is not None and canonical_musicxml_bytes and st.button(
    "Chạy benchmark hai renderer", key="run_renderer_benchmark"
):
    expected_lyrics_for_benchmark = tuple(
        lyric.text
        for measure in canonical_score.measures
        for event in measure.events
        for lyric in event.lyrics
    ) + tuple(span.text for span in canonical_score.lyric_spans)
    with st.spinner("Đang render cùng một bản nhạc trên các backend khả dụng..."):
        st.session_state["renderer_benchmark_report"] = benchmark_renderers(
            canonical_score, canonical_musicxml_bytes,
            expected_lyrics=expected_lyrics_for_benchmark,
        )
benchmark_report = st.session_state.get("renderer_benchmark_report")
if benchmark_report:
    st.json(benchmark_report)

process_text = st.session_state.get("text_recognition_artifact")
process_music = st.session_state.get("music_recognition_artifact")
process_score = st.session_state.get("canonical_score")
process_render = st.session_state.get("canonical_score_render")
process_source_map = st.session_state.get("source_layout_map_report")
process_statuses = {
    "source_metadata": (
        "PASS" if process_text and any(
            span.role in {TextRole.TITLE, TextRole.COMPOSER}
            and span.status is RecognitionStatus.CONFIRMED for span in process_text.spans
        ) else
        "REVIEW" if process_text and any(
            span.role in {TextRole.TITLE, TextRole.COMPOSER} for span in process_text.spans
        ) else "NOT_CONNECTED"
    ),
    "source_preprocess": (
        "PENDING" if analysis is None else
        "PASS" if analysis.staff_detection_status == "PASS" else "REVIEW"
    ),
    "knowledge_research": "NOT_CONNECTED",
    "omr": (
        "PENDING" if process_music is None else
        "PASS" if process_music.candidates and all(
            item.status is not RecognitionStatus.REVIEW for item in process_music.candidates
        ) else "REVIEW"
    ),
    "lyrics_ocr": (
        "PENDING" if process_text is None else
        "PASS" if (
            [span for span in process_text.spans if span.role is TextRole.LYRIC]
            and all(
                span.status is not RecognitionStatus.REVIEW
                for span in process_text.spans if span.role is TextRole.LYRIC
            )
        ) else "REVIEW"
    ),
    "omr_rest_reconciliation": "NOT_CONNECTED",
    "section_lyric_normalization": "NOT_CONNECTED",
    "source_metadata_apply": "NOT_CONNECTED",
    "chord_ocr": (
        "PENDING" if process_text is None else
        "PASS" if any(
            span.role is TextRole.CHORD and span.status is RecognitionStatus.CONFIRMED
            for span in process_text.spans
        ) and all(
            span.status is not RecognitionStatus.REVIEW
            for span in process_text.spans if span.role is TextRole.CHORD
        ) else
        "REVIEW" if any(span.role is TextRole.CHORD for span in process_text.spans)
        else "NOT_CONNECTED"
    ),
    "typography_resolution": "NOT_CONNECTED",
    "reconciliation": (
        "REVIEW" if st.session_state.get("anchor_proposal_artifact") is not None
        else "NOT_CONNECTED"
    ),
    "layout": (
        "REVIEW" if process_score is None and st.session_state.get("unsupported_musicxml_bytes") else
        "PENDING" if process_score is None else
        "PASS" if process_score.systems or (process_source_map and process_source_map.get("status") == "PASS")
        else "REVIEW"
    ),
    "musicxml_qa": (
        validate_score(process_score).status if process_score is not None else
        "REVIEW" if st.session_state.get("unsupported_musicxml_bytes") else "PENDING"
    ),
    "musicxml_theory_qa": "NOT_CONNECTED",
    "musicxml_integrity_qa": (
        "PENDING" if process_render is None else
        "PASS" if process_render.report.get("semantic_hash_preserved") is True
        else "FAIL"
    ),
    "render_pdf": (
        "PASS" if process_render is not None and process_render.report.get("release_ready") else
        "REVIEW" if process_render is not None or st.session_state.get("direct_verovio_preview") else
        "PENDING"
    ),
    "pdf_visual_qa": (
        process_render.report.get("pdf_visual_qa", {}).get("status", "REVIEW")
        if process_render is not None else
        st.session_state.get("direct_verovio_preview_report", {}).get("pdf_visual_qa", {}).get("status", "PENDING")
    ),
    "independent_validator": "NOT_CONNECTED",
    "knowledge_curator": "NOT_CONNECTED",
}
st.divider()
st.subheader("Gói đầu ra · Tải các kết quả trong một lần")
st.caption(
    "Gói ZIP gom các tệp đã tạo trong phiên hiện tại. Có thể là gói một phần; "
    "manifest ghi rõ tệp có mặt và trạng thái QA. Tải gói không xóa dữ liệu phiên "
    "và không thay thế bước kiểm duyệt nội dung âm nhạc."
)
package_artifacts = []
package_stem = "ScoreFlow"
package_artifacts.append({
    "file_name": "process_log.json",
    "data": json.dumps(
        list(session_process_log(process_statuses)),
        ensure_ascii=False,
        indent=2,
    ).encode("utf-8"),
    "mime": "application/json",
    "role": "process_log",
})
text_for_package = st.session_state.get("text_recognition_artifact")
if text_for_package is not None:
    package_artifacts.append({
        "file_name": "text_recognition.json",
        "data": json.dumps(text_for_package.to_dict(), ensure_ascii=False, indent=2).encode("utf-8"),
        "mime": "application/json",
        "role": "text_recognition_evidence",
    })
music_for_package = st.session_state.get("music_recognition_artifact")
if music_for_package is not None:
    package_artifacts.append({
        "file_name": "music_recognition.json",
        "data": json.dumps(music_for_package.to_dict(), ensure_ascii=False, indent=2).encode("utf-8"),
        "mime": "application/json",
        "role": "music_recognition_evidence",
    })
anchor_proposals_for_package = st.session_state.get("anchor_proposal_artifact")
if anchor_proposals_for_package is not None:
    package_artifacts.append({
        "file_name": "anchor_proposals.json",
        "data": json.dumps(
            anchor_proposals_for_package.to_dict(), ensure_ascii=False, indent=2
        ).encode("utf-8"),
        "mime": "application/json",
        "role": "review_only_anchor_proposals",
    })
if process_source_map:
    package_artifacts.append({
        "file_name": "source_layout_map.json",
        "data": json.dumps(process_source_map, ensure_ascii=False, indent=2).encode("utf-8"),
        "mime": "application/json",
        "role": "source_layout_evidence",
    })
vector_report_for_package = st.session_state.get("presentation_vector_audit_report")
if vector_report_for_package:
    package_artifacts.append({
        "file_name": "vector_preservation_qa.json",
        "data": json.dumps(vector_report_for_package, ensure_ascii=False, indent=2).encode("utf-8"),
        "mime": "application/json",
        "role": "vector_preservation_qa",
    })
presentation_bytes = st.session_state.get("presentation_pdf_bytes")
if presentation_bytes:
    package_artifacts.append({
        "file_name": st.session_state.get("presentation_pdf_name", "ScoreFlow_Presentation.pdf"),
        "data": presentation_bytes,
        "mime": "application/pdf",
        "role": "presentation_pdf",
    })
if canonical_musicxml_bytes and st.session_state.get("canonical_score") is not None:
    package_artifacts.append({
        "file_name": canonical_musicxml_name,
        "data": canonical_musicxml_bytes,
        "mime": "application/vnd.recordare.musicxml+xml",
        "role": "canonical_musicxml",
    })
if benchmark_report:
    package_artifacts.append({
        "file_name": "renderer_benchmark.json",
        "data": json.dumps(benchmark_report, ensure_ascii=False, indent=2).encode("utf-8"),
        "mime": "application/json",
        "role": "renderer_benchmark",
    })
direct_preview_for_package = st.session_state.get("direct_verovio_preview")
direct_preview_report_for_package = st.session_state.get("direct_verovio_preview_report")
if direct_preview_for_package:
    package_artifacts.append({
        "file_name": "Verovio_Source_REVIEW.pdf",
        "data": direct_preview_for_package,
        "mime": "application/pdf",
        "role": "direct_source_review_preview",
    })
if direct_preview_report_for_package:
    package_artifacts.append({
        "file_name": "verovio_source_preview_report.json",
        "data": json.dumps(direct_preview_report_for_package, ensure_ascii=False, indent=2).encode("utf-8"),
        "mime": "application/json",
        "role": "direct_source_preview_report",
    })
if rendered is not None:
    package_artifacts.append({
        "file_name": "ScoreFlow_Vector_16x9.pdf",
        "data": rendered.pdf_bytes,
        "mime": "application/pdf",
        "role": "vector_pdf",
    })
    package_artifacts.append({
        "file_name": "engraving_report.json",
        "data": json.dumps(rendered.report, ensure_ascii=False, indent=2).encode("utf-8"),
        "mime": "application/json",
        "role": "engraving_qa_report",
    })
if analysis is not None:
    package_artifacts.append({
        "file_name": "source_analysis.json",
        "data": json.dumps(analysis.to_dict(), ensure_ascii=False, indent=2).encode("utf-8"),
        "mime": "application/json",
        "role": "source_analysis",
    })
if package_artifacts:
    package_gates = {}
    package_blockers = []
    if vector_report_for_package:
        package_gates["vector_preservation"] = vector_report_for_package.get("status") == "PASS"
    if rendered is not None:
        package_gates["semantic_qa"] = rendered.report.get("status") == "PASS"
        package_gates["human_review_attestation"] = bool(
            rendered.report.get("human_review_attestation", {}).get("confirmed")
            and rendered.report.get("human_review_attestation", {}).get("reviewer_id")
        )
        package_gates["pdf_visual_qa"] = rendered.report.get("pdf_visual_qa", {}).get("status") == "PASS"
        source_map_status = rendered.report.get("source_layout_map", {}).get("status")
        package_gates["source_layout_map"] = source_map_status in {"PASS", "NOT_REQUIRED"}
        package_gates["layout_authority"] = rendered.report.get("layout_status") == "PASS"
        if not rendered.report.get("release_ready"):
            package_blockers.append("Vector PDF is not release-ready.")
    else:
        package_blockers.append("No vector PDF QA result is available in this session.")
    try:
        package_bytes, package_manifest = build_output_package(
            package_artifacts,
            package_stem=package_stem,
            quality_gates=package_gates,
            blockers=package_blockers,
        )
        st.info(
            f"Gói hiện có {len(package_artifacts)} tệp · trạng thái {package_manifest['status']}. "
            "Không có tệp nào bị xóa sau khi tải."
        )
        st.download_button(
            "Tải gói ScoreFlow ZIP",
            data=package_bytes,
            file_name="ScoreFlow_Output_Package.zip",
            mime="application/zip",
            type="primary",
            key="download_scoreflow_output_package",
        )
    except (TypeError, ValueError, OSError, RuntimeError) as exc:
        st.error(f"Không thể tạo gói đầu ra: {exc}")
else:
    st.info("Chưa có đầu ra để đóng gói. Hãy phân tích nguồn hoặc nạp MusicXML trước.")

with st.expander("Process Log · Multi-Agent DAG (19 công đoạn)", expanded=False):
    st.caption(
        "Text/Lyric, Chord và OMR chạy độc lập; reconciliation hiện chưa được nối thành worker tự động. "
        "Trạng thái dựa trên artifact thật trong phiên. NOT_CONNECTED nghĩa là worker "
        "chuyên biệt chưa được nối; không được coi là PASS."
    )
    st.dataframe(
        list(session_process_log(process_statuses)),
        use_container_width=True,
        hide_index=True,
    )

with st.sidebar:
    st.header("ScoreFlow")
    st.write("Kiến trúc: Python-native")
    st.write("Source Analyzer: đã triển khai")
    st.write("Text Recognition Agent: đã có pipeline review-first")
    st.write("Music Recognition Agent: JSON bridge + human review")
    st.write("Text OCR/lyrics: candidate only, cần xác nhận")
    st.write("PDF trình chiếu 16:9: khả dụng sau phân tích nguồn")
    st.write("PDF vector: renderer khả dụng, yêu cầu MusicXML đã kiểm duyệt")
    st.write("PDF → MusicXML tự động: chưa khả dụng")
    st.write("OCR: runtime tùy chọn")
    st.write("OMR: cần JSON engine ngoài hoặc HOMR CLI độc lập")

st.divider()
st.header("Công cụ kỹ thuật · Flag Lab")
st.caption("Flag Lab tự nạp Bravura và metadata SMuFL đi kèm ScoreFlow; người dùng không cần tải font.")
try:
    flag_metadata = validate_font_assets()
    st.success(f"Font sẵn sàng: Bravura {flag_metadata.get('fontVersion')} · SMuFL anchors loaded")
    flag_col1, flag_col2 = st.columns(2)
    with flag_col1:
        flag_staff_space = st.slider("Khoảng cách staff space (px)", 8, 24, 14, key="flag_staff_space")
    with flag_col2:
        flag_scale = st.selectbox("Tỷ lệ hiển thị", [1.0, 1.25, 1.5, 2.0], index=0, key="flag_scale")
    flag_renderer = FlagRenderer()
    flag_png = flag_renderer.render_png(flag_staff_space, flag_scale)
    show_image_preview(flag_png, "Bravura SMuFL flags — stem hướng lên và hướng xuống")
    st.download_button(
        "Tải ảnh kiểm tra PNG",
        data=flag_png,
        file_name="scoreflow_flag_lab.png",
        mime="image/png",
    )
except (FontAssetError, ValueError, OSError) as exc:
    st.error(f"Font Engine chưa sẵn sàng: {exc}")
