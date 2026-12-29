"""ScoreFlow Streamlit entry point for the Python-native rebuild."""
from __future__ import annotations

from hashlib import sha256
import json

import streamlit as st

from scoreflow.source import SourceAnalysisError, analyze_source
from scoreflow.recognition import (
    PaddleTextOCRConfig,
    PaddleTextRecognitionAgent,
    TextRecognitionAgentConfig,
    render_text_overlay,
)
from scoreflow.engraving.font_manager import FontAssetError, validate_font_assets
from scoreflow.engraving.flags import FlagRenderer
from scoreflow.presentation import PresentationExportError, export_source_preserving_pdf, render_pdf_preview

st.set_page_config(
    page_title="ScoreFlow",
    page_icon="🎼",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("ScoreFlow")
st.caption("Python-native music score analysis and review-first text recognition")


@st.cache_resource(show_spinner=False)
def get_text_agent(device: str) -> PaddleTextRecognitionAgent:
    config = TextRecognitionAgentConfig(ocr=PaddleTextOCRConfig(device=device))
    return PaddleTextRecognitionAgent(config=config)


st.info(
    "ScoreFlow giữ nguyên tệp nguồn và phân tích trên bản raster dẫn xuất. "
    "Hiện đã có xuất PDF 16:9 bảo toàn hình ảnh trang nguồn. Nhận diện nốt/lời "
    "và dàn trang lại bản nhạc vẫn đang phát triển, chưa được bật."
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
    st.session_state.pop("selected_source_sha256", None)

analysis = st.session_state.get("source_analysis")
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
            st.image(page.png_bytes, caption=f"Raster trang {page.source_page_number}")
            st.write({
                "Kích thước ảnh": f"{page.pixel_width} × {page.pixel_height}",
                "DPI": page.dpi,
                "Góc xoay": page.rotation_degrees,
                "Hash ảnh dẫn xuất": page.image_sha256,
                "Ứng viên khuông": [item.to_dict() for item in page.staff_groups],
            })

    st.subheader("Nhận diện văn bản tiếng Việt — Text Recognition Agent")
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
                f"{exc} Cài runtime tùy chọn bằng lệnh: "
                "`python -m pip install -r requirements-recognition.txt`."
            )
        except (ValueError, OSError) as exc:
            st.error(f"Text Recognition Agent không thể hoàn tất: {exc}")

    text_artifact = st.session_state.get("text_recognition_artifact")
    if text_artifact is not None:
        st.success(
            f"Đã nhận diện {len(text_artifact.spans)} vùng chữ. "
            "Không có kết quả nào tự động được xác nhận."
        )
        artifact_summary = text_artifact.to_dict()
        st.json({
            "producer_id": artifact_summary["producer_id"],
            "span_count": artifact_summary["span_count"],
            "role_counts": artifact_summary["role_counts"],
            "status_counts": artifact_summary["status_counts"],
        })
        st.dataframe(artifact_summary["spans"], use_container_width=True, hide_index=True)
        for page in analysis.pages:
            overlay = render_text_overlay(page, text_artifact)
            st.image(
                overlay,
                caption=f"Trang {page.source_page_number} — vùng OCR và gợi ý semantic",
                use_container_width=True,
            )
        st.download_button(
            "Tải báo cáo Text Recognition JSON",
            data=json.dumps(text_artifact.to_dict(), ensure_ascii=False, indent=2).encode("utf-8"),
            file_name=uploaded.name.rsplit(".", 1)[0] + "_text_recognition.json",
            mime="application/json",
        )

    st.subheader("Xuất file kết quả")
    st.info(
        "Bản xuất hiện tại giữ nguyên từng trang nguồn và căn vừa vào khung 16:9. "
        "Đây là PDF trình chiếu bảo toàn hình ảnh, chưa phải bản nhạc được nhận diện "
        "và dàn trang lại từng nốt/lời."
    )
    try:
        presentation_pdf = export_source_preserving_pdf(analysis)
        output_name = uploaded.name.rsplit(".", 1)[0] + "_ScoreFlow_16x9.pdf"
        st.success(f"Đã tạo PDF trình chiếu: {len(analysis.pages)} trang · tỷ lệ 16:9.")
        st.caption("Xem trước trang đầu của file PDF kết quả:")
        preview_png = render_pdf_preview(presentation_pdf)
        st.image(preview_png, caption="PDF đầu ra · trang 1 · 16:9", output_format="PNG", use_container_width=True)
        st.download_button(
            "Tải PDF trình chiếu 16:9",
            data=presentation_pdf,
            file_name=output_name,
            mime="application/pdf",
            type="primary",
        )
    except PresentationExportError as exc:
        st.error(f"Không thể xuất PDF: {exc}")

with st.sidebar:
    st.header("ScoreFlow")
    st.write("Kiến trúc: Python-native")
    st.write("Source Analyzer: đã triển khai")
    st.write("Text Recognition Agent: đã có pipeline review-first")
    st.write("Music recognition: chưa phát hành")
    st.write("Text OCR/lyrics: candidate only, cần xác nhận")
    st.write("Text-first engraving: chưa phát hành")
    st.write("PDF 16:9 bảo toàn trang nguồn: đã triển khai")
    st.write("Music engraving PDF: chưa phát hành")

st.divider()
st.header("Flag Lab — kiểm tra hình dáng móc")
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
    st.image(flag_png, caption="Bravura SMuFL flags — stem hướng lên và hướng xuống", output_format="PNG", use_container_width=True)
    st.download_button(
        "Tải ảnh kiểm tra PNG",
        data=flag_png,
        file_name="scoreflow_flag_lab.png",
        mime="image/png",
    )
except (FontAssetError, ValueError, OSError) as exc:
    st.error(f"Font Engine chưa sẵn sàng: {exc}")
