"""Safe page rasterization for PDF and common scanned score images."""
from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO

import pymupdf
from PIL import Image, ImageOps

from .models import SourceFormat


@dataclass(frozen=True, slots=True)
class RasterizedPage:
    source_page_number: int
    image: Image.Image
    page_width_points: float | None = None
    page_height_points: float | None = None
    rotation_degrees: int = 0


_IMAGE_FORMATS = {
    "PNG": SourceFormat.PNG,
    "JPEG": SourceFormat.JPEG,
    "TIFF": SourceFormat.TIFF,
}


def identify_source_format(payload: bytes) -> SourceFormat:
    if payload.startswith(b"%PDF-"):
        return SourceFormat.PDF
    try:
        with Image.open(BytesIO(payload)) as image:
            detected = (image.format or "").upper()
    except Exception as exc:
        raise ValueError("Tệp không phải PDF/PNG/JPEG/TIFF hợp lệ hoặc dữ liệu ảnh bị lỗi.") from exc
    if detected not in _IMAGE_FORMATS:
        raise ValueError(f"Định dạng ảnh chưa được hỗ trợ: {detected or 'unknown'}.")
    return _IMAGE_FORMATS[detected]


def rasterize_pdf(
    payload: bytes,
    *,
    dpi: int,
    max_pages: int,
    max_pixels_per_page: int,
) -> list[RasterizedPage]:
    pages: list[RasterizedPage] = []
    try:
        document = pymupdf.open(stream=payload, filetype="pdf")
    except Exception as exc:
        raise ValueError("Không thể mở PDF. Tệp có thể bị hỏng hoặc không đúng định dạng.") from exc

    with document:
        if document.needs_pass:
            raise ValueError("PDF được bảo vệ bằng mật khẩu; chưa thể phân tích nguồn.")
        if document.page_count < 1:
            raise ValueError("PDF không có trang.")
        if document.page_count > max_pages:
            raise ValueError(
                f"PDF có {document.page_count} trang, vượt giới hạn {max_pages} trang mỗi lượt."
            )
        scale = dpi / 72.0
        for page_number, page in enumerate(document, start=1):
            rect = page.rect
            if rect.is_empty or rect.width <= 0 or rect.height <= 0:
                raise ValueError(f"Trang PDF {page_number} có kích thước không hợp lệ.")
            estimated_width = max(1, int(round(float(rect.width) * scale)))
            estimated_height = max(1, int(round(float(rect.height) * scale)))
            if estimated_width * estimated_height > max_pixels_per_page:
                raise ValueError(
                    f"Trang PDF {page_number} sẽ vượt giới hạn số pixel an toàn "
                    f"({max_pixels_per_page:,} pixel) ở {dpi} DPI."
                )
            pixmap = page.get_pixmap(
                matrix=pymupdf.Matrix(scale, scale),
                colorspace=pymupdf.csRGB,
                alpha=False,
            )
            image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            pages.append(
                RasterizedPage(
                    source_page_number=page_number,
                    image=image,
                    page_width_points=round(float(rect.width), 3),
                    page_height_points=round(float(rect.height), 3),
                    rotation_degrees=int(page.rotation) % 360,
                )
            )
    return pages


def rasterize_image(
    payload: bytes,
    *,
    max_pages: int,
    max_pixels_per_page: int,
) -> list[RasterizedPage]:
    pages: list[RasterizedPage] = []
    try:
        source = Image.open(BytesIO(payload))
    except Exception as exc:
        raise ValueError("Không thể mở tệp ảnh nguồn.") from exc

    with source:
        frame_count = int(getattr(source, "n_frames", 1))
        if frame_count < 1:
            raise ValueError("Tệp ảnh không chứa khung hình/trang.")
        if frame_count > max_pages:
            raise ValueError(
                f"Tệp ảnh có {frame_count} trang/khung hình, vượt giới hạn {max_pages}."
            )
        for frame_index in range(frame_count):
            try:
                source.seek(frame_index)
                width, height = source.size
                if width * height > max_pixels_per_page:
                    raise ValueError(
                        f"Trang ảnh {frame_index + 1} vượt giới hạn số pixel an toàn "
                        f"({max_pixels_per_page:,} pixel)."
                    )
                image = ImageOps.exif_transpose(source.copy()).convert("RGB")
                image.load()
            except ValueError:
                raise
            except Exception as exc:
                raise ValueError(f"Không thể đọc trang ảnh số {frame_index + 1}.") from exc
            pages.append(
                RasterizedPage(
                    source_page_number=frame_index + 1,
                    image=image,
                )
            )
    return pages
