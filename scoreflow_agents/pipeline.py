"""Declared ScoreFlow task graph with explicit independent and relay stages."""
from __future__ import annotations

from typing import Any, Callable, Mapping

from .contracts import AgentContext, TaskSpec
from .orchestrator import AgentOrchestrator

TASK_DEPENDENCIES = (
    # Independent source readers: same input, separate output artifacts.
    ("source_metadata", ()),
    ("source_preprocess", ()),
    ("knowledge_research", ()),
    # Relay: OMR needs preprocessed pages; lyric OCR needs both OMR and source crops.
    ("omr", ("source_preprocess",)),
    ("lyrics_ocr", ("omr", "source_preprocess")),
    ("omr_rest_reconciliation", ("lyrics_ocr", "omr")),
    ("section_lyric_normalization", ("omr_rest_reconciliation", "lyrics_ocr")),
    ("source_metadata_apply", ("section_lyric_normalization", "source_metadata")),
    ("chord_ocr", ("source_metadata_apply", "omr", "source_preprocess")),
    ("typography_resolution", ("chord_ocr",)),
    ("layout", ("typography_resolution", "omr")),
    # QA writer first. All following QA readers inspect this exact immutable output.
    ("musicxml_qa", ("layout", "omr")),
    ("musicxml_theory_qa", ("musicxml_qa",)),
    ("musicxml_integrity_qa", ("layout", "musicxml_qa")),
    # Renderer waits for both independent QA agents.
    ("render_pdf", ("musicxml_qa", "musicxml_theory_qa", "musicxml_integrity_qa")),
    ("pdf_visual_qa", ("render_pdf", "musicxml_qa", "layout", "source_preprocess")),
    ("independent_validator", (
        "omr", "omr_rest_reconciliation", "typography_resolution",
        "musicxml_qa", "musicxml_theory_qa", "musicxml_integrity_qa",
        "render_pdf", "pdf_visual_qa"
    )),
    ("knowledge_curator", ("knowledge_research", "independent_validator", "musicxml_integrity_qa")),
)
SCORE_FLOW_TASKS = tuple(name for name, _ in TASK_DEPENDENCIES)
FINAL_TASK = "knowledge_curator"

TASK_DESCRIPTIONS = {
    "source_metadata": "Độc lập · đọc tiêu đề/tác giả/thông tin nguồn; không sửa nội dung khuông nhạc.",
    "knowledge_research": "Độc lập · nghiên cứu nguồn chuẩn, ghi nhận bằng chứng; không sửa bản nhạc.",
    "source_preprocess": "Độc lập · phân trang, xoay/cắt và tạo ảnh đầu vào; ghi artifact riêng.",
    "omr": "Tiếp sức sau Preprocess · nhận diện khuông, nốt, dấu lặng và cấu trúc nguồn.",
    "lyrics_ocr": "Tiếp sức sau OMR + Preprocess · nhận diện lời và ánh xạ âm tiết lên nốt.",
    "omr_rest_reconciliation": "Tiếp sức sau OMR + Lyrics · chỉ đối chiếu dấu lặng biên bằng chứng nguồn; không tự thêm.",
    "section_lyric_normalization": "Tiếp sức · chuẩn hóa số khổ/phiên khúc, không đổi lời hoặc nốt.",
    "source_metadata_apply": "Tiếp sức sau Metadata + Lyric · áp dụng metadata đã đọc lên MusicXML.",
    "chord_ocr": "Tiếp sức sau Metadata + OMR · nhận diện hợp âm và ghi vào artifact mới.",
    "typography_resolution": "Tiếp sức · chuẩn hóa cách hiển thị hợp âm, giữ nguyên định danh hợp âm.",
    "layout": "Tiếp sức · một layout authority; chỉ đổi hình học, không đổi nội dung âm nhạc.",
    "musicxml_qa": "Tiếp sức · kiểm tra MusicXML và chỉ sửa metadata hiển thị suy ra chính xác.",
    "musicxml_theory_qa": "Độc lập sau MusicXML QA · đọc-only, kiểm tra lý thuyết/ký hiệu trên đúng file QA.",
    "musicxml_integrity_qa": "Độc lập sau MusicXML QA · so sánh cấu trúc âm nhạc trước/sau QA.",
    "render_pdf": "Tiếp sức sau cả hai QA · render đúng MusicXML đã được kiểm tra; không tự dàn trang lại.",
    "pdf_visual_qa": "Tiếp sức sau Render · kiểm tra PDF thực tế, khoảng cách chữ/nốt và phân bổ trang.",
    "independent_validator": "Tiếp sức · so sánh nội dung âm nhạc đã được đối chiếu sau rest reconciliation với MusicXML cuối, kiểm tra QA và PDF để quyết định PASS/REVIEW/FAIL.",
    "knowledge_curator": "Tiếp sức cuối · chờ kiểm định, loại trùng/mâu thuẫn và lưu tri thức/kinh nghiệm đã kiểm chứng.",
}


def _validate_terminal_connectivity(
    dependencies: tuple[tuple[str, tuple[str, ...]], ...],
    terminal: str,
) -> None:
    """Reject declared tasks that cannot influence the final release decision."""
    names = {name for name, _ in dependencies}
    if terminal not in names:
        raise ValueError(f"Final task {terminal!r} is not declared.")
    parents: dict[str, set[str]] = {name: set() for name in names}
    for name, deps in dependencies:
        for dependency in deps:
            if dependency not in names:
                raise ValueError(f"Task {name!r} depends on unknown task {dependency!r}.")
            parents[name].add(dependency)
    required = {terminal}
    frontier = [terminal]
    while frontier:
        current = frontier.pop()
        for dependency in parents[current]:
            if dependency not in required:
                required.add(dependency)
                frontier.append(dependency)
    orphaned = names - required
    if orphaned:
        raise ValueError(
            f"Tasks do not contribute to final task {terminal!r}: {sorted(orphaned)}"
        )


def build_scoreflow_orchestrator(
    handlers: Mapping[str, Callable[[AgentContext], Any]], *, max_workers: int = 4,
    repair_handlers: Mapping[str, Callable[[AgentContext, Any], Any]] | None = None,
    max_repair_attempts: int = 1,
) -> AgentOrchestrator:
    """Build the 18-stage DAG and optional bounded, task-specific repair hooks."""
    _validate_terminal_connectivity(TASK_DEPENDENCIES, FINAL_TASK)
    missing = set(SCORE_FLOW_TASKS) - set(handlers)
    extra = set(handlers) - set(SCORE_FLOW_TASKS)
    if missing or extra:
        raise ValueError(
            f"Handler mismatch; missing={sorted(missing)}, extra={sorted(extra)}"
        )
    repairs = dict(repair_handlers or {})
    unknown_repairs = set(repairs) - set(SCORE_FLOW_TASKS)
    if unknown_repairs:
        raise ValueError(f"Repair handlers target unknown stages: {sorted(unknown_repairs)}")
    if repairs and not 1 <= max_repair_attempts <= 3:
        raise ValueError("max_repair_attempts must be between 1 and 3 when repair handlers are supplied.")
    tasks = [
        TaskSpec(
            name=name, handler=handlers[name], depends_on=dependencies,
            description=TASK_DESCRIPTIONS[name],
            repair_handler=repairs.get(name),
            max_repair_attempts=max_repair_attempts if name in repairs else 0,
        )
        for name, dependencies in TASK_DEPENDENCIES
    ]
    return AgentOrchestrator(tasks, max_workers=max_workers)
