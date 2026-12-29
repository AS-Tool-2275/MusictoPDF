# Nghiệm thu Giai đoạn 5 — Text-first Layout và Python-native Vector Engraving

**Branch:** \`feature/phase5-native-engraving-streamlit-20261229\`  
**PR:** #39 — Phase 5: Python-native text-first engraving and Streamlit vector PDF  
**Phạm vi:** text-first lyric layout, event-anchor layout, 16:9 system/page planning, Python-native vector renderer và Streamlit workflow.

## 1. Pipeline người dùng

1. Nạp MusicXML 4.0 đã được kiểm duyệt.
2. Import vào canonical ScoreDocument theo strict one-part profile.
3. Chạy semantic validator.
4. Hoàn tất Text-First Layout cho toàn bộ system lines của từng verse.
5. Neo từng âm tiết vào event ID/note anchor có sẵn; không tự chuyển âm tiết sang event khác.
6. Kiểm tra font metrics, line fit, collision, page/system geometry.
7. Render PDF vector 16:9 bằng Python-native renderer.
8. Người dùng cung cấp reviewer ID và xác nhận đã đối chiếu MusicXML với source trước khi app đánh dấu output là release-ready.
9. Tải PDF và Engraving JSON report.

Luồng source PDF/ảnh → presentation PDF 16:9 vẫn là export ảnh nguồn riêng. Không gọi nó là score re-engraving. PDF/ảnh nguồn chỉ được tái khắc sau khi đã có MusicXML hợp lệ, được con người kiểm duyệt.

## 2. Text-First Layout

### 2.1 Typography và tokenization
- Cỡ lyric projection hiện tại khóa ở 31 px.
- Dùng đúng font file đã chọn và đọc font metrics bằng Pillow; lưu font name và SHA-256 trong layout report.
- Tiếng Việt được token hóa theo khoảng trắng; dấu câu giữ cùng syllable.
- Layout API nhận một verse/lane tại một thời điểm và mọi system line của verse đó.
- Notes phase không được mở cho verse trước khi tất cả system lines của verse đó đạt PASS.

### 2.2 Anchored lyric layout
- Mỗi syllable giữ verse, staff, system, event ID, source order, syllabic và extender.
- Tâm chữ đặt vào note anchor tương ứng.
- Không thay lyric text, không suy diễn âm tiết và không sửa note event.
- Không tự giảm font size, không tự wrap hoặc đẩy syllable sang nốt khác khi collision/overflow.
- Collision/overflow làm layout dừng với REVIEW/blocked error.
- Lyric span nhiều note phải giữ explicit event IDs. Span vượt system/page hiện cần được chia thành reviewed mapping trước khi render.

### 2.3 Khoảng cách phiên khúc
- Separator được đặt cách baseline cuối của verse đúng 20 px trong profile mặc định.
- Separator positions và gap được ghi trong layout plan/report.
- Mỗi verse là một lane riêng, không dùng lyric number để suy ra vị trí thiếu bằng phỏng đoán.

## 3. Canonical score layout

- Mặc định canvas 1920×1080 (16:9).
- Không thay đổi source measure order hoặc event identity.
- Event onset/duration và pitch vẫn dùng giá trị rational chính xác.
- Nếu có source system grouping đầy đủ, planner giữ mapping system đó; nếu không, planner dùng cấu hình số measure/system đã khai báo.
- Meter và key signature được kế thừa giữa các measure.
- Note anchor phụ thuộc clef đã khai báo; thiếu clef hoặc unsupported clef block layout.
- Khu vực clef/key/time signature được chừa trước note anchor của measure đầu system.
- Không thêm/xóa nốt/rest hoặc hoàn tất measure.
- Source system grouping không đầy đủ/không nhất quán bị từ chối, không tự ghép measure.

## 4. Python-native engraving

Renderer hiện dùng PyMuPDF drawing primitives và embedded Bravura SMuFL; không gọi Verovio, MuseScore, LilyPond hoặc Audiveris.

Các thành phần được render trong strict supported profile:
- staff lines và standard treble/bass/C clefs;
- noteheads, stems, flags đến 64th, ledger lines, dots và explicit accidental glyphs;
- rests trong supported note-value subset;
- beam groups/beam levels/hooks;
- tuplet brackets/ratio label;
- time/key signature, chord labels, barlines, repeats/endings;
- lyric text, lyric extenders, verse separator;
- ties/slurs cùng system hoặc routed qua system/page boundary.

### 4.1 Semantic safety
- Semantic hash của canonical ScoreDocument được tính trước và sau render; mismatch làm output bị từ chối.
- Pitch alteration không bị nhầm thành printed accidental. Chỉ accidental field tường minh mới sinh accidental glyph.
- Type/dots/duration/tuplet ratio phải khớp exact rational value; không làm tròn.
- Unsupported/microtonal accidental, note value, clef, flag hoặc notation ngoài profile bị từ chối.
- Semantic validator FAIL: không xuất PDF.
- Semantic validator REVIEW: chỉ xuất preview có watermark REVIEW.
- Semantic validator PASS: qua semantic code gate; app còn yêu cầu reviewer ID và explicit human review attestation trước khi ghi release-ready.
- PDF postflight kiểm tra page count, 16:9 ratio, PDF signature và preview raster. CI test xác nhận vector drawing và selectable text, không dùng ảnh trang source làm nền toàn trang.

## 5. Streamlit UI

\`app.py\` cung cấp section “Tái khắc bản nhạc — Python-native vector 16:9”:
- MusicXML upload (\`canonical_musicxml_upload\`);
- Import/strict validation;
- Summary measures/events/lyrics/title/composer/clefs;
- Semantic QA PASS/REVIEW/FAIL;
- Reviewer ID và human review attestation;
- Render 16:9 vector PDF;
- First-page preview;
- Download PDF và Engraving JSON report.

Người dùng không cần tự chuẩn bị PDF output. Tuy nhiên, luồng tái khắc trực tiếp hiện nhận MusicXML đã được xác nhận. OMR từ PDF phải có backend inference hoạt động và kết quả phải qua human review; không coi Source Analyzer là OMR.

## 6. CI và kiểm thử

Workflow \`ScoreFlow Python-native foundation\` chạy Python 3.11:
- \`python -m compileall -q app.py scoreflow\`;
- \`python -m unittest discover -s tests -p "test_*.py" -v\`.

Test mới:
- anchored lyric centre/overflow/mixed verse/staff/fixed-font;
- 16:9 score layout, event identity/order, meter/key inheritance, clef gate, unanchored lyric block;
- vector PDF: page count/ratio, vector drawings, selectable text, semantic hash, review watermark and fail-closed microtonal case;
- Streamlit AppTest: upload MusicXML → import → explicit reviewer attestation → render → assert PDF/16:9/release state.

## 7. Những gate chưa được CI chứng minh

Green GitHub Actions chứng minh compile và automated tests trên runner. Nó không chứng minh:
- live Streamlit Community Cloud deployment;
- trình duyệt iOS/desktop và thao tác tải file trên app production;
- CPU/memory/timeout limits với PDF/MusicXML dài trong môi trường Cloud;
- visual acceptance của một bản hợp xướng thực tế bởi người hiểu nhạc;
- OMR accuracy trên bản PDF nguồn hoặc độ tương đương âm nhạc.

Strict MusicXML interchange hiện vẫn là MusicXML 4.0 score-partwise one-part. Multi-part, unmodeled notation/metadata, unsupported cross-staff/polyphonic geometry, nested tuplets, microtonal accidentals và notation ngoài renderer profile bị chặn. Không được đánh dấu những trường hợp đó đã hỗ trợ.

## 8. Release decision

Phase 5 chỉ đạt **code acceptance** khi:
1. PR HEAD mới nhất có compile/test CI xanh.
2. Streamlit AppTest hoàn tất end-to-end MusicXML upload → render → PDF validation.
3. Strict profile và fail-closed rules được tài liệu hóa.
4. Không có event/semantic mutation trong render.

Chỉ đạt **production acceptance** sau staging Community Cloud/browser smoke test và human visual/music acceptance trên bản nhạc thật. Không coi CI PASS một mình là production deployment acceptance.
