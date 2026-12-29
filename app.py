"""ScoreFlow Streamlit entry point for the Python-native rebuild."""
from __future__ import annotations

import streamlit as st

st.set_page_config(
    page_title="ScoreFlow",
    page_icon="🎼",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.title("ScoreFlow")
st.caption("Python-native music score recognition and engraving")

st.info(
    "Nền tảng mới đang được xây dựng. Bản nhạc nguồn sẽ được giữ nguyên; "
    "các bước nhận diện và dàn trang chỉ được xác nhận khi vượt qua kiểm tra."
)

uploaded = st.file_uploader(
    "Tải bản nhạc nguồn lên",
    type=["pdf", "png", "jpg", "jpeg", "tif", "tiff"],
    accept_multiple_files=False,
)

if uploaded is not None:
    st.success(f"Đã nhận tệp: {uploaded.name}")
    st.caption(
        "Tệp hiện mới được tiếp nhận ở giao diện. Chưa chạy OMR/OCR hoặc "
        "tạo bản nhạc đầu ra trong milestone nền tảng này."
    )

with st.sidebar:
    st.header("ScoreFlow")
    st.write("Trạng thái: nền tảng Python-native")
    st.write("Renderer: chưa phát hành")
    st.write("Music recognition: chưa phát hành")
    st.write("Lyrics recognition: chưa phát hành")
