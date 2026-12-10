"""Local embedding client (Ollama bge-m3 + deterministic fallback) and 5-stage Hybrid RAG."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Any

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.core.config import get_settings
from ncert_platform.db.models import Page, PageElement

EMBED_DIM = 1024
TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)


def _hash_embed(text_input: str, dim: int = EMBED_DIM) -> list[float]:
    """Deterministic normalized token-hash fallback vector when Ollama is offline."""
    vec = [0.0] * dim
    tokens = TOKEN_RE.findall(text_input.lower())
    if not tokens:
        return vec
    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


class EmbeddingClient:
    """Embeds text locally via Ollama (bge-m3), falling back to hash-embed if offline."""

    def __init__(self) -> None:
        settings = get_settings()
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.model = settings.ollama_embed_model

    async def embed(self, text_input: str) -> tuple[list[float], str]:
        cleaned = (text_input or "").strip()
        if not cleaned:
            return [0.0] * EMBED_DIM, "empty"
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.post(
                    f"{self.base_url}/api/embeddings",
                    json={"model": self.model, "prompt": cleaned[:4000]},
                )
                if resp.status_code == 200:
                    emb = resp.json().get("embedding")
                    if isinstance(emb, list) and len(emb) == EMBED_DIM:
                        return emb, f"ollama:{self.model}"
        except Exception:
            pass
        return _hash_embed(cleaned, EMBED_DIM), "fallback:hash_1024"


async def index_chapter_elements(db: AsyncSession, chapter_id: str) -> dict[str, Any]:
    """Generate embeddings for all unindexed text elements in a chapter."""
    stmt = (
        select(PageElement)
        .join(Page, PageElement.page_id == Page.id)
        .where(
            Page.chapter_id == chapter_id,
            PageElement.content_text.is_not(None),
            PageElement.embedding.is_(None),
        )
    )
    elements = (await db.execute(stmt)).scalars().all()
    client = EmbeddingClient()
    indexed = 0
    provider = "none"

    for el in elements:
        vec, provider = await client.embed(el.content_text or "")
        el.embedding = vec
        indexed += 1

    await db.commit()
    return {"elements_indexed": indexed, "provider": provider}


async def hybrid_retrieve(
    db: AsyncSession,
    query: str,
    class_grade: int,
    subject: str,
    chapter_id: str | None = None,
    language: str = "en",
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Metadata-filtered FTS + pgvector cosine similarity combined with Reciprocal Rank Fusion."""
    client = EmbeddingClient()
    q_vec, _ = await client.embed(query)
    q_vec_literal = "[" + ",".join(str(x) for x in q_vec) + "]"

    chapter_filter = "AND ch.id = :chapter_id" if chapter_id else ""

    sql = text(
        f"""
        WITH scoped AS (
            SELECT
                pe.id AS element_id,
                pe.element_type,
                pe.content_text,
                pe.latex,
                pe.bbox_json,
                pe.asset_key,
                pe.tsv,
                pe.embedding,
                p.page_number,
                p.page_image_key,
                ch.id AS chapter_id,
                ch.code AS chapter_code,
                ch.title AS chapter_title
            FROM page_elements pe
            JOIN pages p ON pe.page_id = p.id
            JOIN chapters ch ON p.chapter_id = ch.id
            JOIN textbook_editions te ON ch.edition_id = te.id
            JOIN textbooks tb ON te.textbook_id = tb.id
            LEFT JOIN licensing_records lr ON lr.textbook_edition_id = te.id
            WHERE tb.class_grade = :class_grade
              AND LOWER(tb.subject) = LOWER(:subject)
              AND tb.language = :language
              AND COALESCE(lr.license_status, 'internal_pilot') IN ('internal_pilot', 'licensed')
              AND pe.content_text IS NOT NULL
              {chapter_filter}
        ),
        fts_ranked AS (
            SELECT
                element_id,
                ROW_NUMBER() OVER (
                    ORDER BY ts_rank_cd(tsv, websearch_to_tsquery('english', :q)) DESC
                ) AS r_fts
            FROM scoped
            WHERE tsv @@ websearch_to_tsquery('english', :q)
            LIMIT 25
        ),
        vec_ranked AS (
            SELECT
                element_id,
                ROW_NUMBER() OVER (
                    ORDER BY embedding <=> CAST(:q_vec AS vector) ASC
                ) AS r_vec
            FROM scoped
            WHERE embedding IS NOT NULL
            LIMIT 25
        ),
        fused AS (
            SELECT
                s.element_id,
                s.element_type,
                s.content_text,
                s.latex,
                s.bbox_json,
                s.asset_key,
                s.page_number,
                s.page_image_key,
                s.chapter_id,
                s.chapter_code,
                s.chapter_title,
                (COALESCE(1.0 / (60 + f.r_fts), 0.0) + COALESCE(1.0 / (60 + v.r_vec), 0.0))::double precision AS rrf_score
            FROM scoped s
            LEFT JOIN fts_ranked f ON s.element_id = f.element_id
            LEFT JOIN vec_ranked v ON s.element_id = v.element_id
            WHERE f.element_id IS NOT NULL OR v.element_id IS NOT NULL
        )
        SELECT *
        FROM fused
        ORDER BY rrf_score DESC
        LIMIT :limit
        """
    )

    params: dict[str, Any] = {
        "q": query,
        "q_vec": q_vec_literal,
        "class_grade": class_grade,
        "subject": subject,
        "language": language,
        "limit": limit,
    }
    if chapter_id:
        params["chapter_id"] = chapter_id

    rows = (await db.execute(sql, params)).mappings().all()
    return [dict(r) for r in rows]
