# Nghiệm thu Giai đoạn 3 — Text Recognition Agent

**Branch:** `feature/text-recognition-agent-v1`  
**PR:** [#36 — Build Vietnamese Text Recognition Agent v1](https://github.com/AS-Tool-2275/MusictoPDF/pull/36).  
**Phạm vi:** nhận dạng văn bản độc lập với OMR, giữ bằng chứng nguồn và đề xuất vai trò ngữ nghĩa cho người kiểm duyệt.

## 1. Pipeline được triển khai

```text
SourceAnalysis (immutable)
        |
PaddleTextRecognitionEngine
        |  text + OCR confidence + polygon
        v
Raw TextRecognitionArtifact (UNKNOWN / REVIEW)
        |
Canonical semantic classifier
        |  staff lanes + explicit metadata labels + page layout
        v
TextRecognitionArtifact (suggestions / REVIEW)
        |
Streamlit preview + JSON evidence export
        |
Human confirmation / rejection
        |
Human-reference evaluation
```

Agent chỉ đọc `SourceAnalysis`, xuất `TextRecognitionArtifact` độc lập. Agent không sửa raster nguồn, MusicXML, NoteCandidate hoặc canonical Score.

## 2. OCR backend

- PaddleOCR 3.8.0, PP-OCRv6, `lang="vi"`.
- Paddle inference engine, CPU mặc định; GPU là cấu hình tường minh.
- Tắt document orientation, unwarping và textline orientation để giữ hệ tọa độ trùng với raster nguồn.
- Dùng `predict()`; giữ text, OCR confidence và polygon.
- Dependency runtime tách riêng khỏi `requirements.txt`; cài CPU bằng `python -m pip install -r requirements-recognition.txt`.
- OCR runtime và model weights không được kéo vào CI cốt lõi. CI dùng fake pipeline có output xác định; live inference phải được đo riêng trên corpus thật.

## 3. Contract và traceability

Mỗi `TextSpan` có:
- `text`: chuỗi OCR gốc, không autocorrect, không xóa dấu tiếng Việt.
- `confidence`: OCR confidence từ model.
- `role_confidence`: độ tin cậy của gợi ý role, tách biệt OCR confidence.
- `role`: TITLE / COMPOSER / LYRIC / VERSE_MARKER / CHORD / CREDIT / UNKNOWN.
- `status`: CONFIRMED / REVIEW / REJECTED.
- `SourceEvidence`: source SHA-256, page raster SHA-256, page index, normalized bounding box và region label.
- `source_order`, `staff_index`, `line_index`, `verse_number` và các trường syllabic/extender nếu có.

Artifact kiểm tra ID duy nhất và source hash. Classifier kiểm tra page index và page raster hash trước khi phân loại.

## 4. Semantic classification

Một classifier duy nhất trong `text_lanes.py` xử lý mọi role:

| Role | Bằng chứng được dùng | Status |
|---|---|---|
| TITLE | Header vùng trên, căn giữa, ứng viên nổi bật trên trang đầu, trước khuông đầu tiên | REVIEW |
| COMPOSER | Nhãn rõ như “Nhạc:” / “Sáng tác:” hoặc dòng nhỏ dưới title candidate | REVIEW |
| CREDIT | Nhãn rõ như “Lời:”, “Dịch:”, “Imprimatur:” hoặc vùng chân trang | REVIEW |
| CHORD | Cú pháp chord + vị trí phía trên khuông | REVIEW |
| LYRIC | Vị trí dưới khuông, overlap ngang và khoảng cách staff-relative | REVIEW |
| VERSE_MARKER | Marker số/ĐK/Chorus trong lyric lane hoặc lề trái của khuông | REVIEW |
| UNKNOWN | Không đủ bằng chứng hoặc nhiều vị trí cùng khả năng | REVIEW |

Không có role nào được tự động CONFIRMED. Một span OCR confidence thấp không được nâng role; span REJECTED không được tái phân loại. Dấu câu và Unicode tiếng Việt được giữ nguyên. Classifier không chia một dòng lời thành âm tiết để tránh tự ý suy đoán melisma.

## 5. Review và xuất bằng chứng

Streamlit có hai bước tách biệt:
1. Chạy OCR: chọn CPU hoặc GPU; khởi tạo runtime chỉ khi người dùng nhấn nút OCR.
2. Human review: chọn role cuối, CONFIRMED hoặc REJECTED cho từng span; cung cấp mã người kiểm duyệt và ghi chú nếu cần.

Review workflow tạo artifact mới; artifact trước review không bị mutate. Mỗi quyết định được lưu bằng `reviewed_by`, `review_note`, method `human-review-v1`, decision/status và semantic role cuối. CONFIRMED yêu cầu role đã biết; UNKNOWN không thể xác nhận.

UI hiển thị OCR text gốc (read-only), OCR confidence, role confidence, bbox, trang, role và status. Preview vẽ polygon OCR trên chính raster của trang (bbox là geometry dự phòng và đầu vào của evaluator). Có thể xuất toàn bộ artifact cùng source evidence và quyết định review thành JSON.

Không tự xác nhận candidate chỉ dựa trên confidence model.

## 6. Evaluation harness

`evaluate_text_recognition(reference, predicted)` so khớp một-một theo page index và bounding-box IoU, sau đó đo:
- detection precision / recall / F1;
- exact text accuracy trên những region đã match;
- semantic-role accuracy trên những region đã match;
- các span bị miss và các prediction dư.

Reference phải là artifact được người kiểm duyệt xác nhận (`CONFIRMED`) và có role cụ thể. Chuẩn hóa duy nhất trong phép so văn bản là Unicode NFC; không bỏ dấu, không đổi case, không sửa punctuation.

Chi tiết cách tạo corpus và ngưỡng release được mô tả trong `docs/TEXT_RECOGNITION_EVALUATION_VI.md`.

## 7. Release gate và giới hạn

Code phase có thể đạt PASS khi:
1. Python compile thành công.
2. Toàn bộ test suite xanh trên commit cuối của PR.
3. Các test cover OCR polygon/provenance, metadata/staff-lane role suggestions, ambiguity, REVIEW invariants, overlay và evaluation metrics.
4. Streamlit dùng cùng một `PaddleTextRecognitionAgent` và chỉ chạy OCR theo hành động người dùng.

Điều này xác nhận **code-complete**, không chứng minh độ chính xác OCR. Chưa có bộ corpus bản nhạc hợp xướng tiếng Việt được người dùng/human expert gán nhãn trong repository; vì vậy chưa thể tuyên bố 98–100% text accuracy, role accuracy, hoặc live model acceptance. Cần chạy evaluation trên corpus độc lập trước khi bật auto-confirm hoặc coi OCR là production-accepted.
