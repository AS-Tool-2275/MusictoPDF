# ScoreFlow Community Cloud 1.6.0

Bản đóng gói dành riêng cho **Streamlit Community Cloud**. Giải nén nội dung package và đưa toàn bộ file/thư mục vào root của một GitHub repository, sau đó deploy từ `share.streamlit.io`.

## Công nghệ

- **Score Reader 0.2.5**: OMR cho PDF scan và ảnh; xuất MusicXML/JSON.
- **Verovio 6.5.0**: engraving MusicXML thành SVG vector.
- **CairoSVG + pypdf**: ghép các trang SVG thành PDF vector.
- **Python Vector**: fallback cho Format 2027/Standard khi Verovio không sẵn sàng.
- **Java 17+**: runtime tối thiểu cho Score Reader. Streamlit Cloud cài OpenJDK 21 qua `packages.txt`.
- **OpenCV native dependency**: `libgl1` trong `packages.txt` cung cấp `libGL.so.1` cho OpenCV trên Linux Cloud.

Không cần Audiveris hoặc MuseScore. Giao diện Cloud không cung cấp LilyPond/MuseScore CLI.

## Định dạng

- Format 2026: portrait, dựa trên page profile đã lưu; cần Verovio.
- Format 2027: landscape 16:9, 406.4 × 228.6 mm, lề 6.35 mm, mục tiêu 3–4 systems/trang.
- Standard: người dùng chọn số systems/trang.

## Giới hạn Cloud mặc định

- Tổng dung lượng upload mỗi lượt: 50 MB.
- OMR: tối đa 12 trang/ảnh mỗi lượt. Với PDF nhiều trang, chọn trang theo dạng `1-6` hoặc `7-12`.
- MusicXML/MXL đi thẳng tới bước validation/engraving, không chạy OMR.
- Thư mục tạm tự xóa sau khi xử lý; package không lưu bản nhạc người dùng vào repository.

Có thể thay đổi các giới hạn qua biến môi trường `SCOREFLOW_MAX_UPLOAD_MB` và `SCOREFLOW_MAX_OMR_PAGES` trong Streamlit Secrets.

## Deploy

Xem `DEPLOY_TO_STREAMLIT_CLOUD_VI.md`. **Bắt buộc tạo app với Python 3.11 trong Advanced settings**; `requirements.txt` không chọn được Python runtime và không dùng `runtime.txt` để đổi phiên bản. Nếu app đã deploy mà log ghi `Using Python 3.14.x`, chỉ push code hoặc Reboot sẽ không đổi interpreter: phải xóa app hiện tại và tạo lại, chọn Python 3.11. Score Reader 0.2.5 yêu cầu Python >=3.10 và <3.12.

## Chạy kiểm tra local

Cài Python 3.11, Java 17+, rồi:

```bash
python -m pip install -r requirements.txt
streamlit run app.py
```

## Lưu ý OMR

OMR là nhận diện xác suất. Score Reader không cam kết nhận dạng lời ca tiếng Việt đầy đủ. ScoreFlow sẽ cảnh báo nếu MusicXML không có lyric text và không tự tạo lời. Luôn kiểm tra cao độ, trường độ, dấu hóa, hợp âm, bè, slur/tie, nốt láy và lyric alignment trước khi phát hành bản nhạc.
