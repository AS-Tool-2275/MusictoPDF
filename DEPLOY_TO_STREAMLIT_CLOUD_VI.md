# Hướng dẫn deploy ScoreFlow lên Streamlit Community Cloud

## A. Chuẩn bị GitHub repository

1. Tải và giải nén `ScoreFlow_Streamlit_CommunityCloud_1_6_0.zip`.
2. Tạo một GitHub repository mới. Có thể chọn **Private** nếu bạn không muốn công khai source code; liên kết Streamlit Community Cloud với GitHub account có quyền truy cập repository.
3. Đưa toàn bộ nội dung đã giải nén vào **root** repository. Không upload ZIP như một file duy nhất.
4. Commit và push nhánh `main`.

Có thể dùng GitHub Desktop (Add existing repository) hoặc Git CLI:

```bash
git init
git add .
git commit -m "Deploy ScoreFlow Community Cloud 1.6.0"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/scoreflow-community.git
git push -u origin main
```

## B. Tạo Streamlit app

1. Mở https://share.streamlit.io/ và đăng nhập bằng GitHub.
2. Chọn **Create app** → **Yup, I have an app**.
3. Chọn repository, branch `main`, file path `app.py`.
4. Mở **Advanced settings** và chọn **Python 3.11**.
5. Nhấn Deploy. Streamlit sẽ tạo URL dạng `https://<subdomain>.streamlit.app/`.

**Quan trọng — phiên bản Python được khóa theo lần tạo app:** Score Reader 0.2.5 yêu cầu Python >=3.10 và <3.12; TensorFlow 2.15.1 trong dependency chain có wheel phù hợp với Python 3.11 nhưng không phải Python 3.14. Vì vậy phải chọn **Python 3.11** trong Advanced settings trước khi nhấn Deploy.

### Nếu app hiện tại đã chạy Python 3.14.x

Dấu hiệu xác nhận là log có dòng `Using Python 3.14.x environment`. Trong trường hợp này:

1. **Không chỉ sửa `requirements.txt`, thêm `runtime.txt`, push commit hoặc bấm Reboot** — các thao tác đó không đổi Python runtime của app đã tạo.
2. Trước khi xóa app, lưu lại mọi giá trị trong **Secrets**, cấu hình domain/subdomain và các thiết lập deploy cần dùng lại.
3. Trong Streamlit Community Cloud, chọn app `musictopdf` → **Settings / Manage app** → **Delete app**.
4. Tạo app mới từ repository `AS-Tool-2275/MusictoPDF`, branch `main`, entrypoint `app.py`.
5. Mở **Advanced settings**, chọn **Python 3.11**, rồi Deploy. Khôi phục Secrets và cấu hình domain nếu cần. Có thể dùng lại subdomain `musictopdf` nếu Streamlit còn cho phép cấp lại tên đó; đừng giả định tên sẽ tự được giữ sau khi xóa.

Tài liệu chính thức: https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app/upgrade-python — Streamlit yêu cầu delete và redeploy để thay phiên bản Python của app đã deploy.

## C. Dependencies được cài tự động

- `requirements.txt`: Streamlit, Score Reader, Verovio, CairoSVG, pypdf, PyMuPDF, lxml, Partitura và music21.
- `packages.txt`: ngoài OpenJDK/OpenCV/Cairo còn có Tesseract language data vie và eng.
- `packages.txt`: OpenJDK 21 (đáp ứng yêu cầu Java 17+ của Score Reader), fontconfig, fonts Noto/Liberation, libcairo2 và `libgl1` (thư viện `libGL.so.1` cho OpenCV).
- `.streamlit/config.toml`: giao diện, headless mode và giới hạn upload 50 MB.

Community Cloud đọc `requirements.txt` và `packages.txt` ở root repository. `app.py` cũng nằm ở root để thuận tiện chọn entrypoint.

## D. Kiểm tra sau deploy

Mở app và kiểm tra sidebar:

- `Score Reader 0.2.5 · Java 17+` hiển thị trạng thái sẵn sàng.
- `Verovio 6.5.0` hiển thị trạng thái sẵn sàng.

Sau đó chạy thử theo thứ tự:

1. Một ảnh hoặc PDF một trang có bản nhạc in rõ.
2. Một file MusicXML để kiểm tra luồng bỏ qua OMR.
3. PDF 2–4 trang để kiểm tra OMR nhiều trang.
4. Với bài Hồng Ân Chúa – Fa lê, chọn nhịp nguồn 2-4 và hóa biểu 1 flat; kiểm tra Source Analyzer báo 8 systems.
5. Kiểm tra Lyrics OCR/Alignment, marker ĐK, lyric extender và file lyrics_ocr.json.
6. Kiểm tra PDF Visual QA đối chiếu 8 source systems với số systems trên PDF thật.

Sau mỗi lượt, kiểm tra source-preprocess report, OMR JSON, Lyrics OCR report, MusicXML QA JSON, PDF Visual QA JSON, PDF và render report. MusicXML QA không thay thế việc soát từng nốt với bản gốc. Không tự động chấp nhận score OMR nếu có timing review, clef inference, duration fallback hoặc lyric warning.

## E. Giới hạn của Community Cloud

Community Cloud dùng tài nguyên chia sẻ; CPU/RAM bị giới hạn và có thể bị throttling. OMR là tác vụ nặng hơn việc render MusicXML. Vì vậy bản Cloud giới hạn mặc định:

- 50 MB tổng dung lượng upload mỗi lượt.
- 12 trang/ảnh OMR mỗi lượt.

Nếu PDF dài, chia thành các lượt trang `1-6`, `7-12`... Nếu ứng dụng vượt RAM hoặc chạy quá lâu, giảm số trang mỗi lượt hoặc chuyển sang server riêng/Docker có nhiều RAM hơn.

## F. Troubleshooting

| Hiện tượng | Cách xử lý |
|---|---|
| Log ghi `Using Python 3.14.x` hoặc Score Reader báo Python unsupported | Xóa app hiện tại và tạo lại; chọn Python 3.11 trong Advanced settings trước khi Deploy. Chỉ push code/Reboot không đổi Python runtime đã khóa. |
| `libGL.so.1` không tìm thấy khi chạy OMR | Kiểm tra `packages.txt` có dòng `libgl1`; push commit rồi chờ Streamlit cài lại apt packages/redeploy. |
| `java` không tìm thấy | Kiểm tra `packages.txt` ở root và có dòng `openjdk-21-jre-headless`; xem Cloud logs rồi Reboot app. |
| Verovio không sẵn sàng | Kiểm tra `verovio==6.5.0` trong `requirements.txt`; xem Cloud logs để tìm lỗi wheel/native dependency. |
| CairoSVG lỗi thư viện native | Kiểm tra `libcairo2` có trong `packages.txt`, sau đó Reboot/redeploy. |
| OMR hết RAM/time limit | Chọn ít trang hơn, ảnh nguồn rõ và độ phân giải hợp lý; tránh xử lý cả tập PDF dài cùng lúc. |
| Lyrics OCR không căn được lời | Kiểm tra source page mapping, words_unaligned, confidence và note alignment issues; không tự điền lời. Có thể dùng PDF preview nhưng chưa release-ready. |
| Nhịp nguồn khác 4/4 | Chọn time signature in trên source ở sidebar; với Hồng Ân Chúa chọn 2/4. Override không thay đổi duration nốt. |
| PDF Visual QA báo thiếu system/orphan last system | So sánh Source Analyzer report với pdf_visual_qa.json; chỉnh layout/page break trước khi phát hành. |

## G. Cập nhật app

Mỗi lần sửa code, commit/push thay đổi lên GitHub repository. Community Cloud sẽ tự cập nhật app; thay đổi requirements/packages sẽ kích hoạt cài dependencies/redeploy.
