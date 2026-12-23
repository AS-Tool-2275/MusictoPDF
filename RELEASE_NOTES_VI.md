# ScoreFlow Community Cloud 1.6.0 · MusicXML QA Engine 2.1.0

## Mục tiêu

Giữ nguyên OMR Score Reader và renderer Verovio của package Cloud 1.6.0, đồng thời bổ sung lớp MusicXML Intelligence độc lập ở repository root.

## Thay đổi V2.1

- Thêm musicxml_qa.py dùng lxml, Partitura và music21.
- Kiểm tra XML an toàn, MusicXML 3.1 XSD (schema được Partitura đóng gói) và parse chéo bằng Partitura/music21.
- Kiểm tra note/rest events, missing note type, note type so với duration/divisions, dots, time-modification, tie start/stop và measure cursor.
- Safe repair: chỉ thêm type/dot khi duration hiện có ánh xạ chính xác sang giá trị chuẩn; không sửa pitch, duration, voice, ties hoặc lyrics.
- Báo cáo QA JSON được tạo trước engraving và thêm vào khu vực tải file.
- Bổ sung unit tests cho safe repair, duration không thể suy ra và hidden rest.
- GitHub Actions cài Python 3.11 dependencies, kiểm tra native OpenGL, pip check, parser imports, compile và chạy QA tests.

## Dependencies mới

- lxml==6.2.1
- partitura==1.9.0
- music21==10.5.3 (bản ổn định hỗ trợ Python 3.11; không dùng nhánh 11 yêu cầu Python 3.12+).

## Giới hạn có chủ đích

- Không làm tròn duration hoặc tự sửa cao độ khi thiếu bằng chứng.
- Hidden rests không có type được giữ nguyên vì chúng có thể là spacer do OMR tạo.
- V2.1 chưa bật PaddleOCR/VietOCR; OCR lời ca tiếng Việt và Lyric–Note Alignment là V2.2/V2.3.
- Fix chi tiết API/font Verovio trong runtime archive sẽ là một bước riêng sau khi QA package xanh; chưa tuyên bố các warning Verovio từ log trước đã được sửa.

## Deploy và kiểm thử

- Chọn Python 3.11, branch main, entrypoint app.py.
- GitHub Actions phải xanh trước khi reboot/redeploy.
- Sau deploy thử MusicXML/MXL trực tiếp và PDF/ảnh OMR; kiểm tra file musicxml_qa.json và soát kết quả PDF với source.
- CI xanh xác nhận cài dependencies/unit tests; không thay thế nghiệm thu OMR live trên Streamlit Cloud.
