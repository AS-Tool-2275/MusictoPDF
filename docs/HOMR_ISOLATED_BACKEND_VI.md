# Chạy HOMR trong môi trường độc lập với ScoreFlow

## Mục tiêu

ScoreFlow có adapter Python gọi HOMR CLI theo từng trang, đọc MusicXML và đưa các ứng viên vào Music Recognition Agent. HOMR không phải dependency của `requirements.txt` và không được cài vào môi trường lõi đang pin NumPy 1.26.4.

## Cài HOMR riêng (CPU)

Cài `uv` trước, sau đó:

```bash
uv tool install --python 3.12 "homr[cpu]"
uv tool dir --bin
```

Lệnh đầu cài HOMR trong tool environment độc lập, không sửa môi trường Python của ScoreFlow. Đường dẫn executable thường là `homr` trong thư mục bin mà lệnh thứ hai in ra.

Nếu ScoreFlow chạy trong môi trường khác, đặt biến môi trường `SCOREFLOW_HOMR_EXECUTABLE` thành đường dẫn tuyệt đối đến executable:

```bash
# macOS / Linux — thay đường dẫn bằng kết quả uv tool dir --bin
export SCOREFLOW_HOMR_EXECUTABLE="$HOME/.local/bin/homr"

# Windows PowerShell — thay đường dẫn bằng kết quả uv tool dir --bin
$env:SCOREFLOW_HOMR_EXECUTABLE = "$env:USERPROFILE\.local\bin\homr.exe"
```

Khởi động lại Streamlit sau khi đặt biến môi trường. Trong mục Music Recognition, chọn **Chạy HOMR OMR (môi trường độc lập)**. ScoreFlow chạy từng raster trang trong thư mục tạm, giới hạn thời gian, không dùng shell, và xóa file tạm sau khi xử lý.

## Giới hạn và an toàn dữ liệu

- HOMR xuất MusicXML. Adapter chỉ đọc `score-partwise` và các event note/rest có thể ánh xạ an toàn sang contract hiện tại.
- Adapter lấy vị trí từ XML comment `imgpos`. Đây là attention point gần ký hiệu, không phải bounding box chính xác. ScoreFlow tạo vùng nhỏ bao quanh điểm này chỉ để liên kết sơ bộ với trang; cảnh báo này được giữ trong artifact.
- HOMR không cung cấp confidence đã hiệu chuẩn trong output CLI. Adapter dùng `0.0` làm sentinel “không có confidence”, không phải confidence thấp đã đo.
- Event không có `imgpos` bị bỏ qua kèm warning; adapter không bịa vị trí. Tọa độ ngoài trang làm lần chạy thất bại an toàn.
- Mọi candidate vẫn ở `REVIEW`. Không tự xác nhận, sửa pitch, bù nhịp, thêm/xóa nốt hoặc suy luận cấu trúc bị thiếu.
- Phiên bản adapter hiện chưa ánh xạ đầy đủ measure geometry, nhiều part/staff phức tạp, lyrics, chord symbols, repeats/endings, tuplet semantics và mọi notation mở rộng. Không dùng output này làm MusicXML ground truth hoặc bản khắc cuối cùng.
- HOMR và model weights có điều khoản license riêng. Cần rà soát AGPL-3.0, additional permissions và CC BY-SA/training-data notices với mục đích triển khai cụ thể trước khi phân phối hoặc cung cấp dịch vụ. ScoreFlow không đóng gói HOMR hay weights.

## Xác nhận

1. Kiểm tra executable có sẵn trong đúng môi trường chạy Streamlit.
2. Chạy trên một trang đại diện, kiểm tra warnings, candidate count và vị trí overlay bằng mắt.
3. Xác nhận pitch/duration trên bản nhạc chuẩn do con người kiểm duyệt.
4. Không kết luận độ chính xác toàn hệ thống từ một trang hoặc từ CI fixture.
