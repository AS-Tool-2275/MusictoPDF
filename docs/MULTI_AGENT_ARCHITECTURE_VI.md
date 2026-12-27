# ScoreFlow Multi-Agent Foundation

## Mục tiêu và mô hình phối hợp

ScoreFlow dùng DAG có điều phối, không phải các Agent tự ý sửa cùng một file.
Mỗi stage có input/output artifact riêng và hợp đồng dữ liệu rõ ràng.

- **Độc lập (parallel):** chỉ chạy song song khi cùng đọc input bất biến và ghi
  artifact khác nhau; không có phụ thuộc dữ liệu giữa chúng.
- **Tiếp sức (sequential):** phải chờ đủ dependency PASS hoặc REVIEW rồi mới
  nhận artifact đầu ra của bước trước. REVIEW chỉ cho phép đi tiếp để hoàn tất
  chẩn đoán/preview; kết quả cuối vẫn REVIEW và không phải bản phát hành.
- **Không chia sẻ writer:** hai Agent không được cùng sửa một MusicXML/PDF.
  Muốn song song hai nhánh ghi dữ liệu thì phải có artifact nhánh riêng và một
  bước merge xác định, có kiểm tra xung đột.
- **FAIL/BLOCKED:** chặn các bước phụ thuộc; nhánh độc lập không liên quan vẫn
  được chạy để lưu thêm chẩn đoán.
- Mọi stage phải có đường phụ thuộc tới `knowledge_curator` (terminal); builder từ
  chối DAG có stage mồ côi. `independent_validator` vẫn là cổng phát hành bản nhạc.

## Task graph hiện tại

```text
ĐỘC LẬP (cùng đọc source, ghi artifact riêng)
  source_metadata ───────────────────────────────┐
  source_preprocess → OMR → lyrics_ocr            │
  knowledge_research ─────────────────────────────┤
                           ↓                      │
                    rest_reconciliation           │
                           ↓                      │
                  section_lyric_normalization      │
                           ↓                      │
  metadata_apply ←────────────────────────────────┘
        ↓
    chord_ocr → typography_resolution → layout
                                      ↓
                                  musicxml_qa
                                  /         \
                   ĐỘC LẬP sau QA             ĐỘC LẬP sau QA
                 musicxml_theory_qa       musicxml_integrity_qa
                                  \         /
                                     ↓
                                  render_pdf
                                     ↓
                                 pdf_visual_qa
                                     ↓
                            independent_validator
                                      ↓
                               knowledge_curator
```

| Agent / stage | Phối hợp | Nhiệm vụ và ranh giới |
|---|---|---|
| `source_metadata` | Độc lập | Đọc tiêu đề, tác giả, metadata nguồn; không sửa nốt. |
| `source_preprocess` | Độc lập | Xử lý trang, ảnh, vùng nguồn; ghi artifact riêng. |
| `omr` | Tiếp sức | Nhận diện khuông, nốt, rest và cấu trúc; không tự sửa nội dung. |
| `lyrics_ocr` | Tiếp sức | Nhận diện lời, ánh xạ âm tiết; melisma dùng extender MusicXML. |
| `omr_rest_reconciliation` | Tiếp sức | Chỉ đối chiếu rest biên bằng chứng; không thêm rest để lấp nhịp. |
| `section_lyric_normalization` | Tiếp sức | Chuẩn hóa số khổ/section, không đổi lời hoặc nốt. |
| `source_metadata_apply` | Tiếp sức | Áp dụng metadata sau khi có cả metadata và MusicXML đã chuẩn hóa. |
| `chord_ocr` | Tiếp sức | Nhận diện hợp âm từ source và ghi artifact mới; cần OMR và ảnh nguồn đã preprocess. |
| `typography_resolution` | Tiếp sức | Chuẩn hóa cách hiển thị hợp âm, không thay đổi định danh hợp âm. |
| `layout` | Tiếp sức | Một layout authority; điều chỉnh tọa độ/ngắt hệ/trang, không đổi giá trị âm nhạc. |
| `musicxml_qa` | Tiếp sức | Kiểm tra MusicXML; chỉ cho phép sửa type/dot nếu suy ra chính xác từ duration. |
| `musicxml_theory_qa` | Độc lập sau QA | Read-only; kiểm tra lý thuyết, ký hiệu trên đúng artifact QA đầu ra. |
| `musicxml_integrity_qa` | Độc lập sau QA | Read-only; đối chiếu cấu trúc trước/sau QA, tie, slur, accidental, lyric extender, repeat, pickup, note/rest và duration. |
| `render_pdf` | Tiếp sức | Chờ cả hai QA; chỉ render MusicXML đã kiểm tra, không có layout thứ hai. |
| `pdf_visual_qa` | Tiếp sức | Đọc PDF thật; kiểm tra text/staff geometry, overflow, khoảng cách lời-nốt. |
| `independent_validator` | Tiếp sức | Đối chiếu pitch/duration, rests, accidental, tie/slur, tuplet, beam, divisions, key/time, repeat/ending; lyric text/verse/syllabification/melisma/note mapping; direction/tempo/dynamics/chord identity; và kết quả PDF thật để quyết định PASS/REVIEW/FAIL. Tọa độ/font có thể đổi, ngữ nghĩa không được đổi. |
| `knowledge_research` | Độc lập | Nghiên cứu nguồn chính thống; tạo candidate có bằng chứng, không sửa score. |
| `knowledge_curator` | Tiếp sức cuối | Chờ Research + Validator + Integrity; khử trùng lặp, cách ly mâu thuẫn, lưu tri thức và kinh nghiệm. |

