# ScoreFlow Community Cloud 1.6.0 / MusicXML QA Engine 2.1.0 – Test Report

## Môi trường đóng gói

- Python tại container hiện tại: 3.13.5.
- Java hiện tại: OpenJDK 21.0.12.
- Score Reader: không cài trong container đóng gói.
- Verovio: không cài trong container đóng gói.
- Streamlit: không chạy UI/browser trong container đóng gói.

## Kiểm tra đã chạy

- `python -m py_compile app.py streamlit_app.py core/*.py scripts/*.py`: PASS.
- `python scripts/package_smoke_test.py`: PASS.
- Kiểm tra cấu hình Cloud: Python 3.11; OpenJDK 21, libcairo2, libgl1; dependency pins cho Score Reader, Verovio, Partitura và music21.
- Kiểm tra source: giao diện Cloud không còn tùy chọn/cấu hình Audiveris, MuseScore hoặc LilyPond.
- Kiểm tra privacy: user-specific example MusicXML đã được loại khỏi package public/deploy; không đưa source sheet nhạc của người dùng lên GitHub.

## V2.1 MusicXML QA

- QA engine source: musicxml_qa.py.
- Unit tests: safe note-type inference, preserving non-standard duration, preserving hidden rests.
- GitHub Actions: cài dependencies, pip check, parser imports, compile và chạy unit tests; kết quả cuối sẽ được ghi sau khi workflow hoàn tất.

## Chưa thể nghiệm thu trong phiên này

- Live Score Reader OMR trên PDF scan.
- Live Verovio render SVG và PDF trên Linux Cloud runtime.
- Deploy Streamlit Community Cloud và kiểm tra URL thực tế (cần GitHub repository và workspace của người dùng).

## Các test cần chạy sau deploy

1. Sidebar báo Score Reader/Java sẵn sàng.
2. Sidebar báo Verovio 6.5.0 sẵn sàng.
3. Upload ảnh một trang để test OMR.
4. Upload PDF 2–4 trang và chọn trang.
5. Upload MusicXML/MXL để test bỏ qua OMR.
6. Tải PDF, MusicXML, OMR JSON và render report; kiểm tra MediaBox PDF đúng profile.

Không tuyên bố OMR/Verovio live đã chạy thành công trước khi các bước trên được xác nhận từ Cloud logs.
