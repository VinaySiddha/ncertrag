"""Ingestion & Document Intelligence Microservice (Port 8001)."""

from __future__ import annotations

from pathlib import Path
from fastapi import Depends, FastAPI, HTTPException
import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.core.config import get_settings
from ncert_platform.core.storage import ObjectStorage
from ncert_platform.db.base import get_db
from ncert_platform.db.models import Chapter, Page, PageElement, Textbook, TextbookEdition
from ncert_platform.ingestion.extractor import extract_chapter_pdf, persist_chapter_extraction

app = FastAPI(title="NCERT Ingestion Service", version="0.1.0")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "ingestion_service"}


@app.get("/textbooks")
async def list_textbooks(
    class_grade: int | None = None,
    subject: str | None = None,
    language: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    stmt = select(Textbook).order_by(Textbook.class_grade, Textbook.subject, Textbook.title)
    if class_grade is not None:
        stmt = stmt.where(Textbook.class_grade == class_grade)
    if subject is not None:
        stmt = stmt.where(Textbook.subject == subject)
    if language is not None:
        stmt = stmt.where(Textbook.language == language)

    books = (await db.execute(stmt)).scalars().all()
    results = []
    for book in books:
        editions = (
            await db.execute(select(TextbookEdition).where(TextbookEdition.textbook_id == book.id))
        ).scalars().all()
        results.append(
            {
                "id": book.id,
                "board": book.board,
                "class_grade": book.class_grade,
                "subject": book.subject,
                "book_code": book.book_code,
                "title": book.title,
                "language": book.language,
                "editions": [
                    {
                        "id": ed.id,
                        "edition_year": ed.edition_year,
                        "page_count": ed.page_count,
                        "status": ed.status,
                        "sha256": ed.sha256,
                    }
                    for ed in editions
                ],
            }
        )
    return results


@app.get("/editions/{edition_id}/chapters")
async def list_edition_chapters(edition_id: str, db: AsyncSession = Depends(get_db)) -> list[dict]:
    chapters = (
        await db.execute(
            select(Chapter)
            .where(Chapter.edition_id == edition_id)
            .order_by(Chapter.is_prelims.asc(), Chapter.chapter_number.asc().nulls_last(), Chapter.code.asc())
        )
    ).scalars().all()
    return [
        {
            "id": ch.id,
            "code": ch.code,
            "chapter_number": ch.chapter_number,
            "title": ch.title,
            "is_prelims": ch.is_prelims,
        }
        for ch in chapters
    ]


@app.get("/chapters/{chapter_id}/pages")
async def get_chapter_pages(chapter_id: str, db: AsyncSession = Depends(get_db)) -> list[dict]:
    pages = (
        await db.execute(select(Page).where(Page.chapter_id == chapter_id).order_by(Page.page_number))
    ).scalars().all()
    output = []
    for p in pages:
        elements = (
            await db.execute(
                select(PageElement).where(PageElement.page_id == p.id).order_by(PageElement.reading_order)
            )
        ).scalars().all()
        output.append(
            {
                "id": p.id,
                "page_number": p.page_number,
                "page_image_key": p.page_image_key,
                "extraction_path": p.extraction_path,
                "qa_score": p.qa_score,
                "verification_status": p.verification_status,
                "elements": [
                    {
                        "id": el.id,
                        "element_type": el.element_type,
                        "bbox": el.bbox_json,
                        "content_text": el.content_text,
                        "asset_key": el.asset_key,
                        "confidence": el.confidence,
                    }
                    for el in elements
                ],
            }
        )
    return output


@app.get("/qa/needs-review")
async def list_pages_needing_review(limit: int = 50, db: AsyncSession = Depends(get_db)) -> list[dict]:
    stmt = (
        select(Page, Chapter)
        .join(Chapter, Page.chapter_id == Chapter.id)
        .where(Page.verification_status == "needs_review")
        .order_by(Page.qa_score.asc())
        .limit(limit)
    )
    rows = (await db.execute(stmt)).all()
    return [
        {
            "page_id": page.id,
            "chapter_id": chapter.id,
            "chapter_code": chapter.code,
            "page_number": page.page_number,
            "extraction_path": page.extraction_path,
            "qa_score": page.qa_score,
            "page_image_key": page.page_image_key,
        }
        for page, chapter in rows
    ]


@app.post("/chapters/{chapter_id}/extract")
async def extract_chapter(chapter_id: str, sync_rag: bool = True, db: AsyncSession = Depends(get_db)) -> dict:
    row = (
        await db.execute(
            select(Chapter, TextbookEdition, Textbook)
            .join(TextbookEdition, Chapter.edition_id == TextbookEdition.id)
            .join(Textbook, TextbookEdition.textbook_id == Textbook.id)
            .where(Chapter.id == chapter_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Chapter not found")
    chapter, edition, textbook = row
    pdf_path = Path(chapter.raw_pdf_key or "")
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail=f"PDF not found at {pdf_path}")

    storage = ObjectStorage(backend="auto")
    prefix = f"extracted/NCERT/class_{textbook.class_grade}/{textbook.book_code}/{edition.edition_year}/{chapter.code}"
    extracted = extract_chapter_pdf(pdf_path, storage=storage, asset_prefix=prefix)
    stats = await persist_chapter_extraction(db, chapter, extracted)

    if sync_rag:
        settings = get_settings()
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(f"{settings.rag_service_url}/sync-postgres", params={"chapter_id": chapter_id})
        except Exception:
            pass

    return {"chapter_id": chapter_id, **stats}
