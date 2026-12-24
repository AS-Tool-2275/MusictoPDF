# ScoreFlow Community Cloud 1.6.0 · Recognition Pipeline 2.4.1

Bản đóng gói Streamlit Community Cloud. Repository root chứa UI, Source Analyzer, Lyrics OCR, MusicXML QA và PDF Visual QA; OMR/engraving runtime tiếp tục dùng Score Reader + Verovio trong runtime bundle đã ghim. Bản 2.4.1 sửa lỗi khởi động Streamlit và chuẩn hóa metadata, lyric typography, chord harmony theo MusicXML 3.1 XSD.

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

3. **Vietnamese Lyrics OCR / Multi-verse Note Alignment** (lyrics_ocr.py)
   - Tesseract vie+eng đọc riêng các lyric lanes dưới từng staff; crop dừng trước vùng chord lane của system tiếp theo.
   - Giữ tọa độ X/Y của từng từ và từng hàng lời. Số phiên khúc được nhận từ marker 1./2./3. rồi giữ theo vị trí hàng lời qua các system và page breaks.
   - Căn theo dynamic programming đơn điệu: thứ tự từ trái sang phải phải khớp thứ tự note anchors; mỗi hàng phiên khúc được căn độc lập vào cùng chuỗi nốt.
   - Khi OMR và MusicXML có số pitched notes bằng nhau, giữ mapping one-to-one theo thứ tự nốt nguồn; pitch dùng làm tín hiệu xác minh, không tự đẩy chữ sang nốt kế tiếp.
   - Báo cáo từ chưa căn, confidence, vị trí hàng lời, section và alignment ratio. Từ không đủ bằng chứng sẽ được để REVIEW, không đoán.
   - Lyric number 1/2/3/4 được giữ riêng để Verovio xếp các hàng lời như source PDF. Hỗ trợ melisma và tie start/continue/stop; không coi slur là tie và không kéo lời qua rest.

4. **MusicXML QA 2.1** (musicxml_qa.py)
   - lxml + Partitura + music21; kiểm tra XML, MusicXML 3.1 XSD được Partitura đóng gói, parser cross-check, note type/duration, dots, tuplet ratio, tie, accidental và bar duration.
   - Safe repair bổ sung note type/dot còn thiếu hoặc thay note type không hợp lệ chỉ khi duration + divisions + tuplet ratio ánh xạ chính xác về một giá trị quy ước; áp dụng cả hidden timing rests nhưng vẫn giữ `print-object="no"`. Giữ nguyên duration, pitch, voice, tie và lyric. Giá trị không thể suy ra chính xác được giữ nguyên và báo REVIEW; renderer preflight không gửi duration không hợp lệ vào Verovio.
   - Dấu hóa lặp lại key signature và accidental glyph không khớp pitch alter được flag để review, không tự xóa/sửa.

5. **Measure timing and section rules**
   - MusicXML QA không chèn rest để lấp ô thiếu. Với các ô biên được người dùng allowlist, Boundary Rest Reconciliation loại bỏ rest hiển thị ở đầu/cuối ô nếu OMR không phát hiện rest trong vùng tương ứng.
   - Rest nội bộ, rest ẩn, và rest biên có bằng chứng OMR được giữ. Khi số note OMR và MusicXML không khớp, hoặc có nhiều voice/cursor phức tạp, module không tự sửa và trả REVIEW.
   - Các ô đầu/cuối phiên khúc hoặc điệp khúc được đánh dấu implicit khi duration còn thiếu; không làm tròn hoặc tạo pitched note/rest để bù nhịp.
   - Hai fragment chỉ tự gộp khi liền kề, thuộc hai system nguồn liền kề trên cùng trang theo OMR geometry, cùng một voice, tổng duration hiển thị khớp chính xác một bar, và không có hidden spacer, backup/forward, explicit barline hoặc section boundary.
   - Nếu không đủ bằng chứng hai system nguồn liền kề thì chỉ báo REVIEW, không merge.

6. **Source Metadata / Credits OCR** (source_metadata.py)
   - Quét toàn bộ trang PDF, kể cả trang không có khuông. Ưu tiên PDF text layer; ảnh scan dùng Tesseract ở vùng header/footer hoặc toàn trang nếu staffless.
   - Tách title, composer, source URL, email, channel links, các link khác, copyright/disclaimer và text ngoài khuông khỏi lyric layer.
   - Gắn metadata vào MusicXML `work-title`, `creator` và `miscellaneous-field`; không chèn credits hoặc link thành lyric syllables. Các dòng chưa phân loại được lưu trong report và `source_note_*`.

