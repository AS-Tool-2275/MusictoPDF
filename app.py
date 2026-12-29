"""ScoreFlow Streamlit entry point for the Python-native rebuild."""
from __future__ import annotations

from hashlib import sha256

import streamlit as st

from scoreflow.source import SourceAnalysisError, analyze_source

st.set_page_config(
    page_title="ScoreFlow",
    page_icon="🎼",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("ScoreFlow")
st.caption("Python-native music score source analysis")

st.info(
    "ScoreFlow giữ nguyên tệp nguồn và phân tích trên bản raster dẫn xuất. "
    "Nhận diện nốt nhạc, nhận diện lời ca và xuất PDF sẽ chỉ được bật sau khi "
    "các engine tương ứng vượt qua kiểm thử độc lập."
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
        st.session_state["selected_source_sha256"] = uploaded_sha256

    st.caption(f"Tệp đã chọn: {uploaded.name}")
    if st.button("Phân tích nguồn", type="primary"):
        try:
            with st.spinner("Đang kiểm tra tệp và phân tích cấu trúc trang..."):
                st.session_state["source_analysis"] = analyze_source(
                    uploaded_bytes,
                    uploaded.name,
                )
        except SourceAnalysisError as exc:
            st.session_state.pop("source_analysis", None)
            st.error(str(exc))
else:
    st.session_state.pop("source_analysis", None)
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
        with st.expander(
            f"Trang {page.source_page_number} — "
            f"{len(page.staff_groups)} nhóm khuông",
            expanded=(page.page_index == 0),
        ):
            st.image(page.png_bytes, caption=f"Raster trang {page.source_page_number}")
            st.write(
                {
                    "Kích thước ảnh": f"{page.pixel_width} × {page.pixel_height}",
                    "DPI": page.dpi,
                    "Góc xoay": page.rotation_degrees,
                    "Hash ảnh dẫn xuất": page.image_sha256,
                    "Ứng viên khuông": [item.to_dict() for item in page.staff_groups],
                }
            )

with st.sidebar:
    st.header("ScoreFlow")
    st.write("Kiến trúc: Python-native")
    st.write("Source Analyzer: đã triển khai")
    st.write("Music recognition: chưa phát hành")
    st.write("Lyrics recognition: chưa phát hành")
    st.write("Text-first engraving: chưa phát hành")
    st.write("PDF renderer: chưa phát hành")


st.divider()
st.header("Flag Lab — kiểm tra hình dáng móc")
st.caption(
    "Thử nghiệm glyph SMuFL từ font bạn cung cấp. Công cụ này hiện kiểm tra nốt đứng riêng; "
    "nhóm beam và căn anchor metadata đầy đủ sẽ được triển khai ở bước engraving tiếp theo."
)
font_file = st.file_uploader(
    "Tải font Bravura hoặc font tương thích SMuFL (.otf / .ttf)",
    type=["otf", "ttf"],
    key="scoreflow_flag_font",
)
if font_file is None:
    st.info("Hãy tải Bravura.otf để xem đúng hình dáng glyph móc đơn, kép, ba và bốn.")
else:
    from scoreflow.engraving.flags import FlagRenderer

    flag_col1, flag_col2 = st.columns(2)
    with flag_col1:
        flag_staff_space = st.slider("Khoảng cách staff space (px)", 8, 24, 14, key="flag_staff_space")
    with flag_col2:
        flag_scale = st.selectbox("Tỷ lệ hiển thị", [1.0, 1.25, 1.5, 2.0], index=0, key="flag_scale")
    try:
        flag_renderer = FlagRenderer(font_file.getvalue())
        flag_preview = flag_renderer.render_sheet(
            staff_space=flag_staff_space,
            dpi_scale=flag_scale,
        )
        st.image(flag_preview, caption="SMuFL flag glyphs — stem hướng lên và hướng xuống", use_container_width=True)
        st.download_button(
            "Tải ảnh kiểm tra PNG",
            data=flag_renderer.render_png(flag_staff_space, flag_scale),
            file_name="scoreflow_flag_lab.png",
            mime="image/png",
        )
    except (ValueError, OSError) as exc:
        st.error(f"Không thể render font: {exc}")
