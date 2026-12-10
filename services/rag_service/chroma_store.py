"""Stage 3: ChromaDB Vector Store backed by Stage 1 Chunker + Stage 2 Embedder + Stage 4 RRF."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import chromadb
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.core.config import get_settings
from ncert_platform.db.models import Chapter, LicensingRecord, Page, PageElement, Textbook, TextbookEdition
from services.rag_service.chunker import build_chunks_from_elements
from services.rag_service.embedder import EmbeddingClient
from services.rag_service.pipeline import rerank_with_rrf


def get_chroma_client(persist_dir: Path | None = None) -> chromadb.ClientAPI:
    """Connect to ChromaDB server if reachable, else use local PersistentClient."""
    settings = get_settings()
    if persist_dir is None:
        try:
            client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port)
            client.heartbeat()
            return client
        except Exception:
            pass
    target = persist_dir or settings.chroma_persist_dir
    target.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(target))


class ChromaRAGStore:
    """Clean 4-stage ChromaDB RAG store."""

    def __init__(self, persist_dir: Path | None = None, collection_name: str | None = None) -> None:
        settings = get_settings()
        self.client = get_chroma_client(persist_dir=persist_dir)
        self.collection = self.client.get_or_create_collection(
            name=collection_name or settings.chroma_collection,
            metadata={"hnsw:space": "cosine"},
        )
        self.embedder = EmbeddingClient()

    async def index_items(self, items: list[dict[str, Any]]) -> dict[str, Any]:
        chunks = build_chunks_from_elements(items)
        if not chunks:
            return {"indexed": 0, "raw_elements": len(items), "provider": "none"}

        ids: list[str] = []
        documents: list[str] = []
        embeddings: list[list[float]] = []
        metadatas: list[dict[str, Any]] = []
        provider = "none"

        for ch in chunks:
            vec, provider = await self.embedder.embed(ch.text)
            ids.append(ch.chunk_id)
            documents.append(ch.text)
            embeddings.append(vec)
            metadatas.append(
                {
                    "element_id": ch.primary_element_id,
                    "class_grade": ch.class_grade,
                    "subject": ch.subject,
                    "language": ch.language,
                    "chapter_id": ch.chapter_id,
                    "chapter_code": ch.chapter_code,
                    "chapter_title": ch.chapter_title,
                    "page_number": ch.page_number,
                    "element_type": ch.element_type,
                }
            )

        self.collection.upsert(
            ids=ids,
            documents=documents,
            embeddings=embeddings,
            metadatas=metadatas,
        )
        return {"indexed": len(ids), "raw_elements": len(items), "provider": provider}

    async def sync_from_postgres(self, db: AsyncSession, chapter_id: str | None = None) -> dict[str, Any]:
        stmt = (
            select(PageElement, Page, Chapter, Textbook)
            .join(Page, PageElement.page_id == Page.id)
            .join(Chapter, Page.chapter_id == Chapter.id)
            .join(TextbookEdition, Chapter.edition_id == TextbookEdition.id)
            .join(Textbook, TextbookEdition.textbook_id == Textbook.id)
            .outerjoin(LicensingRecord, LicensingRecord.textbook_edition_id == TextbookEdition.id)
            .where(PageElement.content_text.is_not(None))
            .order_by(Chapter.id, Page.page_number, PageElement.reading_order)
        )
        if chapter_id:
            stmt = stmt.where(Chapter.id == chapter_id)

        rows = (await db.execute(stmt)).all()
        items = [
            {
                "element_id": el.id,
                "content_text": el.content_text,
                "class_grade": tb.class_grade,
                "subject": tb.subject,
                "language": tb.language,
                "chapter_id": ch.id,
                "chapter_code": ch.code,
                "chapter_title": ch.title,
                "page_number": p.page_number,
                "element_type": el.element_type,
            }
            for el, p, ch, tb in rows
        ]
        return await self.index_items(items)

    async def search(
        self,
        query: str,
        class_grade: int,
        subject: str,
        chapter_id: str | None = None,
        language: str = "en",
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        q_vec, _ = await self.embedder.embed(query)
        filters: list[dict[str, Any]] = [
            {"class_grade": {"$eq": int(class_grade)}},
            {"subject": {"$eq": subject.lower()}},
            {"language": {"$eq": language}},
        ]
        if chapter_id:
            filters.append({"chapter_id": {"$eq": chapter_id}})

        total = self.collection.count()
        if total == 0:
            return []

        n_candidates = min(total, max(limit * 3, 15))
        res = self.collection.query(
            query_embeddings=[q_vec],
            n_results=n_candidates,
            where={"$and": filters},
            include=["documents", "metadatas", "distances"],
        )

        ids = (res.get("ids") or [[]])[0]
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]

        candidates: list[dict[str, Any]] = []
        for cid, doc, meta, dist in zip(ids, docs, metas, dists):
            candidates.append(
                {
                    "chunk_id": cid,
                    "element_id": meta.get("element_id", cid),
                    "content_text": doc,
                    "class_grade": meta.get("class_grade"),
                    "subject": meta.get("subject"),
                    "chapter_id": meta.get("chapter_id"),
                    "chapter_code": meta.get("chapter_code"),
                    "chapter_title": meta.get("chapter_title"),
                    "page_number": meta.get("page_number"),
                    "element_type": meta.get("element_type"),
                    "dense_score": round(max(0.0, 1.0 - float(dist)), 6),
                }
            )

        return rerank_with_rrf(query=query, candidates=candidates, limit=limit)
