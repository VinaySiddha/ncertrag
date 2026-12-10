"""Phase 2 Hybrid Document Extractor & QA Scorer."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any

import pymupdf
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.core.storage import ObjectStorage
from ncert_platform.db.models import Chapter, Page, PageElement
from ncert_platform.ingestion.inspector import PageInspection, inspect_page
from ncert_platform.ingestion.specialists import run_high_assurance_specialists

ACTIVITY_RE = re.compile(r"^(activity|let us|try this|do you know|find out)\b", re.IGNORECASE)
EXERCISE_RE = re.compile(r"^(exercise|practice|questions|let us assess)\b", re.IGNORECASE)


@dataclass
class ExtractedElement:
    element_type: str  # heading | paragraph | diagram | activity | exercise | formula | table
    bbox: list[float]
    reading_order: int
    content_text: str | None = None
    latex: str | None = None
    asset_key: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.95


@dataclass
class ExtractedPage:
    inspection: PageInspection
    page_image_key: str
    qa_score: float
    verification_status: str  # verified | needs_review
    elements: list[ExtractedElement]


def _classify_text_block(text: str, max_font_size: float, is_bold: bool) -> str:
    stripped = text.strip()
    if ACTIVITY_RE.match(stripped):
        return "activity"
    if EXERCISE_RE.match(stripped):
        return "exercise"
    if len(stripped) <= 120 and (max_font_size >= 13.5 or (is_bold and max_font_size >= 11.5)):
        return "heading"
    return "paragraph"


def score_page_extraction(
    inspection: PageInspection,
    elements: list[ExtractedElement],
) -> tuple[float, str]:
    score = 1.0
    if inspection.recommended_path == "high_assurance":
        # Flag for specialist Docling/PaddleOCR/human verification
        score -= 0.25
    if inspection.char_count > 0 and not any(e.content_text for e in elements):
        score -= 0.40
    if inspection.image_count > 0 and not any(e.element_type == "diagram" for e in elements):
        score -= 0.15

    score = max(0.0, min(1.0, round(score, 3)))
    status = "verified" if score >= 0.90 else "needs_review"
    return score, status


def extract_chapter_pdf(
    pdf_path: Path,
    storage: ObjectStorage,
    asset_prefix: str,
    dpi: int = 200,
) -> list[ExtractedPage]:
    """Extract ground-truth page PNGs, text blocks, and diagram crops from a chapter PDF."""
    results: list[ExtractedPage] = []

    with pymupdf.open(pdf_path) as doc:
        for idx, page in enumerate(doc, start=1):
            inspection = inspect_page(page, idx)

            # 1. Ground-truth page image
            pix = page.get_pixmap(dpi=dpi)
            page_image_key = f"{asset_prefix}/pages/page_{idx:03d}.png"
            storage.upload_bytes(pix.tobytes("png"), page_image_key, content_type="image/png")

            # 2. Extract blocks in reading order
            page_dict = page.get_text("dict")
            raw_blocks = page_dict.get("blocks", [])
            # Sort top-to-bottom, left-to-right
            raw_blocks.sort(key=lambda b: (round(b["bbox"][1], 1), round(b["bbox"][0], 1)))

            elements: list[ExtractedElement] = []
            diagram_idx = 0

            for order, block in enumerate(raw_blocks):
                bbox = [round(float(v), 2) for v in block["bbox"]]
                if block.get("type") == 0:  # text block
                    lines_text: list[str] = []
                    max_font = 0.0
                    has_bold = False
                    for line in block.get("lines", []):
                        spans_text: list[str] = []
                        for span in line.get("spans", []):
                            t = span.get("text", "")
                            if t:
                                spans_text.append(t)
                                max_font = max(max_font, float(span.get("size", 0.0)))
                                if "bold" in span.get("font", "").lower():
                                    has_bold = True
                        joined_line = "".join(spans_text).strip()
                        if joined_line:
                            lines_text.append(joined_line)

                    full_text = "\n".join(lines_text).strip()
                    if not full_text:
                        continue

                    el_type = _classify_text_block(full_text, max_font, has_bold)
                    elements.append(
                        ExtractedElement(
                            element_type=el_type,
                            bbox=bbox,
                            reading_order=order,
                            content_text=full_text,
                            metadata={"max_font_size": round(max_font, 1), "is_bold": has_bold},
                            confidence=0.98 if inspection.recommended_path == "fast" else 0.75,
                        )
                    )
                elif block.get("type") == 1:  # image block
                    diagram_idx += 1
                    rect = pymupdf.Rect(bbox)
                    if rect.width < 12 or rect.height < 12:
                        continue
                    crop_pix = page.get_pixmap(clip=rect, dpi=dpi)
                    asset_key = f"{asset_prefix}/diagrams/p{idx:03d}_d{diagram_idx:02d}.png"
                    storage.upload_bytes(crop_pix.tobytes("png"), asset_key, content_type="image/png")
                    elements.append(
                        ExtractedElement(
                            element_type="diagram",
                            bbox=bbox,
                            reading_order=order,
                            asset_key=asset_key,
                            metadata={"width": round(rect.width, 1), "height": round(rect.height, 1)},
                            confidence=0.95 if inspection.recommended_path == "fast" else 0.80,
                        )
                    )

            qa_score, verification_status = score_page_extraction(inspection, elements)
            if inspection.recommended_path == "high_assurance":
                spec = run_high_assurance_specialists(pdf_path, idx)
                if spec.used_tools and spec.extra_elements:
                    for extra in spec.extra_elements:
                        elements.append(
                            ExtractedElement(
                                element_type=extra["element_type"],
                                bbox=[0.0, 0.0, 0.0, 0.0],
                                reading_order=len(elements),
                                content_text=extra.get("content_text"),
                                metadata=extra.get("metadata", {}),
                                confidence=0.9,
                            )
                        )
                    qa_score = min(1.0, round(qa_score + 0.15, 3))
                    verification_status = "verified" if qa_score >= 0.90 else "needs_review"
            results.append(
                ExtractedPage(
                    inspection=inspection,
                    page_image_key=page_image_key,
                    qa_score=qa_score,
                    verification_status=verification_status,
                    elements=elements,
                )
            )

    return results


async def persist_chapter_extraction(
    db: AsyncSession,
    chapter: Chapter,
    extracted_pages: list[ExtractedPage],
) -> dict[str, int]:
    """Upsert Page and PageElement rows for a chapter."""
    pages_saved = 0
    elements_saved = 0

    for ep in extracted_pages:
        pno = ep.inspection.page_number
        stmt = select(Page).where(Page.chapter_id == chapter.id, Page.page_number == pno)
        page_row = (await db.execute(stmt)).scalar_one_or_none()
        if page_row is None:
            page_row = Page(
                chapter_id=chapter.id,
                page_number=pno,
                raw_pdf_key=chapter.raw_pdf_key,
                page_image_key=ep.page_image_key,
                extraction_path=ep.inspection.recommended_path,
                qa_score=ep.qa_score,
                verification_status=ep.verification_status,
            )
            db.add(page_row)
            await db.flush()
        else:
            page_row.page_image_key = ep.page_image_key
            page_row.extraction_path = ep.inspection.recommended_path
            page_row.qa_score = ep.qa_score
            page_row.verification_status = ep.verification_status
            await db.execute(delete(PageElement).where(PageElement.page_id == page_row.id))

        pages_saved += 1
        for el in ep.elements:
            db.add(
                PageElement(
                    page_id=page_row.id,
                    element_type=el.element_type,
                    bbox_json=el.bbox,
                    reading_order=el.reading_order,
                    content_text=el.content_text,
                    latex=el.latex,
                    asset_key=el.asset_key,
                    metadata_json=el.metadata,
                    tsv=func.to_tsvector("english", el.content_text) if el.content_text else None,
                    confidence=el.confidence,
                    verification_status=ep.verification_status,
                )
            )
            elements_saved += 1

    await db.commit()
    return {"pages_saved": pages_saved, "elements_saved": elements_saved}
