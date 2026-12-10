"""Page-level PDF inspection to route pages to Fast Path or High-Assurance Path."""

from dataclasses import dataclass
import pymupdf


@dataclass(frozen=True)
class PageInspection:
    page_number: int
    char_count: int
    image_count: int
    drawing_count: int
    recommended_path: str  # "fast" | "high_assurance"
    reason: str


def inspect_page(page: pymupdf.Page, page_number: int) -> PageInspection:
    text = page.get_text("text") or ""
    char_count = len(text.strip())
    image_count = len(page.get_images(full=False))
    drawing_count = len(page.get_drawings())

    if char_count < 40 and (image_count > 0 or drawing_count > 15):
        return PageInspection(
            page_number=page_number,
            char_count=char_count,
            image_count=image_count,
            drawing_count=drawing_count,
            recommended_path="high_assurance",
            reason="low_text_scanned_or_visual",
        )

    if image_count >= 5 or drawing_count >= 100:
        return PageInspection(
            page_number=page_number,
            char_count=char_count,
            image_count=image_count,
            drawing_count=drawing_count,
            recommended_path="high_assurance",
            reason="dense_diagrams_or_vectors",
        )

    return PageInspection(
        page_number=page_number,
        char_count=char_count,
        image_count=image_count,
        drawing_count=drawing_count,
        recommended_path="fast",
        reason="clean_digital_text",
    )