Các stage sau MusicXML QA được thiết kế chạy song song vì chúng đều chỉ đọc
cùng một artifact bất biến: Theory QA kiểm tra logic/ký hiệu; Integrity QA so
sánh file trước và sau QA. Renderer phải chờ cả hai.

## Knowledge & Research Layer

- `knowledge_research` là nhánh độc lập, chạy song song với Source Metadata/Preprocess. Agent nhận provider được inject; không giả lập Internet khi provider vắng mặt.
- `knowledge_curator` tiếp sức sau Research, Independent Validator và Integrity QA. Curator loại trùng, cách ly mâu thuẫn, lưu bằng chứng và kinh nghiệm.
- Tri thức chuẩn nằm trong `knowledge/verified_principles.json`; danh mục nguồn trong `knowledge/sources.json`. Knowledge Base theo run được ghi nguyên tử vào `knowledge/knowledge_base.json` (hoặc đường dẫn bền vững từ biến môi trường `SCOREFLOW_KNOWLEDGE_STORE`). Mọi adapter nạp riêng các mục VERIFIED vào context; PENDING không được dùng như quy tắc.
- Một nguồn W3C quy phạm có thể xác nhận quy tắc chuẩn; tài liệu chính thức cần hai host độc lập. Thiếu nguồn/bằng chứng chỉ ở PENDING.
- Mọi Agent đọc chung các mục VERIFIED khi bắt đầu stage; Research nhận cả tri thức hiện có để tránh lặp và tìm khoảng trống. Một lần chạy thành công chỉ là quan sát, không thành quy tắc tổng quát. Promotion heuristic cần tối thiểu 3 run, 3 backtest PASS và regression test ID. Không cập nhật model weights hoặc tự sửa code.

## Runtime adapters

`build_runtime_handlers(omr_runner=...)` tạo các handler cho đủ 18 stage.
Adapter không import Streamlit. OMR runner được inject vì wrapper hiện tại
`_recognize_with_source_notation` nằm trong `scoreflow_ui.py` và phụ thuộc
vào cách app truyền source meter/key.

OMR runner phải có chữ ký tương thích với
`scoreflow_ui._recognize_with_source_notation`:
`runner(input_paths, output_path, *, page_layout, pages, json_output,
progress_callback, source_meter, source_key_fifths)`.

### Quy tắc artifact

- Mỗi writer tạo artifact mới; không sửa đè MusicXML đầu vào của stage.
- Manifest trả về đường dẫn artifact và report để stage phụ thuộc dùng đúng file.
- Stage không áp dụng cho loại đầu vào trả `SKIPPED`; trạng thái này không chặn pipeline và vẫn hiển thị riêng.
- Handler thiếu `status` chuyển REVIEW, không mặc định PASS; exception hạ tầng không kích hoạt content repair.
- REVIEW có thể đi tiếp để chẩn đoán/preview nhưng phải giữ REVIEW ở kết quả cuối;
  không được coi là PASS/release-ready.
- FAIL chặn các stage phụ thuộc; nhánh độc lập không liên quan vẫn hoàn tất.
- `.mxl` bị từ chối rõ ràng cho đến khi có adapter giải nén an toàn.

## Acceptance contract đã xác nhận

- Output 16:9 landscape (16 x 9 inch; 406.4 x 228.6 mm) cho màn hình TV.
- Pitch và duration được so sánh 100% với nguồn đã xác nhận. Với ảnh/PDF, chỉ MusicXML đối chứng do người dùng tải lên mới xác nhận nguồn cho Release PASS; OMR không tự xác nhận chính nó và chỉ tạo Preview/REVIEW nếu thiếu file đối chứng.
- Có thể đổi vị trí hình học nhưng không được đổi giá trị nốt.
- Không tự thêm note/rest để làm đủ nhịp; không tự xóa sự kiện âm nhạc không có bằng chứng.
- Tie, slur, accidental, repeat/ending, pickup, divisions, key/time, clef, rests, tuplets, beams và measure boundary phải được bảo toàn.
- Lời ca phải giữ nguyên văn bản, số verse, syllabic begin/middle/end, melisma extender start/continue/stop và mapping lời-vào-nốt.
- Direction words, rehearsal text, tempo, dynamics, harmony/chord identity và figured bass phải được bảo toàn; chỉ thuộc tính hiển thị như tọa độ/font/placement được phép thay đổi.
- Một âm tiết có thể ứng với một nốt hoặc nhiều nốt; melisma dùng lyric extender
  `start/continue/stop`, không lặp chữ trên từng nốt.
