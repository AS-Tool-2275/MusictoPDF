# ScoreFlow Community Cloud 1.6.0 · Recognition Pipeline 2.3.0

Bản đóng gói Streamlit Community Cloud. Repository root chứa UI, Source Analyzer, Lyrics OCR, MusicXML QA và PDF Visual QA; OMR/engraving runtime tiếp tục dùng Score Reader + Verovio trong runtime bundle đã ghim.

## Pipeline hiện tại

1. **Source Analyzer** (source_preprocessor.py)
   - Render PDF pages ở cùng tỷ lệ/aspect ratio.
   - Phát hiện staff systems bằng OpenCV.
   - OCR vùng chữ để che title, chord labels và lyric text trên bản sao OMR; không crop hoặc resize trang.
   - Bảo vệ vùng clef/key/time signature bên trái khuông.
   - Giữ nguyên source gốc cho lyric OCR và visual comparison.

2. **Music OMR**
   - Score Reader 0.2.5 + Java 21.
   - Ảnh sạch được gửi vào OMR theo thứ tự trang.
   - UI cho chọn nhịp nguồn và hóa biểu. Với benchmark Hồng Ân Chúa – Fa lê, chọn 2/4 và 1 flat; Auto giữ mặc định của OMR và không được xem là đã xác nhận nhịp.
   - Override chỉ ghi time/key signature metadata, không kéo giãn duration hoặc tự sửa pitch.

3. **Vietnamese Lyrics OCR / Note Alignment** (lyrics_ocr.py)
   - Tesseract vie+eng đọc source gốc; chord row như Dm, Bb, F, Am7 được lọc khỏi lyric candidates.
   - Căn từ theo tọa độ note event và pitch order; chỉ ghi âm tiết khi note mapping đủ chắc.
   - Đọc title/composer từ embedded PDF metadata nếu source cung cấp; không tự đoán tên/tác giả bằng OCR.
   - Có báo cáo từ chưa căn được, confidence, section và alignment ratio.
   - Hỗ trợ lyric extender start/continue/stop cho nốt ngân qua tie rõ ràng hoặc các notehead trung gian được căn như melisma. Không coi slur là tie và không kéo lời qua rest.

4. **MusicXML QA 2.1** (musicxml_qa.py)
   - lxml + Partitura + music21; kiểm tra XML, MusicXML 3.1 XSD được Partitura đóng gói, parser cross-check, note type/duration, dots, tuplet ratio, tie, accidental và bar duration.
   - Safe repair chỉ bổ sung note type/dot khi duration hiện có ánh xạ chính xác; không sửa pitch, duration, voice, tie hoặc lyric.
   - Dấu hóa lặp lại key signature và accidental glyph không khớp pitch alter được flag để review, không tự xóa/sửa.

5. **Measure timing and section rules**
   - Không bao giờ tự thêm rest để lấp ô thiếu.
   - Ô đầu/cuối phiên khúc hoặc điệp khúc có thể được allowlist từ lyric alignment hoặc nhập thủ công; ô thiếu được đánh dấu implicit, không được padding.
   - Hai fragment chỉ tự gộp khi liền kề, thuộc hai system nguồn liền kề trên cùng trang theo OMR geometry, cùng một voice, tổng duration hiển thị khớp chính xác một bar, và không có hidden spacer, backup/forward, explicit barline hoặc section boundary.
   - Nếu không đủ bằng chứng hai system nguồn liền kề thì chỉ báo REVIEW, không merge.

6. **PDF Visual QA** (pdf_visual_qa.py)
   - Rasterize PDF đầu ra và tự đếm staff systems bằng OpenCV, độc lập với Verovio SVG/layout report.
   - So sánh source staff-system inventory với PDF; flag orphan last system và sai phân bổ systems/page.
   - PDF có thể được tạo ở chế độ preview nhưng không được đánh dấu release-ready nếu lyric/QA/PDF visual QA còn REVIEW.

## Renderer và định dạng

- Verovio 6.5.0: SVG vector → PDF.
- CairoSVG + pypdf: xử lý/ghép trang vector.
- Python Vector: fallback Format 2027/Standard khi Verovio không sẵn sàng.
- Format 2027: landscape 16:9, 406.4 × 228.6 mm, lề 6.35 mm, mục tiêu 3–4 systems/trang.
- Format 2026: portrait, cần Verovio.
- Không cần Audiveris, MuseScore CLI hoặc LilyPond cho Cloud UI.

## Dependencies và Cloud runtime

- Python 3.11 (bắt buộc).
- Score Reader 0.2.5, TensorFlow 2.15.1, NumPy 1.26.4, Protobuf 4.25.8, OpenCV 4.11.0.86.
- Streamlit 1.60.0; Verovio 6.5.0.
- lxml 6.2.1; Partitura 1.9.0; music21 10.5.3; PyMuPDF.
- Native packages: OpenJDK 21, libcairo2, libgl1, Tesseract eng + vie, Noto/Liberation fonts.
- Giới hạn mặc định: 50 MB tổng upload và 12 trang OMR/lượt.

## Deploy

Chọn repository AS-Tool-2275/MusictoPDF, branch main, entrypoint app.py, Python 3.11. Không đổi sang streamlit_app.py. Xem DEPLOY_TO_STREAMLIT_CLOUD_VI.md.

## Chạy local

Cài Python 3.11, Java 21, Tesseract với eng và vie; sau đó:

~~~bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
streamlit run app.py
~~~

## Giới hạn và nguyên tắc phát hành

- Score Reader OMR là nhận diện xác suất; CI không chứng minh pitch/duration đã giống source.
- Lyrics OCR/Note Alignment hiện dùng Tesseract và chỉ hỗ trợ căn lyric cho single-part score; multi-part/multi-staff phức tạp được đánh REVIEW.
- Chữ mờ, font nhạc viết tay, nhiều bè, tuplet lồng, slur phức tạp và tie/voice chéo hệ thống cần kiểm tra thủ công.
- Nếu không căn được lyric, ScoreFlow không bịa lời. Nếu duration không thể quy về note type, không làm tròn.
- PDF Visual QA đếm khuông raster và phát hiện bố cục bất thường; vẫn cần nghe/soát bản nhạc với source trước khi in/phát hành.
