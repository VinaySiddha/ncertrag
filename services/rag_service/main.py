"""ChromaDB RAG Microservice (Port 8002)."""

from __future__ import annotations

from typing import Any
from fastapi import Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.db.base import get_db
from services.rag_service.chroma_store import ChromaRAGStore

app = FastAPI(title="NCERT RAG Service (ChromaDB)", version="0.1.0")
_store: ChromaRAGStore | None = None


def get_store() -> ChromaRAGStore:
    global _store
    if _store is None:
        _store = ChromaRAGStore()
    return _store


class IndexRequest(BaseModel):
    items: list[dict[str, Any]]


@app.get("/health")
async def health() -> dict[str, Any]:
    store = get_store()
    return {"status": "ok", "service": "rag_service", "vector_count": store.collection.count()}


@app.post("/index")
async def index_elements(req: IndexRequest) -> dict[str, Any]:
    return await get_store().index_items(req.items)


@app.post("/sync-postgres")
async def sync_postgres(
    chapter_id: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    return await get_store().sync_from_postgres(db, chapter_id=chapter_id)


@app.get("/search")
async def search(
    q: str,
    class_grade: int,
    subject: str,
    chapter_id: str | None = None,
    language: str = "en",
    limit: int = 8,
) -> list[dict[str, Any]]:
    return await get_store().search(
        query=q,
        class_grade=class_grade,
        subject=subject,
        chapter_id=chapter_id,
        language=language,
        limit=limit,
    )
