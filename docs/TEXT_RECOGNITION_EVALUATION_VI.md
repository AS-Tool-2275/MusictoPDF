# Evaluation corpus cho Vietnamese Text Recognition

## 1. Mục tiêu

Đánh giá riêng bốn thành phần:
1. Text region detection — phát hiện đúng vùng chứa văn bản.
2. OCR exact text — nhận đúng từng ký tự, dấu tiếng Việt, dấu câu và khoảng trắng đã định nghĩa trong protocol.
3. Semantic role — TITLE / COMPOSER / LYRIC / VERSE_MARKER / CHORD / CREDIT.
4. Provenance — bbox, page index, source hash và page raster hash trỏ về đúng nguồn.

Không gộp OCR confidence với semantic-role confidence. Không dùng một confidence threshold để xác nhận đồng thời cả hai.

## 2. Định dạng reference

Dùng `TextRecognitionArtifact` làm human reference. Mỗi span chuẩn phải:
- có `status=CONFIRMED`;
- có role khác UNKNOWN;
- chứa text đúng theo hình nguồn, không sửa chính tả;
- trỏ tới đúng source SHA-256 và page raster SHA-256;
- có bbox chuẩn được người kiểm duyệt đặt.

Ví dụ cách tạo reference từ các span đã được xác nhận:

~~~python
from scoreflow.recognition.contracts import (
    RecognitionStatus, TextRecognitionArtifact, TextRole, TextSpan,
)
from scoreflow.evidence import NormalizedBoundingBox, SourceEvidence

reference = TextRecognitionArtifact(
    source_sha256=source.source_sha256,
    producer_id="human-reference-v1",
    spans=(
        TextSpan(
            span_id="gold-title-001",
            text="Lúa và cỏ lùng",
            role=TextRole.TITLE,
            confidence=1.0,
            status=RecognitionStatus.CONFIRMED,
            evidence=SourceEvidence(
                source_sha256=source.source_sha256,
                page_image_sha256=source.pages[0].image_sha256,
                page_index=0,
                bbox=NormalizedBoundingBox(0.30, 0.04, 0.40, 0.05),
                region_label="human-confirmed-title",
            ),
            source_order=0,
        ),
    ),
)
~~~

BBox ví dụ chỉ minh họa schema, không phải ground truth của bất kỳ bản nhạc nào.

## 3. Tách dữ liệu

- Chia train/dev/test theo **source document**, không chia các trang của cùng một PDF vào nhiều tập.
- Giữ đầy đủ nguồn gốc, hash, phiên bản OCR, model, thiết bị và preprocessing config.
- Corpus test cần có bản scan, ảnh chụp, PDF vector, nhiều khuông, nhiều phiên khúc, hợp âm, metadata, dấu tiếng Việt và chất lượng ảnh khác nhau.
- Gán nhãn kép cho một phần corpus; adjudicate bất đồng trước khi tính chỉ số.
- Giữ các trường hợp text mơ hồ ở UNKNOWN/REVIEW trong reference policy, không ép thành role suy đoán.

## 4. Chạy evaluator

~~~python
from scoreflow.recognition.evaluation import evaluate_text_recognition
from scoreflow.recognition import PaddleTextRecognitionAgent

predicted = PaddleTextRecognitionAgent().recognize(source)
metrics = evaluate_text_recognition(reference, predicted, minimum_bbox_iou=0.50)
print(metrics.to_dict())
~~~

Evaluator dùng geometry-first one-to-one matching theo page và bbox IoU. Text equality so theo Unicode NFC, giữ nguyên dấu, case và punctuation. False positives, missed spans, exact text errors và role errors được báo riêng.

## 5. Release metrics

Các chỉ số bắt buộc:
- detection precision, recall, F1;
- exact text accuracy trên regions đã match;
- role accuracy trên regions đã match;
- confusion matrix theo role;
- metrics phân tầng theo page/source type, confidence bucket và vai trò;
- tỷ lệ UNKNOWN/REVIEW và tỷ lệ human override.

Mục tiêu sản phẩm 98–100% là target đo trên test corpus, không phải mặc định của model. Chỉ xem OCR là production-accepted khi:
- ngưỡng đã được thống nhất trước khi chạy final test;
- test corpus không tham gia tuning;
- mỗi role quan trọng có đủ sample đại diện;
- không có regression nghiêm trọng theo document/page condition;
- false positive từ chord/lyric/title/composer được kiểm tra riêng.

Không đưa kết quả accuracy giả định hoặc số liệu benchmark của nhà cung cấp thành kết quả ScoreFlow. CI hiện tại kiểm tra logic/contract bằng fake OCR pipeline; không tự động tải weights và không đo live Vietnamese hymn corpus.
