"""Dramatiq background workers for async PDF extraction and embedding indexing."""

from __future__ import annotations

import asyncio
from pathlib import Path

import dramatiq
from dramatiq.brokers.redis import RedisBroker
from sqlalchemy import select

from ncert_platform.core.config import get_settings
from ncert_platform.core.storage import ObjectStorage
from ncert_platform.db.base import AsyncSessionLocal
from ncert_platform.db.models import Chapter, Textbook, TextbookEdition
from ncert_platform.ingestion.extractor import extract_chapter_pdf, persist_chapter_extraction
from ncert_platform.knowledge.hybrid_rag import index_chapter_elements

settings = get_settings()
redis_broker = RedisBroker(url=settings.redis_url)
dramatiq.set_broker(redis_broker)


@dramatiq.actor(max_retries=3)
def extract_and_index_chapter(chapter_id: str) -> None:
    """Extract PDF pages/elements and generate pgvector embeddings asynchronously."""

    async def _run() -> None:
        storage = ObjectStorage(backend="auto")
        async with AsyncSessionLocal() as db:
            row = (
                await db.execute(
                    select(Chapter, TextbookEdition, Textbook)
                    .join(TextbookEdition, Chapter.edition_id == TextbookEdition.id)
                    .join(Textbook, TextbookEdition.textbook_id == Textbook.id)
                    .where(Chapter.id == chapter_id)
                )
            ).one_or_none()
            if row is None:
                return
            chapter, edition, textbook = row
            pdf_path = Path(chapter.raw_pdf_key or "")
            if not pdf_path.exists():
                return
            prefix = (
                f"extracted/NCERT/class_{textbook.class_grade}/"
                f"{textbook.book_code}/{edition.edition_year}/{chapter.code}"
            )
            extracted = extract_chapter_pdf(pdf_path, storage=storage, asset_prefix=prefix)
            await persist_chapter_extraction(db, chapter, extracted)
            await index_chapter_elements(db, chapter.id)

    asyncio.run(_run())