- Khi lời dài, Layout tự thử cỡ chữ toàn bài theo các mức 100%, 95%, 90%, 85%; không được nhỏ hơn 85% cỡ ban đầu. Nếu vẫn không đạt, chuyển REVIEW thay vì ép chữ hoặc làm sai mapping lời ca.
- Lời không được chạm/gần nốt; tránh trang cuối hoặc trang bất kỳ có khoảng trắng lớn.

## Quy tắc sửa lỗi

Không có Agent nào được phép “tự đoán” nội dung nhạc. Repair hook chỉ được
dùng cho lỗi xác định, có mã lỗi, có phép sửa xác định và có QA chạy lại.
Không chạy repair hook sau exception/infrastructure error. Không bật tự sửa
pitch, duration, tie, slur, accidental, repeat hoặc lyric mapping khi chưa có
bằng chứng và xác nhận.

## Kết quả rà soát flow hiện tại

1. DAG hiện có 18 stage và đã được nối vào nút Process trong `scoreflow_ui.py`
   dưới lựa chọn `Multi-Agent DAG (Preview)`. `Production – Legacy ổn định`
   vẫn là mặc định; DAG chưa thay thế production flow.
2. Theory QA trước đây đọc artifact từ Layout, trong khi Renderer nhận artifact
   sau MusicXML QA. Đây là sai khác phiên bản kiểm tra; graph mới buộc Theory QA
   đọc đúng artifact mà Renderer sử dụng.
3. Đã thêm MusicXML Integrity QA để so sánh artifact trước/sau MusicXML QA.
   Chỉ cho phép khác biệt note-level `type/dot` khi duration không đổi; các
   khác biệt trong pitch, duration, tie, slur, accidental, lyrics/extenders,
   key/time/clef, repeat/endings, rest và cấu trúc measure sẽ FAIL.
4. Đã thêm kiểm tra kết nối để từ chối task không có đường tới final validator.
5. Các bước ghi MusicXML vẫn tuần tự. Không tách Chord OCR/Lyrics OCR song song
   vì hiện chúng sử dụng chuỗi artifact tích lũy; muốn tách phải thiết kế
   branch-local MusicXML và deterministic merge, tránh writer race.
6. Hiện vẫn giữ hai orchestration paths: DAG adapters và pipeline Legacy trong
   `scoreflow_ui.py`. DAG chỉ chạy khi người dùng chọn Preview; Legacy vẫn là
   mặc định. Chưa xóa Legacy trước khi hoàn tất backtest và đối chiếu output
   thật trên bộ source đại diện.
7. Research provider chưa được nối vào dịch vụ web runtime; không inject provider
   thì stage SKIPPED có ghi nhận, không tuyên bố đã nghiên cứu. Preview hiện
   khóa Format 2027 + Verovio; MXL và manual measure-merge bị chặn cho đến khi
   có adapter riêng. Với PDF/ảnh, uploader MusicXML đối chứng là tùy chọn nhưng
   bắt buộc để xét Release PASS; không chấp nhận self-attestation trước OMR.
   Checkpoint được lưu theo từng Streamlit session để tránh ghi đè giữa người dùng,
   phục vụ monitoring nhưng chưa có resume-from-checkpoint.

## Giới hạn còn lại

- Checkpoint ghi trạng thái nguyên tử; resume từ checkpoint chưa được triển khai.
- REVIEW vẫn cho phép các bước sau chạy để tạo preview/diagnostic, nhưng kết quả
  cuối không được đánh dấu release-ready.
- Chưa có backtest end-to-end được xác nhận trên bộ source đại diện. Cần chạy lại HAC_Final và các source khác trong runtime có Verovio, sau đó yêu cầu PDF Visual QA đạt PASS; CI unit-test không thay thế kiểm thử hình ảnh đầu ra.
- DAG vẫn là Preview opt-in. Chỉ chuyển thành mặc định sau khi backtest chứng minh pitch/duration, lyrics/melisma, chord/direction semantics và PDF geometry đạt acceptance contract.
- PDF QA xác nhận khổ 16:9 landscape (406.4 × 228.6 mm, dung sai 0.5 mm) và cảnh báo REVIEW khi trang có từ hai hệ khuông trở lên nhưng độ phủ chiều dọc dưới 28%; ngưỡng cần hiệu chỉnh qua backtest.
- Với ảnh/PDF, nếu chưa có MusicXML đối chứng được tải lên và xác minh, Independent Validator không được PASS; self-attestation trước OMR không được chấp nhận.
- Bounded post-render auto-correction loop chưa triển khai; lỗi geometry hiện
  phải REVIEW/block thay vì tuyên bố tự sửa xong.

## Kiểm thử

```bash
python -m unittest discover -s tests -p 'test_scoreflow_agents*.py' -v
python -m unittest discover -s tests -v
```
