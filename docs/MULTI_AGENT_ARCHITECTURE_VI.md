# ScoreFlow Multi-Agent Foundation

## Mục tiêu

Tách các công đoạn thành worker có hợp đồng dữ liệu rõ ràng, cho phép chạy song
song ở những nhánh độc lập, lưu checkpoint và cô lập lỗi. Bộ điều phối không
thay thế các thuật toán OMR, lyric OCR, chord OCR, Unified Layout Controller,
MusicXML QA hoặc renderer đang có.

## Task graph theo luồng runtime

```text
source_metadata     source_preprocess
       \                 /
        \               /
                OMR
                 |
             lyrics_ocr
                 |
       omr_rest_reconciliation
                 |
      section_lyric_normalization
                 |
        source_metadata_apply
                 |
              chord_ocr
                 |
       typography_resolution
                 |
               layout
              /      \
     musicxml_qa   musicxml_theory_qa
              \      /
              render_pdf
                  |
             pdf_visual_qa
                  |
        independent_validator
```

Chỉ Source Metadata OCR và Source Preprocessing được khởi chạy song song vì
chúng cùng đọc source nhưng ghi artifact riêng. Các bước ghi MusicXML tiếp theo
được tuần tự hóa. Sau layout, semantic QA và read-only Theory QA có thể chạy
song song; renderer chờ cả hai hoàn tất.

## Runtime adapters

`build_runtime_handlers(omr_runner=...)` tạo handler thật cho đủ 15 stage.
Adapter không import Streamlit. OMR runner được inject vì wrapper hiện tại
`_recognize_with_source_notation` nằm trong `scoreflow_ui.py` và phụ thuộc
vào cách app truyền source meter/key.

Ví dụ khung cấu hình:

```python
from scoreflow_agents import build_runtime_handlers, build_scoreflow_orchestrator

handlers = build_runtime_handlers(omr_runner=omr_runner)
pipeline = build_scoreflow_orchestrator(handlers, max_workers=4)

result = pipeline.run(
    inputs={
        "scoreflow": {
            "source_paths": ["/work/source.pdf"],
            "workdir": "/work/run-001",
            "selected_pdf_pages": None,
            "language": "vie+eng",
            "dpi": 300,
            "omr_options": {
                "page_layout": "auto",
                "pages": None,
                "source_meter": None,
                "source_key_fifths": None,
            },
            "layout_options": {
                "page_width_mm": 406.4,
                "page_height_mm": 228.6,
                "margin_mm": 6.35,
                "systems_per_page": 4,
                "lyric_font_size_pt": 14.0,
            },
            "render_options": {
                "page_width_mm": 406.4,
                "page_height_mm": 228.6,
                "margin_mm": 6.35,
                "systems_per_page": 4,
                "lyric_font_size_pt": 32.95,
            },
        }
    },
    checkpoint_path="/work/run-001/checkpoint.json",
)
```

Các thông số page/font trong ví dụ chỉ minh họa cấu trúc API, không phải profile
mặc định của sản phẩm. Khi nối Streamlit phải truyền đúng các giá trị đã chọn
trong giao diện, bao gồm font file, profile trang, meter/key override và các
ô partial được người dùng xác nhận.

OMR runner phải có chữ ký tương thích với
`scoreflow_ui._recognize_with_source_notation`:
`runner(input_paths, output_path, *, page_layout, pages, json_output,
progress_callback, source_meter, source_key_fifths)`.

### Quy tắc artifact

- Mỗi writer tạo một artifact mới; không sửa đè MusicXML đầu vào của stage.
- Manifest trả về đường dẫn artifact và report để stage phụ thuộc dùng chính xác.
- Stage không áp dụng cho loại đầu vào (ví dụ OMR với MusicXML upload) trả
  `SKIPPED`; trạng thái này không chặn pipeline.
- REVIEW được truyền tiếp và làm trạng thái pipeline cuối thành REVIEW.
- FAIL chặn các stage phụ thuộc; nhánh độc lập vẫn có thể hoàn tất.
- .mxl hiện bị từ chối rõ ràng cho đến khi có adapter giải nén an toàn.
- Independent Validator so sánh chuỗi sự kiện pitched (pitch, duration, voice,
  staff) giữa MusicXML đầu vào OMR và bản QA cuối. Rest biên có thể được xử lý
  bởi stage reconciliation, nhưng pitched events không được tự ý thay đổi.

## An toàn âm nhạc

Không được tự suy đoán pitch, duration, tie, lyric extender hoặc system break.
Melisma vẫn phải giữ một lyric text ở nốt đầu và extender start/continue/stop
trên các nốt kéo dài. Các báo cáo không chắc chắn phải là REVIEW, không tự
chuyển thành PASS.

## Giới hạn hiện tại

- Checkpoint hiện ghi trạng thái nguyên tử; khôi phục/resume từ checkpoint chưa
  được triển khai.
- Runtime adapters đã có, nhưng chưa được nối vào Streamlit production.
- Chưa có backtest end-to-end được xác nhận trên bộ source đại diện.
- Cần kiểm tra cấu hình layout/font thực tế từ UI trước khi bật pipeline mới.

## Kiểm thử

```bash
python -m unittest discover -s tests -p 'test_scoreflow_agents*.py' -v
python -m unittest discover -s tests -v
```
