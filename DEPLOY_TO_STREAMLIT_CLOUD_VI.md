# Deploy ScoreFlow Python-native lên Streamlit Community Cloud

## Cấu hình ứng dụng

1. Mở Streamlit Community Cloud và kết nối GitHub account.
2. Chọn repository `AS-Tool-2275/MusictoPDF`.
3. Chọn branch `main`.
4. Chọn entrypoint `app.py`.
5. Chọn Python 3.11 trong Advanced settings.
6. Deploy và kiểm tra logs.

## Dependencies hiện tại

Streamlit Community Cloud cài các dependency Python từ `requirements.txt`.
Bản Python-native hiện cần Streamlit, Pillow, PyMuPDF và NumPy. Không còn cần
OpenJDK, Score Reader, TensorFlow, Tesseract, CairoSVG hoặc Verovio cho Source
Analyzer hiện tại.

## Kiểm tra sau deploy

- App mở được và hiển thị trang ScoreFlow.
- Tải lên một PDF hoặc ảnh PNG/JPEG/TIFF hợp lệ.
- Chọn “Phân tích nguồn”.
- Kiểm tra số trang, định dạng, source SHA-256 và các ứng viên khuông.
- Kiểm tra blank page được đánh dấu staff detection REVIEW thay vì báo nhận diện
  nhạc thành công.
- Thử tệp quá lớn, PDF quá nhiều trang và PDF có mật khẩu để xác nhận từ chối an toàn.

## Trạng thái tính năng

Streamlit hiện chỉ cung cấp source analysis. Music recognition, lyrics/chord
recognition, Text-First Engraving, native vector rendering và PDF export chưa
được phát hành. Không dùng bản preview để thay thế nghiệm thu âm nhạc.