7. **Source System Layout Preservation** (omr_layout_preserve.py)
   - Đọc thứ tự measure và top/left geometry từ OMR để tái tạo ranh giới system gốc.
   - Ghi MusicXML `print new-system="yes"` tại đầu mỗi system và `new-page="yes"` theo source page hoặc giới hạn systems/page.
   - Không thay đổi pitched events, durations, lyrics hoặc measure order. Nếu mapping geometry không đầy đủ, báo REVIEW thay vì đoán.

8. **PDF Visual QA** (pdf_visual_qa.py)
   - Rasterize PDF đầu ra và tự đếm staff systems bằng OpenCV, độc lập với Verovio SVG/layout report.
   - So sánh source staff-system inventory với PDF; flag orphan last system và sai phân bổ systems/page.
   - PDF có thể được tạo ở chế độ preview nhưng không được đánh dấu release-ready nếu lyric/QA/layout/PDF visual QA còn REVIEW.

## V2 layout và measure handling

- **Không tự chèn nốt lặng để lấp ô thiếu nhịp.** MusicXML QA mặc định không tự gộp fragment; mọi bước QA/layout đều kiểm tra hash của event stream trước/sau.
- **Ghép measure thủ công là opt-in.** Nhập cặp liên tiếp theo dạng `7+8, 16+17`. Chỉ ghép khi cả hai measure đều thiếu nhịp, tổng đúng một measure, cùng meter/divisions, một voice, không có backup/forward, hidden spacer hoặc explicit barline. Cặp không đủ điều kiện được giữ nguyên và báo REVIEW.
- **Content-Aware Spacing Optimizer** tính độ rộng measure từ note attacks, accidentals, dots, tuplets, từng lyric verse riêng và chord labels; sau đó dùng dynamic programming để đặt system/page breaks. Optimizer chỉ sửa layout/font metadata, không sửa nốt, rest, pitch, duration, tie hay lyric text.
- **Song-agnostic lyric geometry:** đọc ascent/descent từ đúng font TTF/OTF đang chọn để tính chiều cao dòng, khoảng hở dưới khuông và khoảng cách giữa các phiên khúc. Xếp hạng verse theo thứ tự trong từng score/section/staff, không lấy trực tiếp lyric number làm số hàng; vì vậy verse đánh số 1/3/4 hoặc chorus riêng mang số 4 không bị đẩy nhầm xuống hàng thứ tư.
- **Mặc định Balanced:** 14 pt lời ca, 4 systems/page. Có profile Arranger (12.5 pt) và Projection (16 pt, 3 systems/page). Cỡ chữ được ghi bằng số MusicXML, tránh suffix CSS kiểu `14pt` có thể bị renderer bỏ qua.
- **PDF Visual QA 1.2:** đọc lại PDF cuối sau engraving, đếm system thật trên từng page và kiểm tra text boxes bị giao nhau, khoảng cách giữa từ quá hẹp, hoặc text vượt biên trang. Không chỉ dựa vào render report.
- PDF chỉ đạt release-ready khi MusicXML QA, spacing optimizer và PDF Visual QA đều PASS. Các cảnh báo từ OMR vẫn cần kiểm tra với bản nguồn trước khi phát hành.

## Direct Verovio renderer

When Verovio is available, the Cloud UI renders the optimized MusicXML through `scoreflow_direct_verovio.py` instead of sending it through another layout engine. It sets `breaks=encoded`, reads the system/page directives written by the content-aware optimizer, and converts each Verovio SVG page to vector PDF with CairoSVG. The actual result is then checked by PDF Visual QA. If this direct renderer is bypassed, the UI marks the PDF as preview-only because a fallback renderer may reflow systems.

The renderer supports an optional text-font file configured with `SCOREFLOW_LYRIC_FONT` and the exact MusicXML family alias configured with `SCOREFLOW_LYRIC_FONT_FAMILY` (default `Noto Sans Condensed`). Direct Verovio rendering registers the static font file before MusicXML import and again **after switching to MEI input but before loading the normalized MEI**, because MEI resolves `scoreDef@lyric.fam` during import. The input MusicXML is normalized so `<lyric-font>` and every `<lyric>` use the exact registered alias. Per-page font-size calibration runs only on pages that actually contain lyric syllables; pages without lyrics remain valid score pages. MusicXML lyric font size remains the primary size setting; the renderer measures the final PDF text size rather than applying a second Verovio lyric-size override.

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
- CI xác nhận unit tests, không chứng minh OMR đúng pitch/duration hay PDF thực tế khớp source; cần chạy acceptance trên từng bản nhạc.
- PDF Visual QA đếm khuông raster và phát hiện bố cục bất thường; vẫn cần nghe/soát bản nhạc với source trước khi in/phát hành.
