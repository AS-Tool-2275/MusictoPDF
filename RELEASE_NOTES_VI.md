# ScoreFlow Community Cloud 1.6.0

## Mục tiêu release

Đóng gói riêng để deploy trực tiếp lên Streamlit Community Cloud thông qua GitHub repository. Đây là repo-ready package, chưa phải app đã được publish thành URL.

## Thay đổi chính

- Tối ưu package cho Streamlit Community Cloud; `app.py` nằm tại repository root.
- Bắt buộc chọn Python 3.11 trong Advanced settings khi tạo app.
- `packages.txt` cài OpenJDK 17+, fontconfig, fonts Noto/Liberation và libcairo2.
- Pin Streamlit 1.68.0, Score Reader 0.2.5 và Verovio 6.5.0.
- Score Reader thực hiện OMR cho PDF/ảnh; Verovio render MusicXML thành SVG/PDF vector.
- Giao diện Cloud chỉ cung cấp Auto, Verovio và Python Vector; không hiển thị MuseScore/LilyPond.
- Format 2026 yêu cầu Verovio; Python fallback hiện hỗ trợ Format 2027/Standard.
- Giới hạn mặc định 50 MB tổng upload và 12 trang OMR/lượt; có thể chỉnh qua Streamlit Secrets.
- Không đóng gói các bản nhạc source riêng của người dùng vào repository để tránh công khai nhạc riêng khi push GitHub.
- Thêm GitHub Actions workflow để kiểm tra cấu trúc, dependencies và diagnostics trên Python 3.11.

## Deploy

Xem `DEPLOY_TO_STREAMLIT_CLOUD_VI.md`. Streamlit Community Cloud cần GitHub repository và chọn Python 3.11 ở Advanced settings. `runtime.txt` không được dùng làm cơ chế chọn phiên bản Python trong hướng dẫn này.

## Trạng thái kiểm thử trong môi trường đóng gói

- Python syntax compile: PASS.
- Cloud repository smoke test: PASS.
- OMR live inference: chưa chạy trong môi trường đóng gói (Python hiện tại 3.13.5, không phải Python 3.11; Score Reader chưa cài tại đây).
- Verovio live render: chưa chạy trong môi trường đóng gói (Verovio chưa cài tại đây).
- Streamlit UI/browser test: chưa chạy trực tiếp trong phiên này.

GitHub Actions workflow sẽ cài Python 3.11 + Java 17 và kiểm tra Score Reader/Verovio sau khi repository được push. Sau đó cần chạy thử upload PDF/ảnh thực tế trên Community Cloud để xác nhận OMR và renderer trên hosting.
