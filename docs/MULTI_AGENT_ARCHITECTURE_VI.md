# ScoreFlow Multi-Agent Foundation

## Mục tiêu
Tách công đoạn thành worker có hợp đồng dữ liệu rõ ràng, cho phép chạy song
song khi độc lập, lưu checkpoint và cô lập lỗi. Giai đoạn đầu chỉ thêm nền tảng
điều phối; không thay thế Unified Layout Controller, OMR, MusicXML QA hoặc
renderer đang chạy ổn định.

## Task graph theo luồng runtime hiện tại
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

Chỉ hai công việc đọc source độc lập (Source Metadata OCR và Source
Preprocessing) được khởi chạy song song ở giai đoạn đầu. Các bước ghi ra
MusicXML được giữ tuần tự: Lyrics OCR, rest reconciliation, section lyric
normalization, metadata apply và Chord OCR đều tạo artifact kế tiếp. Không
được chạy đồng thời hai writer trên cùng một MusicXML.

Sau layout, MusicXML QA tạo artifact QA riêng trong khi Music Theory QA chỉ đọc
artifact layout; hai bước này có thể chạy song song. Renderer chỉ chạy sau khi
cả hai hoàn tất. REVIEW được truyền tiếp nhưng làm trạng thái cuối thành
REVIEW; FAIL chặn các phụ thuộc nhưng không hủy những nhánh độc lập.

Lưu ý: task graph giữ nguyên thứ tự các bước ghi file đang có trong Streamlit.
Tài liệu pipeline chuẩn mô tả một số bước semantic preflight sớm hơn; việc
đổi thứ tự chỉ thực hiện sau khi có test chứng minh invariant và tương thích
với output thực tế, không âm thầm đổi trong lần thêm orchestrator này.

## Quy tắc an toàn
- Không chạy hai worker cùng ghi một MusicXML/PDF.
- Worker nhận bản sao input/dependency; không chia sẻ mutable state.
- Worker phải trả output có thể serialize thành JSON để checkpoint.
- Không tự suy đoán pitch, duration, tie, lyric extender hoặc system break.
- Chỉ gắn handler với module hiện hữu sau khi xác nhận chữ ký hàm, side effects
  và thứ tự pipeline thực tế.
- Không tích hợp vào Streamlit production hoặc merge main ở giai đoạn này.

## API
build_scoreflow_orchestrator(handlers, max_workers=4) yêu cầu handler cho đủ
15 stage. Handler có dạng Callable[[AgentContext], Any]; output dependency được
truy cập qua context.dependencies["task_name"].

AgentOrchestrator.run(inputs, checkpoint_path=...) trả về PipelineResult.
Checkpoint được ghi bằng temporary file và atomic replace.

## Kiểm thử
```bash
python -m unittest discover -s tests -p 'test_scoreflow_agents.py' -v
python -m unittest discover -s tests -v
```

Bộ test mới kiểm tra parallel execution, dependency ordering, failure isolation,
explicit QA FAIL, REVIEW propagation, cycle detection và checkpoint. Đây chưa
phải bằng chứng rằng toàn bộ pipeline OMR đến PDF có thể chạy song song; cần
adapter integration và end-to-end acceptance tests ở phase kế tiếp.
