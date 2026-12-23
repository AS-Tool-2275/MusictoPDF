# ScoreFlow Community Cloud 1.6.0 · MusicXML QA Engine 2.1.0

Bản đóng gói dành riêng cho **Streamlit Community Cloud**. Repository root chứa entrypoint, UI và MusicXML QA engine; runtime OMR/engraving hiện tại tiếp tục được tải từ bundle đã ghim.

## Công nghệ

- **Score Reader 0.2.5**: OMR cho PDF scan và ảnh; xuất MusicXML/JSON.
- **MusicXML QA Engine 2.1.0**:
  - lxml 6.2.1: XML parsing an toàn và MusicXML XSD validation.
  - Partitura 1.9.0: parser độc lập và symbolic-note cross-check.
  - music21 10.5.3: parser độc lập thứ hai cho MusicXML, duration, tie và note/rest events.
  - Kiểm tra note type so với duration/divisions, dots và tuplet ratio; tie start/stop; measure cursor; lyric counts.
  - Safe repair chỉ bổ sung type và dấu chấm khi duration hiện có khớp chính xác một giá trị nhạc lý thông dụng. Không làm tròn hoặc sửa pitch, duration, voice, tie hay lyric.
- **Verovio 6.5.0**: engraving MusicXML thành SVG vector.
- **CairoSVG + pypdf**: ghép các trang SVG thành PDF vector.
- **Python Vector**: fallback cho Format 2027/Standard khi Verovio không sẵn sàng.
- **Java 17+**: runtime tối thiểu cho Score Reader. Streamlit Cloud cài OpenJDK 21 qua packages.txt.
- **OpenCV native dependency**: libgl1 trong packages.txt cung cấp libGL.so.1 cho OpenCV trên Linux Cloud.

Không cần Audiveris hoặc MuseScore. Giao diện Cloud không cung cấp LilyPond/MuseScore CLI.

## Quy trình xử lý

1. PDF/ảnh đi qua Score Reader OMR; MusicXML/MXL được đưa thẳng vào.
2. MusicXML QA chạy trước engraving và sinh file musicxml_qa.json.
3. Nếu thấy missing note type có thể suy ra chính xác từ duration, QA thêm metadata hiển thị nhưng giữ nguyên duration.
4. Trường độ không quy về được giá trị chuẩn, lỗi tie/schema hoặc parser disagreement sẽ được báo để người dùng review; không tự đoán.
5. Verovio/Python Vector dựng PDF; app cho tải riêng PDF, MusicXML, OMR report, QA report, layout và render report.

## Định dạng

- Format 2026: portrait, dựa trên page profile đã lưu; cần Verovio.
- Format 2027: landscape 16:9, 406.4 × 228.6 mm, lề 6.35 mm, mục tiêu 3–4 systems/trang.
- Standard: người dùng chọn số systems/trang.

## Giới hạn Cloud mặc định

- Tổng dung lượng upload mỗi lượt: 50 MB.
- OMR: tối đa 12 trang/ảnh mỗi lượt. Với PDF nhiều trang, chọn trang theo dạng 1-6 hoặc 7-12.
- MusicXML/MXL đi thẳng tới bước QA/engraving, không chạy OMR.
- Thư mục tạm tự xóa sau khi xử lý; package không lưu bản nhạc người dùng vào repository.
- V2.1 chưa cài PaddleOCR/VietOCR. Lyrics OCR tiếng Việt và note-alignment được triển khai ở giai đoạn V2.2/V2.3; hiện tại nếu OMR không có lyric thì ứng dụng không tự bịa lời.

Có thể thay đổi các giới hạn qua biến môi trường SCOREFLOW_MAX_UPLOAD_MB và SCOREFLOW_MAX_OMR_PAGES trong Streamlit Secrets.

## Deploy

Xem DEPLOY_TO_STREAMLIT_CLOUD_VI.md. **Bắt buộc tạo app với Python 3.11 trong Advanced settings**; requirements.txt không chọn được Python runtime và không dùng runtime.txt để đổi phiên bản. Nếu app đã deploy mà log ghi Using Python 3.14.x, chỉ push code hoặc Reboot sẽ không đổi interpreter: phải xóa app hiện tại và tạo lại, chọn Python 3.11. Score Reader 0.2.5 yêu cầu Python >=3.10 và <3.12.

## Chạy kiểm tra local

Cài Python 3.11, Java 17+, rồi:

~~~bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
streamlit run app.py
~~~

## Lưu ý OMR

OMR là nhận diện xác suất. Score Reader không cam kết nhận dạng lời ca tiếng Việt đầy đủ. ScoreFlow sẽ cảnh báo nếu MusicXML không có lyric text và không tự tạo lời. QA là bộ kiểm tra cấu trúc/nhất quán, không chứng minh nốt OCR đã đúng source. Luôn kiểm tra cao độ, trường độ, dấu hóa, hợp âm, bè, slur/tie, nốt láy và lyric alignment trước khi phát hành bản nhạc.
