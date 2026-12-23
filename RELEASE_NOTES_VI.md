# ScoreFlow Community Cloud 1.6.0

## Mục tiêu release

Đóng gói riêng để deploy trực tiếp lên Streamlit Community Cloud thông qua GitHub repository. Đây là repo-ready package, chưa phải app đã được nghiệm thu live trên URL.

## Thay đổi chính

- Tối ưu package cho Streamlit Community Cloud; `app.py` nằm tại repository root.
- Chọn Python 3.11 trong Advanced settings khi tạo app.
- `packages.txt` cài OpenJDK 21, fontconfig, fonts Noto/Liberation, libcairo2 và `libgl1` cho OpenCV.
- Pin Streamlit 1.60.0, Score Reader 0.2.5 và Verovio 6.5.0.
- Pin protobuf 4.25.8 và NumPy 1.26.4 để tương thích với TensorFlow 2.15.1; pin OpenCV 4.11.0.86 để tránh yêu cầu NumPy 2.x.
- Score Reader thực hiện OMR cho PDF/ảnh; Verovio render MusicXML thành SVG/PDF vector.
- Giao diện Cloud chỉ cung cấp Auto, Verovio và Python Vector; không hiển thị MuseScore/LilyPond.
- Format 2026 yêu cầu Verovio; Python fallback hiện hỗ trợ Format 2027/Standard.
- Giới hạn mặc định 50 MB tổng upload và 12 trang OMR/lượt; có thể chỉnh qua Streamlit Secrets.
- Không đóng gói các bản nhạc source riêng của người dùng vào repository để tránh công khai nhạc riêng khi push GitHub.
- Thêm GitHub Actions workflow để cài dependency trên Python 3.11, chạy `pip check`, smoke-test import và compile entrypoints.

## Deploy

Xem `DEPLOY_TO_STREAMLIT_CLOUD_VI.md`. Streamlit Community Cloud cần GitHub repository và chọn Python 3.11 ở Advanced settings. `runtime.txt` không được dùng làm cơ chế chọn phiên bản Python trong hướng dẫn này.

## Trạng thái kiểm thử

- Python syntax compile trước khi deploy: PASS.
- Dependency install + pip check trên Python 3.11: PASS.
- OpenCV `cv2` import + load `libGL.so.1` sau cài `libgl1`: đang được xác minh bằng GitHub Actions.
- OMR live inference trên Streamlit Community Cloud: chưa nghiệm thu.
- Verovio live render trên Streamlit Community Cloud: chưa nghiệm thu.
- Streamlit UI/browser test trên URL thực tế: chưa nghiệm thu.

Chỉ xem deployment hoàn tất sau khi GitHub Actions xanh và kiểm thử thực tế upload MusicXML, ảnh/PDF một trang, PDF nhiều trang, rồi kiểm tra MusicXML/PDF và render report tải xuống.
