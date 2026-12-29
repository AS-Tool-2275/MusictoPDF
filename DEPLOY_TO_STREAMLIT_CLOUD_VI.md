# Deploy ScoreFlow Python-native lên Streamlit Community Cloud

## Trạng thái và phạm vi

Repository có entrypoint `app.py`, cấu hình Streamlit và CI kiểm tra compile,
unit tests cùng Streamlit UI smoke test. CI PASS chỉ xác nhận code đã được kiểm
thử trong runner; không tự tạo hoặc xác nhận một ứng dụng Community Cloud.

**Phạm vi có thể chạy hiện tại:** Source Analyzer, xem raster từng trang,
kiểm tra ứng viên khuông và xuất PDF 16:9 bảo toàn ảnh nguồn. PDF này không phải
bản nhạc tái dựng. OCR inference, OMR, Semantic Reconciliation, Text-First
Engraving và native music renderer chưa được nghiệm thu/phát hành.

## Core app configuration

1. Mở Streamlit Community Cloud và kết nối GitHub account có quyền với repository.
2. Chọn repository `AS-Tool-2275/MusictoPDF`.
3. Chọn branch `main` sau khi thay đổi đã được merge và CI PASS.
4. Chọn entrypoint `app.py`.
5. Chọn Python 3.11 trong Advanced settings.
6. Deploy và kiểm tra logs.
7. Lưu URL ứng dụng được Cloud cấp và kiểm tra luồng nghiệm thu bên dưới.

Việc tạo ứng dụng Cloud cần thao tác/ủy quyền trong tài khoản Streamlit của chủ
repository. Không có URL deployment được xác minh trong tài liệu này.

## Core dependencies

Streamlit Community Cloud cài dependencies từ `requirements.txt`.
Bản core hiện cần Streamlit, Pillow, PyMuPDF và NumPy. Không cần OpenJDK,
Score Reader, TensorFlow, Tesseract, CairoSVG hoặc Verovio cho Source Analyzer.

## Optional Vietnamese OCR runtime

PaddleOCR không nằm trong `requirements.txt` mặc định để giữ core app nhẹ.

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

## Kiểm tra sau deploy

- App mở được và hiển thị trang ScoreFlow, không có exception.
- Tải lên PDF hợp lệ nhiều trang và một ảnh PNG/JPEG/TIFF hợp lệ.
- Chọn “Phân tích nguồn”; kiểm tra số trang, định dạng, source SHA-256 và ứng viên khuông.
- Kiểm tra blank page được đánh dấu staff detection REVIEW, không báo nhận diện nhạc thành công.
- Thử tệp quá lớn, PDF quá nhiều trang và PDF có mật khẩu để xác nhận từ chối an toàn.
- Xuất PDF 16:9; kiểm tra số trang, tỷ lệ trang, nội dung không bị crop và tải file mở được.
- Thử tải file mới sau khi phân tích file trước để bảo đảm kết quả cũ không bị dùng nhầm.

## Release gate

Chỉ đánh dấu Streamlit preview là deployed khi có URL Cloud thật, mở được trong
trình duyệt độc lập và hoàn thành các bước kiểm tra trên. Không dùng CI xanh làm
bằng chứng deployment. Không giới thiệu bản preview như công cụ chuyển đổi bản
nhạc hoàn chỉnh.
