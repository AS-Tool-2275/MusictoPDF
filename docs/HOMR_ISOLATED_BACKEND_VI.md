# HOMR CPU backend trong môi trường tách biệt với ScoreFlow

## Cách hoạt động trên Streamlit

ScoreFlow hỗ trợ ba lựa chọn, theo thứ tự ưu tiên:

1. Nếu đặt `SCOREFLOW_HOMR_EXECUTABLE`, ScoreFlow gọi đúng executable được cấu hình.
2. Nếu không đặt biến này và tìm thấy `homr`, ScoreFlow dùng HOMR CLI đã cài sẵn.
3. Nếu không có HOMR CLI nhưng có `uv`, ScoreFlow chạy HOMR CPU qua một môi trường tool riêng:
   
   ```bash
   uv tool run --python 3.12 --from "homr[cpu]==1.0.0" --isolated homr page.png
   ```

`uv` được ghim trong `requirements.txt`; HOMR và các thư viện/model của nó không được cài vào ScoreFlow core. Đây là điều cần thiết vì core hiện ghim NumPy 1.26.4, trong khi HOMR 1.0.0 cần NumPy mới hơn. `uv tool run` tạo môi trường tool tách biệt và lưu package trong cache của uv.

Trong app, mở phần Music Recognition và chọn **Chạy HOMR OMR · CPU cô lập**. Lần đầu, uv có thể phải tải HOMR, các dependency CPU và model. Thời gian xử lý phụ thuộc kết nối mạng, số trang và tài nguyên máy chủ. Streamlit Cloud có thể giới hạn CPU, bộ nhớ, thời gian chạy và dung lượng cache; do đó không thể bảo đảm mọi tài liệu hoặc mọi lần chạy đều hoàn tất trên Cloud.

Nếu cả `homr` và `uv` không có trong PATH, nút chạy bị khóa; người dùng vẫn có thể nạp OMR JSON tương thích.

## Cài HOMR riêng khi chạy local

Nếu muốn dùng một HOMR tool đã cài riêng, thay vì để ScoreFlow tự chạy bằng uv:

```bash
uv tool install --python 3.12 "homr[cpu]==1.0.0"
uv tool dir --bin
```

Đặt `SCOREFLOW_HOMR_EXECUTABLE` thành đường dẫn tuyệt đối đến `homr` và khởi động lại Streamlit.

Có thể cấu hình launcher là `uv` để dùng môi trường cô lập hoặc đặt launcher trực tiếp là `uvx`. Biến môi trường có ưu tiên cao hơn phát hiện tự động.

## Benchmark trực tiếp từ PDF/ảnh

Không cần tự tạo MusicXML đầu vào. Sau khi cài requirements của ScoreFlow và có HOMR hoặc uv:

```bash
python scripts/benchmark_homr_pdf.py \
  --input path/to/source.pdf \
  --report output/homr_benchmark_report.json \
  --timeout 900
```

Có thể truyền executable tường minh:

```bash
python scripts/benchmark_homr_pdf.py \
  --input path/to/source.pdf \
  --executable uv \
  --report output/homr_benchmark_report.json
```

Runner:
- gọi Source Analyzer để rasterize và hash nguồn/trang;
- chạy HOMR qua `HomrMusicRecognitionEngine` từng trang một;
- tạo Music Recognition Artifact gắn với source/page SHA-256;
- lưu candidate, bbox ước lượng, exact rational duration/onset, warnings và trạng thái REVIEW vào JSON;
- ghi `NOT_MEASURED_NO_HUMAN_GROUND_TRUTH` nếu không có bản nhạc chuẩn đã được con người xác nhận;
- không thay đổi PDF gốc, không tải nguồn lên dịch vụ ngoài, không tự xác nhận candidate và không tự sửa nốt.

Exit code `0` nghĩa là engine tạo được ít nhất một candidate; `2` nghĩa là engine chạy nhưng không trả về candidate; `3` nghĩa là benchmark thất bại. Các candidate vẫn cần người kiểm duyệt trong mọi trường hợp.

## Giới hạn và an toàn

- HOMR xuất MusicXML. Adapter chỉ đọc `score-partwise` và các event note/rest có thể ánh xạ an toàn sang contract hiện tại.
- Adapter đọc `backup`/`forward` theo musical cursor trong measure, kế thừa `divisions` xuyên measure và cập nhật khi `divisions` đổi.
- MusicXML nhiều part bị từ chối an toàn vì observation contract chưa giữ được part identity.
- Adapter lấy vị trí từ XML comment `imgpos`. Đây là attention point gần ký hiệu, không phải bounding box chính xác. ScoreFlow tạo vùng nhỏ bao quanh điểm này chỉ để liên kết sơ bộ với trang.
- HOMR không cung cấp confidence đã hiệu chuẩn trong output CLI. Adapter dùng `0.0` làm sentinel “không có confidence”, không phải confidence thấp đã đo.
- Event không có `imgpos`, chord note mồ côi, rest thiếu duration, note không có pitch/duration hoặc beam không hoàn chỉnh được gắn warning `OMR_INCOMPLETE`; bridge OMR-to-MusicXML chặn xuất khi gặp các warning này. Adapter không bịa vị trí. Tọa độ ngoài trang làm lần chạy thất bại an toàn.
- Những ngữ nghĩa không được mô hình hóa (ví dụ slur, tuplet/time-modification, lyric/harmony từ engine, repeat/ending, dynamic/direction, non-regular barline, mid-score key/time/clef change, accidental ngoài profile) được gắn `UNSUPPORTED_SEMANTIC`; bridge chặn xuất MusicXML thay vì bỏ qua ký hiệu.
- Mọi candidate vẫn ở `REVIEW`. Không tự xác nhận, sửa pitch, bù nhịp, thêm/xóa nốt hoặc suy luận cấu trúc bị thiếu.
- Adapter chưa ánh xạ đầy đủ nhiều part, measure geometry, lyrics, chord symbols, repeats/endings, tuplet semantics và mọi notation mở rộng. Với nội dung này, hãy dùng luồng nạp MusicXML đã được kiểm duyệt ở Bước 4 hoặc xử lý nguồn trước khi chuyển đổi. Không dùng candidate output làm MusicXML ground truth hoặc bản khắc cuối cùng.
- HOMR code có AGPL-3.0 với additional permission cho package `homr/`; các phần khác và model weights có điều khoản riêng (bao gồm CC BY-SA 4.0 cho weights). Cần rà soát license và điều khoản model weights/training data với mục đích triển khai cụ thể. ScoreFlow không đóng gói HOMR hay weights.

## Xác nhận trước khi dùng kết quả

1. Kiểm tra executable `homr` hoặc `uv` có sẵn trong đúng môi trường chạy Streamlit.
2. Chạy trên một trang đại diện, kiểm tra warnings, candidate count và vị trí overlay bằng mắt.
3. Xác nhận pitch/duration với bản nhạc chuẩn do con người kiểm duyệt.
4. Không kết luận độ chính xác toàn hệ thống từ một trang, từ CI fixture hoặc chỉ từ kết quả cấu trúc.
