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

**Quan trọng:** Streamlit Community Cloud mặc định chọn Python 3.12 tại thời điểm viết hướng dẫn. Score Reader 0.2.5 yêu cầu Python 3.10 hoặc 3.11, nên phải chọn Python 3.11 trong Advanced settings. Đổi Python version sau khi đã deploy không phải thao tác chỉnh requirements đơn giản; cần xóa và deploy lại app theo tài liệu Streamlit.

## C. Dependencies được cài tự động

- `requirements.txt`: Streamlit, Score Reader, Verovio, CairoSVG, pypdf và các thư viện Python.
- `packages.txt`: OpenJDK 21 (đáp ứng yêu cầu Java 17+ của Score Reader), fontconfig, fonts Noto/Liberation và libcairo2.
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

Sau mỗi lượt, kiểm tra OMR JSON, MusicXML, PDF và render report. Không tự động chấp nhận score OMR nếu có timing review, clef inference, duration fallback hoặc lyric warning.

## E. Giới hạn của Community Cloud

Community Cloud dùng tài nguyên chia sẻ; CPU/RAM bị giới hạn và có thể bị throttling. OMR là tác vụ nặng hơn việc render MusicXML. Vì vậy bản Cloud giới hạn mặc định:

- 50 MB tổng dung lượng upload mỗi lượt.
- 12 trang/ảnh OMR mỗi lượt.

Nếu PDF dài, chia thành các lượt trang `1-6`, `7-12`... Nếu ứng dụng vượt RAM hoặc chạy quá lâu, giảm số trang mỗi lượt hoặc chuyển sang server riêng/Docker có nhiều RAM hơn.

## F. Troubleshooting

| Hiện tượng | Cách xử lý |
|---|---|
| Score Reader báo Python unsupported | Xóa app và deploy lại; chọn Python 3.11 trong Advanced settings. |
| `java` không tìm thấy | Kiểm tra `packages.txt` ở root và có dòng `openjdk-21-jre-headless`; xem Cloud logs rồi Reboot app. |
| Verovio không sẵn sàng | Kiểm tra `verovio==6.5.0` trong `requirements.txt`; xem Cloud logs để tìm lỗi wheel/native dependency. |
| CairoSVG lỗi thư viện native | Kiểm tra `libcairo2` có trong `packages.txt`, sau đó Reboot/redeploy. |
| OMR hết RAM/time limit | Chọn ít trang hơn, ảnh nguồn rõ và độ phân giải hợp lý; tránh xử lý cả tập PDF dài cùng lúc. |
| Không thấy lời ca | Score Reader không bảo đảm OCR lyric. Bổ sung lời ca thủ công trong MusicXML rồi mới xuất PDF chính thức. |

## G. Cập nhật app

Mỗi lần sửa code, commit/push thay đổi lên GitHub repository. Community Cloud sẽ tự cập nhật app; thay đổi requirements/packages sẽ kích hoạt cài dependencies/redeploy.
