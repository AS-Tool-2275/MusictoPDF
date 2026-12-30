"""Source-aligned OCR preview overlays for manual review."""
from __future__ import annotations

from io import BytesIO

from PIL import Image, ImageDraw

from scoreflow.recognition.contracts import MusicRecognitionArtifact, RecognitionStatus, TextRecognitionArtifact, TextRole
from scoreflow.source.models import PageAnalysis


_ROLE_COLORS = {
    TextRole.TITLE: (32, 110, 190),
    TextRole.COMPOSER: (92, 92, 180),
    TextRole.LYRIC: (20, 135, 75),
    TextRole.VERSE_MARKER: (180, 110, 20),
    TextRole.CHORD: (160, 70, 170),
    TextRole.CREDIT: (90, 100, 110),
    TextRole.UNKNOWN: (210, 80, 60),
}


def render_text_overlay(page: PageAnalysis, artifact: TextRecognitionArtifact) -> bytes:
    """Render OCR rectangles without changing the source raster or coordinates."""
    if any(span.evidence.page_image_sha256 != page.image_sha256 for span in artifact.spans
           if span.evidence.page_index == page.page_index):
        raise ValueError("OCR evidence page hash does not match the preview raster")
    with Image.open(BytesIO(page.png_bytes)) as image:
        preview = image.convert("RGB")
    draw = ImageDraw.Draw(preview)
    for span in artifact.spans:
        if span.evidence.page_index != page.page_index:
            continue
        box = span.evidence.bbox
        left = int(round(box.x * page.pixel_width))
        top = int(round(box.y * page.pixel_height))
        right = int(round((box.x + box.width) * page.pixel_width))
        bottom = int(round((box.y + box.height) * page.pixel_height))
        color = _ROLE_COLORS[span.role]
        if span.evidence.polygon:
            polygon_points = [
                (int(round(x * page.pixel_width)), int(round(y * page.pixel_height)))
                for x, y in span.evidence.polygon
            ]
            draw.polygon(polygon_points, outline=color, width=2)
        else:
            draw.rectangle((left, top, right, bottom), outline=color, width=2)
        label = f"{span.role.value} / {span.status.value}"
        text_box = draw.textbbox((0, 0), label)
        label_width = text_box[2] - text_box[0]
        label_height = text_box[3] - text_box[1]
        label_top = max(0, top - label_height - 4)
        draw.rectangle((left, label_top, left + label_width + 6, label_top + label_height + 4), fill=color)
        draw.text((left + 3, label_top + 2), label, fill=(255, 255, 255))
    output = BytesIO()
    preview.save(output, format="PNG")
    return output.getvalue()



_MUSIC_STATUS_COLORS = {
    RecognitionStatus.CONFIRMED: (20, 145, 80),
    RecognitionStatus.REVIEW: (220, 140, 20),
    RecognitionStatus.REJECTED: (120, 120, 120),
}


def render_music_overlay(page: PageAnalysis, artifact: MusicRecognitionArtifact) -> bytes:
    """Render source-linked OMR candidate boxes and event IDs for manual review."""
    page_candidates = [
        item for item in artifact.candidates
        if item.evidence.page_index == page.page_index
    ]
    if any(item.evidence.page_image_sha256 != page.image_sha256 for item in page_candidates):
        raise ValueError("OMR evidence page hash does not match the preview raster")
    with Image.open(BytesIO(page.png_bytes)) as image:
        preview = image.convert("RGB")
    draw = ImageDraw.Draw(preview)
    for candidate in page_candidates:
        box = candidate.evidence.bbox
        left = int(round(box.x * page.pixel_width))
        top = int(round(box.y * page.pixel_height))
        right = int(round((box.x + box.width) * page.pixel_width))
        bottom = int(round((box.y + box.height) * page.pixel_height))
        color = _MUSIC_STATUS_COLORS[candidate.status]
        draw.rectangle((left, top, right, bottom), outline=color, width=3)
        label = f"{candidate.event_id} · {candidate.status.value}"
        text_box = draw.textbbox((0, 0), label)
        label_width = text_box[2] - text_box[0]
        label_height = text_box[3] - text_box[1]
        label_top = max(0, top - label_height - 5)
        draw.rectangle(
            (left, label_top, left + label_width + 8, label_top + label_height + 5),
            fill=color,
        )
        draw.text((left + 4, label_top + 2), label, fill=(255, 255, 255))
    output = BytesIO()
    preview.save(output, format="PNG")
    return output.getvalue()
