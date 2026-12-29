# Nghiệm thu Giai đoạn 4 — Music Recognition Agent

**Trạng thái:** CODE ACCEPTED / MERGED TO MAIN  
**Pull Request:** #38 — https://github.com/AS-Tool-2275/MusictoPDF/pull/38  
**Merge commit:** 8759aa9f0a658d9c26b4558d22524bf7e362ef96  
**CI:** https://github.com/AS-Tool-2275/MusictoPDF/actions/runs/52553415936  
**Kết quả CI:** Python 3.11 compile PASS; 143 tests PASS.

Giai đoạn 4 được chốt ở mức hoàn thành code/integration và review workflow theo quyết định dự án. Không dùng kết quả CI để tuyên bố live OMR accuracy.

## 1. Phạm vi đã hoàn thành

- Python MusicRecognitionAgent với engine protocol độc lập.
- Strict ScoreFlow Music OMR JSON v1 bridge.
- Source SHA-256 và page-raster SHA-256 provenance.
- Exact rational pitch alteration, duration và onset.
- NoteCandidate / MusicMeasureCandidate immutable artifacts.
- Candidate từ engine luôn bắt đầu ở REVIEW.
- Streamlit import, review, correction và JSON export.
- Human-reference evaluator cho detection precision/recall/F1, pitch, duration và rest accuracy.
- HOMR isolated CLI adapter, không thêm dependency HOMR/NumPy 2.x vào core runtime.
- Local PDF/image benchmark runner: scripts/benchmark_homr_pdf.py.

## 2. HOMR adapter

HOMR chỉ được gọi khi người triển khai tự cài nó trong môi trường Python độc lập và cấu hình SCOREFLOW_HOMR_EXECUTABLE.

Adapter:
- chạy executable bên ngoài qua subprocess, không dùng shell;
- tạo workspace tạm riêng theo từng trang, có timeout;
- đọc MusicXML score-partwise one-part subset;
- giữ pitch, duration, onset ở dạng Fraction;
- xử lý backup/forward bằng một musical cursor chung;
- kế thừa divisions qua measure và cập nhật khi divisions thay đổi;
- từ chối multi-part vì contract hiện tại chưa bảo toàn part identity;
- dùng imgpos chỉ như attention point ước lượng, không coi là notehead bounding box;
- dùng confidence=0.0 làm sentinel không có confidence đã hiệu chuẩn;
- bỏ qua event thiếu imgpos kèm warning, từ chối tọa độ nằm ngoài trang;
- giữ mọi output ở REVIEW.

Không chọn hoặc tích hợp Audiveris trong Phase 4.

## 3. Kiểm thử

143 test Python 3.11 trên HEAD cuối PR đã PASS, gồm:
- schema/provenance và source hash checks;
- exact rational music fields;
- human review invariants;
- evaluator reference restrictions;
- HOMR MusicXML parser và imgpos handling;
- shared measure cursor, backup/forward và divisions inheritance;
- multi-part rejection và backup underflow;
- isolated subprocess success/missing executable/timeout/non-zero exit;
- benchmark report safety/accuracy claims.

## 4. Giới hạn còn được công khai

- HOMR và model weights không được đóng gói/cài sẵn.
- PR/CI dùng deterministic fixtures; không chạy live inference model.
- Chưa có bộ human-labelled Vietnamese choir-score corpus để đo real-world pitch/duration/measure accuracy.
- PDF “Lúa và cỏ lùng” chưa có MusicXML ground truth được người kiểm duyệt xác nhận khớp chính xác.
- HOMR imgpos không phải tọa độ notehead pixel-exact; adapter không ánh xạ đầy đủ measure geometry, multi-staff/part, lyrics/chords, repeats/endings, tuplets và mọi ký hiệu mở rộng.
- Benchmark không có human ground truth phải ghi NOT_MEASURED_NO_HUMAN_GROUND_TRUTH. Không tuyên bố 98–100% accuracy hoặc semantic equivalence.

## 5. Quy tắc tiếp tục

Phase 4 code/integration được đóng và đã merge vào main. Nếu sau này bật live HOMR trong môi trường triển khai, phải cài isolated runtime được phê duyệt, rà soát license/model weights, chạy PDF thật và kiểm duyệt event trước khi xác nhận MusicXML.

Phase 5 tiêu thụ canonical MusicXML đã kiểm duyệt; không được tự nâng trạng thái REVIEW của OMR thành CONFIRMED.
