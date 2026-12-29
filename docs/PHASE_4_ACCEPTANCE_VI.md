# Nghiệm thu Giai đoạn 4 — Music Recognition Agent

**Branch:** `feature/music-recognition-agent-v1`  
**Phạm vi:** Python Music Recognition Agent, OMR engine contract/JSON bridge, source evidence, human review/correction, evaluation harness và Streamlit integration.

## 1. Kiến trúc

```text
SourceAnalysis (immutable page rasters + hashes)
          |
External OMR engine
          |  ScoreFlow Music OMR JSON v1
          v
JSONMusicRecognitionEngine (strict input validation)
          |
MusicRecognitionAgent (Python)
          |  NoteCandidate + MusicMeasureCandidate
          |  pitch/duration/onset as exact rational values
          |  page/staff/voice/source order + bbox/polygon
          v
MusicRecognitionArtifact (all model hypotheses = REVIEW)
          |
Streamlit human review/correction
          |  CONFIRMED / REJECTED / REVIEW
          |  reviewer ID + note + raw engine hypothesis retained
          v
Reviewed MusicRecognitionArtifact
          |
Human-reference evaluation
```

Music Recognition Agent là Python. OMR engine được tách sau protocol để không khóa ScoreFlow vào một vendor/model hoặc license cụ thể. JSON bridge là adapter vận chuyển có kiểm tra; nó không tự nhận dạng hình ảnh và không giả vờ là model OMR.

## 2. Contract và source provenance

### MusicSymbolObservation
- page index và page raster SHA-256 phải khớp chính xác với `SourceAnalysis`.
- normalized bbox và polygon (nếu engine cung cấp).
- staff index, voice, source order, measure number.
- pitch step/octave/alteration; duration và onset dạng rational numerator/denominator.
- rest, accidental, note type, dots, tie start/stop, beam group.
- confidence trong [0,1].

### MusicMeasureObservation
- measure number, staff, source order và geometry.
- time signature, key signature, clef nếu engine có nhận dạng.
- measure candidate cũng ở REVIEW.

### Invariants
- Agent không sửa source bytes/raster, TextRecognitionArtifact hoặc canonical Score.
- Tất cả kết quả do model tạo ra bắt đầu ở REVIEW, không phụ thuộc confidence.
- Hash trang sai, page index sai, duplicate source order hoặc schema sai → reject toàn bộ trang/payload liên quan, không ghép nhầm.
- Pitch, duration và onset giữ Fraction; không làm tròn.
- Không tự điền pitch/duration còn thiếu; candidate thiếu thông tin vẫn REVIEW.
- Không tự hoàn tất measure, thêm/xóa nốt/rest, hoặc suy luận tie/slur/beam khi engine không cung cấp.

## 3. Human review

Streamlit cho phép:
- nạp OMR JSON đã gắn với đúng source SHA-256;
- xem pitch, duration, rest, confidence, staff, measure và bbox;
- sửa pitch (ví dụ C4, F#4, Bb3), duration (quarter-note units dạng phân số), rest flag;
- CONFIRMED / REJECTED / REVIEW;
- ghi reviewer ID và note;
- xuất artifact JSON.

CONFIRMED bắt buộc duration chính xác; pitched event cần pitch; rest không được mang pitch. Artifact gốc trước review không bị mutate. Sau hiệu chỉnh, `engine_pitch` và `engine_duration` vẫn giữ giả thuyết gốc để đối chiếu.

## 4. Evaluation harness

`evaluate_music_recognition(reference, predicted)`:
- reference bắt buộc là candidate đã human-confirmed;
- cùng source SHA-256;
- matching one-to-one theo page, staff và bbox IoU;
- đo event precision/recall/F1, pitch accuracy, duration accuracy và rest accuracy;
- báo event bị miss và prediction dư.

Đây là metric cấp symbol trên các candidate đã match. Muốn nghiệm thu toàn bản nhạc cần bổ sung corpus có nhãn chuẩn cho measure structure, voice, accidentals, ties, beams, tuplets, barlines, repeats và musical equivalence.

## 5. JSON bridge

Schema version 1 được mô tả tại `docs/MUSIC_RECOGNITION_JSON_V1_VI.md`. External OMR engine phải xuất page-relative bbox/polygon và exact source/page hashes. Bridge kiểm tra source hash ngay khi nạp, agent kiểm tra page raster hash khi chạy.

## 6. Điều kiện code acceptance

| Gate | Điều kiện |
|---|---|
| Python agent | Engine protocol, deterministic orchestration, source-bound artifacts |
| Musical data | Exact pitch alteration, duration/onset, rest, staff, voice and measure metadata |
| Provenance | Source/page SHA-256, normalized bbox/polygon |
| Safety | Model candidates remain REVIEW; no automatic repairs |
| Human review | Confirm/reject/reopen, corrections, reviewer provenance |
| Evaluation | Human-reference event detection and symbolic metrics |
| UI | JSON import, candidate review, correction and export |
| Regression | Compile + full repository tests green on final PR HEAD |

## 7. Giới hạn không được che giấu

- Repository hiện **chưa đóng gói hoặc chọn một OMR inference engine thực tế**. Giai đoạn này cung cấp Python Agent và strict bridge để nhận kết quả từ engine ngoài.
- CI dùng fake engine và fixture tổng hợp; không chứng minh khả năng đọc nốt từ PDF/ảnh thật.
- Chưa có human-labelled Vietnamese choir-score corpus để đo pitch/duration/measure accuracy.
- Chưa thể tuyên bố độ chính xác 98–100%, production OMR hoặc semantic equivalence.
- Audiveris là một lựa chọn backend khả thi cho printed common Western notation nhưng tài liệu upstream xác nhận engine không hoàn hảo, hỗ trợ ký hiệu phổ thông và yêu cầu người dùng kiểm tra/sửa kết quả. Không được coi output MusicXML của nó là ground truth.
- Strict MusicXML codec của ScoreFlow hiện giới hạn một part/profile; mọi feature ngoài profile phải tiếp tục fail-closed.

## 8. Release rule

Chỉ đánh dấu Phase 4 là code-complete khi CI xanh trên HEAD cuối PR. Chỉ đánh dấu accepted in main sau merge. Production acceptance cần chọn/đóng gói backend, đánh giá corpus thật và xác nhận thủ công các trường hợp mơ hồ.
