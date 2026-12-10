"""Knowledge Graph & Curriculum Microservice (Port 8003)."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.db.base import get_db
from ncert_platform.db.models import Concept
from ncert_platform.knowledge.graph import get_chapter_concepts_with_context, get_prerequisite_tree
from ncert_platform.knowledge.seed_pilot import seed_pilot_knowledge

app = FastAPI(title="NCERT Knowledge Graph Service", version="0.1.0")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "knowledge_service"}


@app.get("/concepts/{slug}/prerequisites")
async def get_concept_prerequisites(
    slug: str, max_depth: int = 4, db: AsyncSession = Depends(get_db)
) -> dict:
    concept = (await db.execute(select(Concept).where(Concept.slug == slug))).scalar_one_or_none()
    if concept is None:
        raise HTTPException(status_code=404, detail=f"Concept '{slug}' not found")
    prereqs = await get_prerequisite_tree(db, concept.id, max_depth=max_depth)
    return {
        "concept": {
            "id": concept.id,
            "canonical_name": concept.canonical_name,
            "slug": concept.slug,
            "intro_grade": concept.intro_grade,
            "misconceptions": concept.misconceptions_json,
        },
        "prerequisites": prereqs,
    }


@app.get("/chapters/{chapter_id}/concepts")
async def get_chapter_concepts(chapter_id: str, db: AsyncSession = Depends(get_db)) -> list[dict]:
    return await get_chapter_concepts_with_context(db, chapter_id)


@app.post("/seed")
async def seed_knowledge(db: AsyncSession = Depends(get_db)) -> dict:
    return await seed_pilot_knowledge(db)
