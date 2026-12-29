# Deploy ScoreFlow Python-native lên Streamlit Community Cloud

## Core app configuration

1. Mở Streamlit Community Cloud và kết nối GitHub account.
2. Chọn repository AS-Tool-2275/MusictoPDF.
3. Chọn branch main.
4. Chọn entrypoint app.py.
5. Chọn Python 3.11 trong Advanced settings.
6. Deploy và kiểm tra logs.

## Core dependencies

Streamlit Community Cloud cài dependencies từ requirements.txt.
Bản core hiện cần Streamlit, Pillow, PyMuPDF và NumPy. Không cần OpenJDK,
Score Reader, TensorFlow, Tesseract, CairoSVG hoặc Verovio cho Source Analyzer.

## Optional Vietnamese OCR runtime

PaddleOCR không nằm trong requirements.txt mặc định để giữ core app nhẹ.

Để chạy adapter OCR trong môi trường local/self-hosted:
1. Cài PaddlePaddle 3.2.0 theo đúng CPU/GPU và platform từ tài liệu chính thức:
   https://www.paddleocr.ai/main/en/quick_start.html
2. Cài optional package:
   ```bash
   python -m pip install -r requirements-recognition.txt
   ```
3. Model PP-OCRv6 được tải riêng khi khởi tạo. Lưu lại model version, file hash
   và license notice trước khi đóng gói vào môi trường production.

Chưa bật PaddleOCR trên Streamlit Community Cloud mặc định. Cần kiểm tra memory,
CPU time, model download, warm-up và độ chính xác trên corpus trước khi triển khai.

## Kiểm tra Source Analyzer sau deploy

- App mở được và hiển thị trang ScoreFlow.
- Tải lên một PDF hoặc ảnh PNG/JPEG/TIFF hợp lệ.
- Chọn “Phân tích nguồn”.
- Kiểm tra số trang, định dạng, source SHA-256 và các ứng viên khuông.
- Kiểm tra blank page được đánh dấu staff detection REVIEW thay vì báo nhận diện
  nhạc thành công.
- Thử tệp quá lớn, PDF quá nhiều trang và PDF có mật khẩu để xác nhận từ chối an toàn.

## Trạng thái tính năng

Streamlit hiện chỉ cung cấp source analysis. Text OCR là adapter optional,
chưa được nghiệm thu model inference. Music recognition, semantic classification,
Text-First Engraving, native vector rendering và PDF export chưa được phát hành.
Không dùng bản preview để thay thế nghiệm thu âm nhạc.
