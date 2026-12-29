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

- Repository hiện có adapter `HomrMusicRecognitionEngine` để gọi HOMR CLI được cài độc lập và chuyển một subset MusicXML note/rest vào Python Agent. HOMR và model weights **không được đóng gói/cài sẵn**, chưa được chọn làm production backend; adapter chỉ dùng `imgpos` ước lượng, không tạo measure geometry và không ánh xạ đầy đủ mọi semantics. Giai đoạn này cũng giữ strict JSON bridge cho các backend khác.
- CI dùng fake engine và fixture MusicXML tổng hợp; không chạy model HOMR và không chứng minh khả năng đọc nốt từ PDF/ảnh thật. HOMR adapter tests chỉ xác nhận subprocess boundary/parser/provenance trên fixture.
- Chưa có human-labelled Vietnamese choir-score corpus để đo pitch/duration/measure accuracy. PDF “Lúa và cỏ lùng” có trong thư viện, nhưng chưa có MusicXML ground truth được con người xác nhận cho đúng bản đó.
- Chưa thể tuyên bố độ chính xác 98–100%, production OMR hoặc semantic equivalence.
- Audiveris là một lựa chọn backend khả thi cho printed common Western notation nhưng tài liệu upstream xác nhận engine không hoàn hảo, hỗ trợ ký hiệu phổ thông và yêu cầu người dùng kiểm tra/sửa kết quả. Không được coi output MusicXML của nó là ground truth.
- Strict MusicXML codec của ScoreFlow hiện giới hạn một part/profile; mọi feature ngoài profile phải tiếp tục fail-closed.

## 8. Release rule

Chỉ đánh dấu Phase 4 là code-complete khi CI xanh trên HEAD cuối PR. Chỉ đánh dấu accepted in main sau merge. Production acceptance cần chọn/đóng gói backend, đánh giá corpus thật và xác nhận thủ công các trường hợp mơ hồ.


## 9. Cập nhật tích hợp HOMR

PR #38 bổ sung adapter gọi HOMR CLI trong môi trường độc lập (`docs/HOMR_ISOLATED_BACKEND_VI.md`). Adapter:
- không cài HOMR vào core runtime;
- parse subset MusicXML score-partwise gồm pitched notes/rests, pitch alteration, duration, onset, staff/voice, accidental, dots và tie flags;
- dùng `imgpos` làm attention point ước lượng; event thiếu vị trí bị bỏ qua kèm warning;
- đánh dấu confidence 0.0 là sentinel “không có confidence”, không diễn giải thành xác suất;
- không suy ra beam grouping, measure bounding boxes, lyrics/chords, tuplets hoặc repeat semantics;
- giữ toàn bộ output ở REVIEW.

Đây là bước hoàn thiện đường tích hợp backend, không phải production acceptance. Cần cài/chạy HOMR thực tế trong môi trường được phê duyệt, rà soát license, và đánh giá trên corpus có ground truth trước khi đóng Giai đoạn 4.


## 10. Hardening adapter và benchmark runner

PR #38 được bổ sung các kiểm tra fail-closed cho adapter HOMR:

- MusicXML \`backup\`/\`forward\` dùng một musical cursor chung trong từng measure; cursor được giữ dưới dạng \`Fraction\` theo quarter-note units.
- \`divisions\` được kế thừa qua các measure trong cùng part và được cập nhật tại đúng vị trí khi MusicXML thay đổi giá trị.
- File có nhiều part bị từ chối vì contract \`MusicSymbolObservation\` hiện tại chưa giữ part identity; không gộp các part có cùng staff/voice number.
- Backup vượt qua đầu measure, duration/divisions không hợp lệ, staff không hợp lệ và orphan chord note đều không được âm thầm chuẩn hóa.
- Bổ sung test cho shared cursor, voice thứ hai, divisions inheritance/change, multi-part rejection, backup underflow, subprocess success/missing executable/timeout/non-zero exit.
- Thêm \`scripts/benchmark_homr_pdf.py\` để chạy trực tiếp từ PDF/ảnh cục bộ, xuất artifact JSON và ghi rõ accuracy chưa đo nếu thiếu human ground truth. Runner không upload hoặc sửa source.

Những kiểm thử này tăng độ tin cậy của adapter và đường benchmark; chúng vẫn không thay thế inference HOMR thực tế trên score corpus. Không đưa ra production accuracy claim từ deterministic fixtures.
