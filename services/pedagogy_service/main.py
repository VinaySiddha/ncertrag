"""Pedagogy & Research Library Microservice (Port 8004)."""

from __future__ import annotations

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.db.base import get_db
from ncert_platform.db.models import PedagogyProfile, ResearchSource, TeachingMethod
from ncert_platform.pedagogy.seed_pedagogy import seed_pedagogy_and_research

app = FastAPI(title="NCERT Pedagogy & Research Service", version="0.1.0")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "pedagogy_service"}


@app.get("/pedagogy/active")
async def get_active_pedagogy(db: AsyncSession = Depends(get_db)) -> dict:
    profile = (
        await db.execute(select(PedagogyProfile).where(PedagogyProfile.is_active.is_(True)).limit(1))
    ).scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=404, detail="No active pedagogy profile")
    return {
        "id": profile.id,
        "name": profile.name,
        "version": profile.version,
        "dimensions": profile.dimensions_json,
        "stage_rules": profile.stage_rules_json,
        "timing_defaults": profile.timing_defaults_json,
    }


@app.get("/methods")
async def list_methods(db: AsyncSession = Depends(get_db)) -> list[dict]:
    rows = (await db.execute(select(TeachingMethod))).scalars().all()
    return [
        {
            "id": m.id,
            "name": m.name,
            "purpose": m.purpose,
            "teacher_role": m.teacher_role,
            "student_role": m.student_role,
            "sequence": m.sequence_json,
            "assessment": m.assessment_json,
        }
        for m in rows
    ]


@app.get("/research")
async def list_research(limit: int = 5, db: AsyncSession = Depends(get_db)) -> list[dict]:
    rows = (await db.execute(select(ResearchSource).limit(limit))).scalars().all()
    return [
        {
            "id": r.id,
            "topic": r.topic,
            "title": r.title,
            "year": r.year,
            "findings": r.findings_json,
            "limitations": r.limitations_json,
            "practical_apps": r.practical_apps_json,
        }
        for r in rows
    ]


@app.post("/seed")
async def seed_pedagogy(db: AsyncSession = Depends(get_db)) -> dict:
    return await seed_pedagogy_and_research(db)
