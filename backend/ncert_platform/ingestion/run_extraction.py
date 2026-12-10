"""CLI to run Phase 2 extraction on catalogued chapters (e.g., Class 5 pilot)."""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from sqlalchemy import select
from ncert_platform.core.storage import ObjectStorage
from ncert_platform.db.base import AsyncSessionLocal
from ncert_platform.db.models import Chapter, Textbook, TextbookEdition
from ncert_platform.ingestion.extractor import extract_chapter_pdf, persist_chapter_extraction


async def run_extraction(class_grade: int, book_code: str | None = None, limit_chapters: int = 2) -> None:
    storage = ObjectStorage(backend="auto")
    async with AsyncSessionLocal() as db:
        stmt = (
            select(Chapter, TextbookEdition, Textbook)
            .join(TextbookEdition, Chapter.edition_id == TextbookEdition.id)
            .join(Textbook, TextbookEdition.textbook_id == Textbook.id)
            .where(Textbook.class_grade == class_grade, Chapter.is_prelims.is_(False))
            .order_by(Textbook.book_code, Chapter.chapter_number)
        )
        if book_code:
            stmt = stmt.where(Textbook.book_code == book_code)

        rows = (await db.execute(stmt)).all()[:limit_chapters]
        if not rows:
            print("No matching chapters found. Run collector first.")
            return

        for chapter, edition, textbook in rows:
            pdf_path = Path(chapter.raw_pdf_key or "")
            if not pdf_path.exists():
                print(f"Skipping {chapter.code}: local PDF not found at {pdf_path}")
                continue
            prefix = f"extracted/NCERT/class_{textbook.class_grade}/{textbook.book_code}/{edition.edition_year}/{chapter.code}"
            extracted = extract_chapter_pdf(pdf_path, storage=storage, asset_prefix=prefix)
            stats = await persist_chapter_extraction(db, chapter, extracted)
            needs_review = sum(1 for p in extracted if p.verification_status == "needs_review")
            print(
                f"Extracted {textbook.title} ({chapter.code}): "
                f"{stats['pages_saved']} pages, {stats['elements_saved']} elements, "
                f"{needs_review} pages flagged for review."
            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Phase 2 PDF extraction")
    parser.add_argument("--class-grade", type=int, default=5)
    parser.add_argument("--book-code", default=None)
    parser.add_argument("--limit", type=int, default=2)
    args = parser.parse_args()
    asyncio.run(run_extraction(args.class_grade, args.book_code, args.limit))
