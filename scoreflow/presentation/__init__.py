"""Presentation export capabilities for ScoreFlow."""

from .pdf_export import (
    DEFAULT_MARGIN_PX,
    DEFAULT_DPI,
    SLIDE_HEIGHT_PX,
    SLIDE_RATIO,
    SLIDE_WIDTH_PX,
    PresentationExportError,
    export_source_preserving_pdf,
    render_pdf_preview,
    render_image_preview_html,
    export_staff_systems_presentation_pdf,
    count_pdf_pages,
)
from .vector_preservation import (
    VectorPreservationError,
    VectorPreservationReport,
    VectorPageAudit,
    audit_vector_preservation,
    export_vector_preserving_pdf,
    inspect_vector_music_content,
)

__all__ = [
    "DEFAULT_DPI",
    "DEFAULT_MARGIN_PX",
    "PresentationExportError",
    "SLIDE_HEIGHT_PX",
    "SLIDE_RATIO",
    "SLIDE_WIDTH_PX",
    "export_source_preserving_pdf",
    "render_pdf_preview",
    "render_image_preview_html",
    "export_staff_systems_presentation_pdf",
    "count_pdf_pages",
    "VectorPreservationError",
    "VectorPreservationReport",
    "VectorPageAudit",
    "audit_vector_preservation",
    "export_vector_preserving_pdf",
    "inspect_vector_music_content",
]
