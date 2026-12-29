# Chạy HOMR trong môi trường độc lập với ScoreFlow

## Mục tiêu

ScoreFlow có adapter Python gọi HOMR CLI theo từng trang, đọc MusicXML và đưa các ứng viên vào Music Recognition Agent. HOMR không phải dependency của \`requirements.txt\` và không được cài vào môi trường lõi đang pin NumPy 1.26.4.

## Cài HOMR riêng (CPU)

Cài \`uv\` trước, sau đó cài phiên bản đã pin để có thể tái lập benchmark:

\`\`\`bash
uv tool install --python 3.12 "homr[cpu]==1.0.0"
uv tool dir --bin
\`\`\`

HOMR 1.0.0 yêu cầu Python >=3.11 và <3.16. Lệnh trên tạo tool environment độc lập, không sửa môi trường Python của ScoreFlow. Đường dẫn executable thường là \`homr\` trong thư mục bin mà lệnh thứ hai in ra.

HOMR 1.0.0 yêu cầu NumPy >=2.4.2, vì vậy không cài nó vào ScoreFlow core environment đang pin NumPy 1.26.4. Nếu chọn phiên bản HOMR khác, phải kiểm tra lại dependency và license trước khi dùng.

Nếu ScoreFlow chạy trong môi trường khác, đặt biến môi trường \`SCOREFLOW_HOMR_EXECUTABLE\` thành đường dẫn tuyệt đối đến executable:

\`\`\`bash
# macOS / Linux — thay đường dẫn bằng kết quả uv tool dir --bin
export SCOREFLOW_HOMR_EXECUTABLE="$HOME/.local/bin/homr"

# Windows PowerShell — thay đường dẫn bằng kết quả uv tool dir --bin
$env:SCOREFLOW_HOMR_EXECUTABLE = "$env:USERPROFILE\\.local\\bin\\homr.exe"
\`\`\`

Khởi động lại Streamlit sau khi đặt biến môi trường. Trong mục Music Recognition, chọn **Chạy HOMR OMR (môi trường độc lập)**. ScoreFlow chạy từng raster trang trong thư mục tạm, giới hạn thời gian, không dùng shell, và xóa file tạm sau khi xử lý.

## Chạy benchmark trực tiếp từ PDF/ảnh

Không cần tự tạo MusicXML đầu vào. Sau khi cài HOMR riêng và cài requirements của ScoreFlow:

\`\`\`bash
python scripts/benchmark_homr_pdf.py \\
  --input path/to/source.pdf \\
  --report output/homr_benchmark_report.json \\
  --timeout 900
\`\`\`

Có thể truyền executable tường minh:

\`\`\`bash
python scripts/benchmark_homr_pdf.py \\
  --input path/to/source.pdf \\
  --executable "$HOME/.local/bin/homr" \\
  --report output/homr_benchmark_report.json
\`\`\`

Runner:
- gọi Source Analyzer để rasterize và hash nguồn/trang;
- chạy HOMR riêng trên từng trang qua \`HomrMusicRecognitionEngine\`;
- tạo Music Recognition Artifact gắn với source/page SHA-256;
- lưu candidate, bbox ước lượng, exact rational duration/onset, warnings và trạng thái REVIEW vào JSON;
- ghi rõ \`NOT_MEASURED_NO_HUMAN_GROUND_TRUTH\` nếu không có bản nhạc chuẩn đã được con người xác nhận;
- không thay đổi PDF gốc, không tải nguồn lên dịch vụ ngoài, không tự xác nhận candidate và không tự sửa nốt.

Exit code \`0\` nghĩa là engine đã tạo được ít nhất một candidate; \`2\` nghĩa là engine chạy nhưng không trả về candidate; \`3\` nghĩa là benchmark thất bại. Các candidate vẫn cần người kiểm duyệt trong mọi trường hợp.

## Giới hạn và an toàn dữ liệu

- HOMR xuất MusicXML. Adapter chỉ đọc \`score-partwise\` và các event note/rest có thể ánh xạ an toàn sang contract hiện tại.
- Adapter đọc \`backup\`/\`forward\` theo một musical cursor chung trong measure, kế thừa \`divisions\` xuyên measure và cập nhật khi \`divisions\` đổi.
- MusicXML nhiều part bị từ chối an toàn vì observation contract hiện tại chưa giữ được part identity. Không gộp các part có cùng staff/voice number.
- Adapter lấy vị trí từ XML comment \`imgpos\`. Đây là attention point gần ký hiệu, không phải bounding box chính xác. ScoreFlow tạo vùng nhỏ bao quanh điểm này chỉ để liên kết sơ bộ với trang; cảnh báo này được giữ trong artifact.
- HOMR không cung cấp confidence đã hiệu chuẩn trong output CLI. Adapter dùng \`0.0\` làm sentinel “không có confidence”, không phải confidence thấp đã đo.
- Event không có \`imgpos\` bị bỏ qua kèm warning; adapter không bịa vị trí. Tọa độ ngoài trang làm lần chạy thất bại an toàn.
- Mọi candidate vẫn ở \`REVIEW\`. Không tự xác nhận, sửa pitch, bù nhịp, thêm/xóa nốt hoặc suy luận cấu trúc bị thiếu.
- Phiên bản adapter hiện chưa ánh xạ đầy đủ measure geometry, nhiều part/staff phức tạp, lyrics, chord symbols, repeats/endings, tuplet semantics và mọi notation mở rộng. Không dùng output này làm MusicXML ground truth hoặc bản khắc cuối cùng.
- HOMR code thuộc AGPL-3.0 với additional permission cho package \`homr/\`; training/other code thuộc AGPL-3.0 và model weights thuộc CC BY-SA 4.0. Cần rà soát license và điều khoản model weights/training data với mục đích triển khai cụ thể trước khi phân phối hoặc cung cấp dịch vụ. ScoreFlow không đóng gói HOMR hay weights.

## Xác nhận

1. Kiểm tra executable có sẵn trong đúng môi trường chạy Streamlit.
2. Chạy trên một trang đại diện, kiểm tra warnings, candidate count và vị trí overlay bằng mắt.
3. Xác nhận pitch/duration trên bản nhạc chuẩn do con người kiểm duyệt.
4. Không kết luận độ chính xác toàn hệ thống từ một trang, từ CI fixture hoặc chỉ từ \`STRUCTURE_PASS\`.
