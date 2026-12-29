# ScoreFlow Music OMR JSON v1

JSON này là contract đầu vào cho `JSONMusicRecognitionEngine`. Nó là dữ liệu do một OMR backend bên ngoài tạo ra, không phải file MusicXML và không phải ground truth.

## Root

- `schema_version`: bắt buộc là integer `1`.
- `engine_id`: tên backend.
- `source_sha256`: SHA-256 của file PDF/ảnh gốc đã nạp vào ScoreFlow.
- `pages`: mỗi trang raster trong SourceAnalysis phải có đúng một entry.
- `page_index`: zero-based.
- `page_image_sha256`: SHA-256 raster PNG do Source Analyzer tạo ra. Bắt buộc khớp chính xác.
- `symbols`: các ứng viên note/rest.
- `measures`: các ứng viên measure và metadata khuông.
- `warnings`: cảnh báo backend.

## Symbol

```json
{
  "bbox": {"x": 0.2, "y": 0.3, "width": 0.04, "height": 0.05},
  "polygon": [[0.2, 0.3], [0.24, 0.3], [0.24, 0.35], [0.2, 0.35]],
  "confidence": 0.91,
  "staff_index": 1,
  "source_order": 0,
  "pitch": {
    "step": "C",
    "octave": 4,
    "alter": {"numerator": 0, "denominator": 1}
  },
  "duration": {"numerator": 1, "denominator": 2},
  "is_rest": false,
  "voice": "1",
  "onset": {"numerator": 0, "denominator": 1},
  "accidental": null,
  "notated_type": "eighth",
  "dots": 0,
  "tie_start": false,
  "tie_stop": false,
  "beam_group_id": "beam-1",
  "measure_number": "1"
}
```

- `bbox` dùng page-normalized coordinates [0,1].
- `polygon` là optional nhưng nếu có phải có ít nhất ba điểm và nằm trong bbox.
- `pitch` và `duration` có thể null cho candidate chưa đủ dữ liệu; không được tự suy đoán.
- `duration` và `onset` dùng quarter-note units dạng rational.
- Rest phải có duration; rest không mang pitch.
- `source_order` phải duy nhất trên từng trang.

## Measure

```json
{
  "measure_number": "1",
  "staff_index": 1,
  "source_order": 0,
  "bbox": {"x": 0.1, "y": 0.2, "width": 0.8, "height": 0.2},
  "confidence": 0.9,
  "time_signature": {"numerator": 3, "denominator": 4},
  "key_signature": {"fifths": 2, "mode": "major"},
  "clef": {"sign": "G", "line": 2, "octave_change": 0}
}
```

## Example envelope

```json
{
  "schema_version": 1,
  "engine_id": "your-omr-engine/version",
  "source_sha256": "<64 lowercase hex characters>",
  "pages": [
    {
      "page_index": 0,
      "page_image_sha256": "<64 lowercase hex characters>",
      "symbols": [],
      "measures": [],
      "warnings": []
    }
  ]
}
```

ScoreFlow rejects mismatched source hashes, duplicate pages, missing page output, invalid geometry, malformed rational values and invalid musical fields. All model-generated candidates are assigned REVIEW; backend confidence never auto-confirms a note.
