# Deploy ScoreFlow Python-native lên Streamlit Community Cloud

## Cấu hình ứng dụng

1. Mở Streamlit Community Cloud và kết nối GitHub account.
2. Chọn repository AS-Tool-2275/MusictoPDF.
3. Chọn branch main sau khi Phase 5 PR được nghiệm thu và merge.
4. Chọn entrypoint app.py.
5. Chọn Python 3.11 trong Advanced settings.
6. Deploy và kiểm tra logs.

Không trỏ production app vào branch feature đang phát triển. Dùng một app staging riêng khi nghiệm thu nhánh/PR.

## Dependencies

Community Cloud cài Python packages từ requirements.txt và apt packages từ packages.txt.

- requirements.txt: Streamlit, Pillow, PyMuPDF và NumPy.
- packages.txt: fonts-dejavu-core và fontconfig, dùng để đo/render lời ca nhất quán.
- Bravura SMuFL font và metadata được đóng gói trong repository.

PaddleOCR là runtime tùy chọn, không nằm trong core install. Chỉ cài requirements-recognition.txt sau khi đã kiểm tra CPU/memory, model download, warm-up và độ chính xác trên corpus.

HOMR cũng không được cài/bundle vào core runtime. Nếu môi trường staging/production được phê duyệt sử dụng HOMR, cài HOMR trong một Python environment riêng, rà soát license/model weights, sau đó đặt SCOREFLOW_HOMR_EXECUTABLE thành đường dẫn tuyệt đối trong Streamlit Secrets/environment. Không cài HOMR vào NumPy 1.26.4 core environment.

## Luồng người dùng

### A. Phân tích nguồn PDF/ảnh

- Mở app.py và tải PDF/PNG/JPEG/TIFF.
- Chọn “Phân tích nguồn”.
- Kiểm tra page count, source SHA-256, raster preview và staff candidates.
- Luồng PDF trình chiếu nguồn vẫn giữ nguyên ảnh trang và fit vào slide 16:9. Không gọi luồng này là music engraving.

### B. Nhận diện và kiểm duyệt

- Text OCR cần optional PaddleOCR runtime đã được cài riêng.
- Music recognition nhận ScoreFlow Music OMR JSON v1 hoặc gọi HOMR executable độc lập đã cấu hình.
- Model hypotheses luôn ở REVIEW; người dùng phải xem source evidence, sửa nếu cần và ghi reviewer ID.
- Không tải hoặc phát hành MusicXML/PDF như bản đã xác nhận chỉ vì OMR process chạy thành công.

### C. Tái khắc MusicXML thành PDF vector 16:9

- Nạp MusicXML 4.0 đã được kiểm duyệt ở phần “Tái khắc bản nhạc”.
- ScoreFlow import strict one-part score-partwise profile vào canonical domain model.
- Kiểm tra title/composer, clef/key/meter, measure/events, lyric anchors và semantic QA.
- Chọn “Dàn trang và tạo PDF vector 16:9”.
- Nếu semantic QA PASS: nút tải được ghi là PDF bản nhạc vector 16:9.
- Nếu semantic QA REVIEW: chỉ tải preview có watermark REVIEW; không gắn nhãn release-ready.
- Nếu semantic QA FAIL hoặc gặp MusicXML feature chưa hỗ trợ: renderer chặn xuất PDF.

Kết quả là vector PDF có text chọn được, không phải ảnh raster nguồn được phóng lên 16:9. Strict codec profile hiện tại hỗ trợ một part; multi-part/notation ngoài profile bị từ chối thay vì âm thầm mất dữ liệu.

## Staging acceptance checklist

Chạy checklist trên một app staging riêng trước khi chuyển production:

1. App khởi động không lỗi; Python 3.11 và apt/pip dependency install thành công.
2. Upload PDF nhiều trang, PNG/JPEG và TIFF; kiểm tra source/page hash không đổi khi chạy pipeline.
3. OCR runtime tùy chọn không làm core app crash khi chưa cài PaddleOCR.
4. Nạp MusicXML hợp lệ và kiểm tra title, clef, key/time, note/rest, lyric, chord, tie, slur, repeat.
5. Nạp MusicXML ngoài profile (nhiều part/unsupported semantics) và xác nhận app báo rõ, không tạo PDF có vẻ thành công.
6. Xuất PDF vector: mọi trang 16:9, page count đúng, text trích xuất được, vector drawing tồn tại, không rasterize toàn trang.
7. Kiểm tra event IDs và canonical semantic SHA-256 trước/sau render không đổi.
8. Kiểm tra REVIEW tạo preview watermark; FAIL chặn PDF.
9. Kiểm tra tải PDF và JSON report trên trình duyệt iOS/desktop; mở file tải về để kiểm tra.
10. Đối chiếu trực quan từng trang với bản nhạc gốc bằng người kiểm duyệt âm nhạc trước khi phát hành.

GitHub Actions chỉ xác nhận compile và test suite trong runner. Nó không thay thế bước staging/browser acceptance, không kiểm tra giới hạn memory/timeout của Community Cloud và không chứng minh độ chính xác OMR của một model trực tiếp.
