# ScoreFlow Multi-Agent Foundation

## Mục tiêu
Tách công đoạn thành worker có hợp đồng dữ liệu rõ ràng, cho phép chạy song
song khi độc lập, lưu checkpoint và cô lập lỗi. Giai đoạn đầu chỉ thêm nền tảng
điều phối; không thay thế Unified Layout Controller, OMR, MusicXML QA hoặc
renderer đang chạy ổn định.

## Task graph
```text
source_preprocess
        |
       OMR
      /   \
 lyrics   chord
      \   /
   musicxml_qa
        |
      layout
        |
    render_pdf
        |
   pdf_visual_qa
        |
independent_validator
```

Lyrics OCR và Chord OCR chỉ chạy song song sau khi OMR hoàn tất và tạo output
ổn định. MusicXML QA là merge gate; layout chỉ nhận MusicXML đã qua QA. PDF
Visual QA và Independent Validator là release gates. REVIEW được truyền tiếp
nhưng làm trạng thái cuối thành REVIEW; FAIL chặn các phụ thuộc nhưng không
hủy những nhánh độc lập.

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
9 stage. Handler có dạng Callable[[AgentContext], Any]; output dependency được
truy cập qua context.dependencies["task_name"].

AgentOrchestrator.run(inputs, checkpoint_path=...) trả về PipelineResult.
Checkpoint được ghi bằng temporary file và atomic replace.

## Kiểm thử
```bash
python -m unittest tests.test_scoreflow_agents -v
python -m unittest discover -s tests -v
```

Bộ test mới kiểm tra parallel execution, dependency ordering, failure isolation,
REVIEW propagation, cycle detection và checkpoint. Đây chưa phải bằng chứng
rằng toàn bộ pipeline OMR đến PDF có thể chạy song song; cần adapter integration
và end-to-end acceptance tests ở phase kế tiếp.
