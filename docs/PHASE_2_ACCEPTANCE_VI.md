# Nghiệm thu Giai đoạn 2 — Canonical Music Domain Model

**Branch:** `feature/canonical-music-domain-v2`  
**PR:** [#35 — Build canonical music domain model v2](https://github.com/AS-Tool-2275/MusictoPDF/pull/35)  
**Mục tiêu:** chốt một mô hình dữ liệu âm nhạc chuẩn duy nhất cho Text Recognition, Music Recognition, Semantic Reconciliation, Engraving và Renderer.

## 1. Phạm vi được nghiệm thu

Giai đoạn 2 hoàn thành khi dữ liệu âm nhạc đã nhận diện có thể được biểu diễn, kiểm tra, tuần tự hóa và trao đổi theo một contract thống nhất mà không làm tròn hoặc tự sửa nội dung.

### 1.1 Canonical domain model

- Score: title, composer, part, provenance, metadata.
- Part structure: staff, voice, measure, source order và system/page grouping.
- Pitch: step, octave, alteration dưới dạng `Fraction`.
- Duration và onset: `Fraction` chính xác; không chuyển sang float để tính nhạc.
- Note/rest: loại sự kiện, accidental, note type, dots, chord tone và full-measure rest.
- Meter và tonality: time signature, key signature, clef.
- Notation relations: tie, slur, beam/hook, tuplet, barline, repeat và ending.
- Lyrics: syllable, verse, syllabic, extender và `LyricSpan` gắn một âm tiết với một hoặc nhiều event ID.
- Harmony: chord symbol và anchor event.

### 1.2 Tính toàn vẹn dữ liệu

Mô hình bất biến sau khi khởi tạo. Constructor kiểm tra:
- ID duy nhất ở phạm vi Score, Measure và từng quan hệ.
- Tham chiếu giữa Score, System, Measure, Event, lyric span và slur phải tồn tại.
- Measure không thể thuộc đồng thời nhiều StaffSystem.
- Beam/Tuplet chỉ chứa event cùng voice/staff, đúng thứ tự nguồn và không chứa rest.
- LyricSpan không được tham chiếu event không tồn tại.
- Pitch, duration, onset và time signature được giữ dưới dạng rational number.
- Metadata và clef mappings không thể bị sửa thông qua ScoreDocument sau khi tạo.

Các quy tắc không đủ bằng chứng không được chuyển thành giá trị suy đoán; chúng phải được giữ ở artifact REVIEW của các Agent nhận diện.

### 1.3 Semantic Validator

`validate_score(score)` là validator chỉ đọc, không sửa Score.

| Status | Ý nghĩa |
|---|---|
| PASS | Không phát hiện vi phạm trong các quy tắc đã mã hóa |
| REVIEW | Quan hệ không đầy đủ hoặc chưa thể xác nhận an toàn |
| FAIL | Có vi phạm ngữ nghĩa rõ ràng |

Các kiểm tra chính gồm:
- Tie start/stop xuyên ranh giới measure, theo voice/staff và pitch.
- Tie không có đầu hoặc cuối: REVIEW.
- Tie ghép sai pitch: FAIL.
- Lyric span sai thứ tự hoặc gắn vào rest: REVIEW.
- Slur kết thúc trước hoặc tại điểm bắt đầu: REVIEW.

PASS chỉ có nghĩa là đạt những quy tắc được triển khai trong validator; không phải chứng nhận mọi quy tắc lý thuyết âm nhạc.

### 1.4 Serialization

- `ScoreDocument.to_dict()` xuất cấu trúc JSON-compatible xác định.
- Rational number được lưu bằng numerator/denominator, không làm tròn.
- `score_from_dict()` khôi phục lại domain object.
- Test round-trip so sánh toàn bộ `to_dict()` trước và sau.

## 2. MusicXML interchange profile

Module `scoreflow.domain.musicxml` có hai API:
- `import_musicxml(xml_data)`
- `export_musicxml(score)`

Codec chỉ nhận MusicXML 4.0 `score-partwise`, yêu cầu đúng một `score-part` và một `part` có ID khớp, và hiện hỗ trợ **strict one-part profile**. Đây là phạm vi interchange được xác định cho Giai đoạn 2, không phải cam kết hỗ trợ toàn bộ MusicXML.

### 2.1 Semantics đã có test

- Một part, part name/id, title, composer và provenance fields.
- Divisions, note duration, onset; voice/staff; backup/forward; chord tones.
- Pitch alterations biểu diễn được chính xác bằng decimal MusicXML.
- Notes, rests, full-measure rests, note type, dots, accidental.
- Time/key signatures, clefs.
- Ties và slurs; beam groups/hooks; tuplet ratio và boundaries.
- Lyrics, syllabic markers và lyric extenders thành LyricSpan.
- Chord symbols, barlines, repeat direction/times, endings, pickup/implicit measures.
- Round-trip MusicXML → ScoreDocument → MusicXML → ScoreDocument.
- JSON round-trip sau khi import MusicXML.

### 2.2 Fail-closed: không âm thầm bỏ dữ liệu

Codec báo `UnsupportedMusicXMLFeature` thay vì tạo kết quả có vẻ hợp lệ nhưng mất semantics khi gặp ngoài profile, gồm:
- score-timewise, phiên bản khác 4.0 hoặc nhiều part/part-list không khớp;
- grace/cue notes, unpitched percussion và transposition;
- additive/composite meter, nhiều key/time song song hoặc staff-specific key/time;
- mid-score clef change;
- nested tuplets và measure-style repeats/multiple rests;
- directions, dynamics, tempo, figured bass, playback/per-note instrument data, credit/defaults, composer/identification metadata ngoài profile;
- harmony offset hoặc harmony payload chưa mô hình hóa;
- note notations/note elements chưa được domain model biểu diễn, gồm accidental/editorial display options, stem/notehead overrides, beam fan và vị trí đồ họa của slur/tuplet/articulation;
- pitch alter không thể biểu diễn chính xác bằng decimal MusicXML;
- lyrics dạng layout-only chưa được anchor vào notes.

MusicXML hiện chưa được kiểm tra bằng XSD chính thức trong CI. Codec kiểm tra các cấu trúc và semantics nằm trong profile trên. Multi-part, grace notes, additive meter, transposition, directions/tempo/dynamics, figured bass, nested tuplets, mid-score clef changes và đầy đủ visual engraving metadata là phạm vi mở rộng sau này; không được xem là tính năng đã hỗ trợ.

## 3. Điều kiện nghiệm thu kỹ thuật

| Gate | Điều kiện |
|---|---|
| Domain model | Exact rational values, immutable model, relation checks |
| Semantic validation | PASS / REVIEW / FAIL, validator không mutate |
| JSON interchange | Deterministic serialization và round-trip |
| MusicXML interchange | Import/export đúng strict profile, fail closed ngoài profile |
| Regression | Full repository tests và Python compile xanh trên commit mới nhất |
| Traceability | PR, commit, CI run và tài liệu phạm vi có thể truy vết |

## 4. Những gì Giai đoạn 2 không tuyên bố

Giai đoạn 2 không phải là:
- OCR lời ca hoặc OMR nhận diện nốt đã hoàn thành;
- chứng minh độ chính xác nhận diện 98–100%;
- hỗ trợ trọn vẹn mọi profile/feature của MusicXML;
- xác nhận bản nhạc thực tế đã đạt semantic equivalence;
- hoàn thiện layout, engraving hoặc vector PDF.

Các nội dung đó thuộc Giai đoạn 3 trở đi và cần corpus có nhãn chuẩn cũng như kiểm thử end-to-end.

## 5. Release rule

Chỉ đánh dấu Giai đoạn 2 là **code-complete** khi CI xanh trên HEAD cuối cùng của PR #35. Chỉ đánh dấu là **accepted in main** sau khi PR được merge. Không thay đổi trực tiếp `main` trong quá trình nghiệm thu.
