# ScoreFlow Community Cloud 1.6.0 / MusicXML QA Engine 2.1.0 – Test Report

## Môi trường CI đã kiểm tra

- Python 3.11.18.
- Java 21.
- Ubuntu 22.04.
- Dependencies: Streamlit 1.60.0, Score Reader 0.2.5, TensorFlow 2.15.1, NumPy 1.26.4, Protobuf 4.25.8, OpenCV 4.11.0.86, Verovio 6.5.0, lxml 6.2.1, Partitura 1.9.0, music21 10.5.3.

## Kết quả CI đã xác nhận

GitHub Actions run \`51268436160\`, commit \`4a87d2663c221dfe04b532c3b6571666412ccea0\`:

- Install Python dependencies: PASS.
- \`pip check\`: PASS – No broken requirements found.
- Native runtime: \`ctypes.CDLL("libGL.so.1")\` và OpenCV import: PASS.
- Import smoke test cho Score Reader, Streamlit, Verovio, CairoSVG, Partitura, music21 và lxml: PASS.
- Python compile cho entrypoints/UI/QA module: PASS.
- MusicXML QA unit tests: 3/3 PASS.
- XSD validation qua MusicXML schema được Partitura đóng gói: checked + valid.
- Partitura và music21 parse cùng MusicXML sample: PASS.

## V2.1 MusicXML QA coverage

1. Thêm note type khi duration/divisions khớp chính xác giá trị nốt chuẩn.
2. Không làm tròn duration không thể biểu diễn chính xác; tạo warning REVIEW.
3. Giữ nguyên hidden rest dùng làm timing spacer.
4. Kiểm tra duration/type, dots, tuplet ratio, tie start/stop và measure cursor.
5. Hash musical event trước/sau repair để bảo đảm pitch, duration, voice, ties và lyric text không bị thay đổi.
6. Xuất \`*.musicxml_qa.json\` và hiển thị kết quả trên UI trước engraving.

**Phạm vi XSD:** Partitura hiện đóng gói MusicXML 3.1 XSD. Đây là kiểm tra tương thích cấu trúc bằng schema 3.1, không được mô tả là full MusicXML 4.0 XSD validation.

## Chưa nghiệm thu live

- OMR live trên ảnh/PDF thực tế của Streamlit Community Cloud.
- Verovio live rendering và cảnh báo font/duration của runtime archive.
- OCR lời ca tiếng Việt và căn lyric–note (dự kiến V2.2/V2.3).
- UI/browser test trên URL sau lần redeploy mới nhất.

CI xanh xác nhận dependencies và unit tests trong môi trường Linux/Python 3.11; không thay thế nghiệm thu OMR và PDF thực tế trên Streamlit Cloud.

## Test sau deploy

1. Upload một ảnh bản nhạc.
2. Upload PDF một trang và PDF 2–4 trang.
3. Upload MusicXML/MXL trực tiếp.
4. Kiểm tra QA summary và file MusicXML QA JSON.
5. Đối chiếu pitch, duration, tie, lyrics và output PDF với source trước khi phát hành.
