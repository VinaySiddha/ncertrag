"""Lesson Planning & Rendering Microservice (Port 8005).

Orchestrates RAG (ChromaDB), Knowledge Graph, and Pedagogy services over HTTP.
"""

from __future__ import annotations

import json
from typing import Any
from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import HTMLResponse, Response
import httpx
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.core.config import get_settings
from ncert_platform.core.llm_router import LLMRouter
from ncert_platform.db.base import get_db
from ncert_platform.db.models import (
    Chapter,
    LessonPlan,
    Page,
    PageElement,
    PedagogyProfile,
    ResearchSource,
    TeachingMethod,
    Textbook,
    TextbookEdition,
)
from ncert_platform.planning.generator import (
    _build_deterministic_plan,
    _compute_cache_key,
    generate_weekly_lessons,
)
from ncert_platform.planning.renderer import render_lesson_docx, render_lesson_html, render_lesson_pdf
from ncert_platform.planning.schemas import LessonPlanSchema
from ncert_platform.planning.validator import validate_lesson_plan

app = FastAPI(title="NCERT Lesson Planning Service", version="0.1.0")


class GenerateLessonRequest(BaseModel):
    chapter_id: str
    topic: str
    duration_minutes: int = Field(default=50, ge=15, le=120)
    use_cache: bool = True


class GenerateWeeklyRequest(BaseModel):
    chapter_id: str
    weekly_topic: str
    days: int = Field(default=5, ge=1, le=5)
    duration_minutes: int = Field(default=50, ge=15, le=120)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": "planning_service"}


async def _fetch_rag_from_service(
    query: str, class_grade: int, subject: str, chapter_id: str, language: str
) -> list[dict[str, Any]]:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"{settings.rag_service_url}/search",
                params={
                    "q": query,
                    "class_grade": class_grade,
                    "subject": subject,
                    "chapter_id": chapter_id,
                    "language": language,
                    "limit": 6,
                },
            )
            if resp.status_code == 200:
                return resp.json()
    except Exception:
        pass
    # Fallback to in-process ChromaRAGStore when services aren't all booted separately
    from services.rag_service.chroma_store import ChromaRAGStore

    return await ChromaRAGStore().search(
        query=query,
        class_grade=class_grade,
        subject=subject,
        chapter_id=chapter_id,
        language=language,
        limit=6,
    )


async def _fetch_concepts_from_service(chapter_id: str) -> list[dict[str, Any]]:
    settings = get_settings()
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{settings.knowledge_service_url}/chapters/{chapter_id}/concepts")
            if resp.status_code == 200:
                return resp.json()
    except Exception:
        pass
    return []


@app.post("/lessons/generate")
async def create_lesson_plan(req: GenerateLessonRequest, db: AsyncSession = Depends(get_db)) -> dict:
    row = (
        await db.execute(
            select(Chapter, TextbookEdition, Textbook)
            .join(TextbookEdition, Chapter.edition_id == TextbookEdition.id)
            .join(Textbook, TextbookEdition.textbook_id == Textbook.id)
            .where(Chapter.id == req.chapter_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Chapter not found")
    chapter, edition, textbook = row

    profile = (
        await db.execute(select(PedagogyProfile).where(PedagogyProfile.is_active.is_(True)).limit(1))
    ).scalar_one_or_none()
    if profile is None:
        raise HTTPException(status_code=404, detail="No active PedagogyProfile")

    cache_key = _compute_cache_key(
        edition.id, chapter.id, req.topic, req.duration_minutes, profile.id, profile.version
    )
    if req.use_cache:
        cached = (
            await db.execute(select(LessonPlan).where(LessonPlan.cache_key == cache_key))
        ).scalar_one_or_none()
        if cached is not None:
            return {
                "id": cached.id,
                "status": cached.status,
                "model_used": cached.model_used,
                "cache_key": cached.cache_key,
                "validation": cached.validation_report_json,
                "plan": cached.plan_json,
            }

    retrieved = await _fetch_rag_from_service(
        req.topic, textbook.class_grade, textbook.subject, chapter.id, textbook.language
    )
    concepts_ctx = await _fetch_concepts_from_service(chapter.id)

    stage_name = "Preparatory" if textbook.class_grade <= 5 else "Middle"
    preferred_method_name = (profile.stage_rules_json or {}).get(stage_name, {}).get("preferred_method")
    method = None
    if preferred_method_name:
        method = (
            await db.execute(select(TeachingMethod).where(TeachingMethod.name == preferred_method_name))
        ).scalar_one_or_none()
    research_rows = (await db.execute(select(ResearchSource).limit(3))).scalars().all()

    valid_elements_rows = (
        await db.execute(
            select(PageElement.id, Page.page_number)
            .join(Page, PageElement.page_id == Page.id)
            .where(Page.chapter_id == chapter.id)
        )
    ).all()
    valid_element_ids = {str(eid) for eid, _ in valid_elements_rows}
    valid_pages = {int(pno) for _, pno in valid_elements_rows}

    system_prompt = (
        "You are an expert NCERT pedagogy-aware lesson planner. Return ONLY valid JSON matching LessonPlanSchema."
    )
    user_prompt = json.dumps(
        {
            "request": {
                "class_grade": textbook.class_grade,
                "subject": textbook.subject,
                "book": textbook.title,
                "chapter": chapter.code,
                "topic": req.topic,
                "duration_minutes": req.duration_minutes,
            },
            "pedagogy": profile.dimensions_json,
            "method": method.sequence_json if method else [],
            "concepts": concepts_ctx,
            "retrieved_elements": retrieved,
            "research": [r.practical_apps_json for r in research_rows],
        },
        default=str,
    )

    plan_obj, model_used = await LLMRouter().generate_json(system_prompt, user_prompt, LessonPlanSchema)
    if plan_obj is None:
        plan_obj = _build_deterministic_plan(
            textbook=textbook,
            chapter=chapter,
            topic=req.topic,
            duration_minutes=req.duration_minutes,
            method=method,
            profile=profile,
            retrieved_chunks=retrieved,
            concepts_ctx=concepts_ctx,
            research_rows=list(research_rows),
        )

    report = validate_lesson_plan(plan_obj, valid_element_ids, valid_pages, req.duration_minutes)
    record = LessonPlan(
        edition_id=edition.id,
        chapter_id=chapter.id,
        pedagogy_profile_id=profile.id,
        pedagogy_version=profile.version,
        cache_key=cache_key,
        status="validated" if report.passed else "draft",
        plan_json=plan_obj.model_dump(),
        validation_report_json=report.to_dict(),
        model_used=model_used,
        token_cost_usd=0.0 if model_used == "deterministic_template" else None,
    )
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return {
        "id": record.id,
        "status": record.status,
        "model_used": record.model_used,
        "cache_key": record.cache_key,
        "validation": record.validation_report_json,
        "plan": record.plan_json,
    }


@app.post("/lessons/weekly")
async def create_weekly_lessons(req: GenerateWeeklyRequest, db: AsyncSession = Depends(get_db)) -> list[dict]:
    plans = await generate_weekly_lessons(
        db=db,
        chapter_id=req.chapter_id,
        weekly_topic=req.weekly_topic,
        days=req.days,
        duration_minutes=req.duration_minutes,
    )
    return [
        {
            "id": lp.id,
            "status": lp.status,
            "topic": lp.plan_json.get("metadata", {}).get("topic"),
            "validation": lp.validation_report_json,
        }
        for lp in plans
    ]


@app.get("/lessons/{lesson_id}")
async def get_lesson_plan(lesson_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    lp = (await db.execute(select(LessonPlan).where(LessonPlan.id == lesson_id))).scalar_one_or_none()
    if lp is None:
        raise HTTPException(status_code=404, detail="LessonPlan not found")
    return {
        "id": lp.id,
        "status": lp.status,
        "model_used": lp.model_used,
        "validation": lp.validation_report_json,
        "plan": lp.plan_json,
    }


@app.get("/lessons/{lesson_id}/html", response_class=HTMLResponse)
async def get_lesson_plan_html(lesson_id: str, db: AsyncSession = Depends(get_db)) -> HTMLResponse:
    lp = (await db.execute(select(LessonPlan).where(LessonPlan.id == lesson_id))).scalar_one_or_none()
    if lp is None:
        raise HTTPException(status_code=404, detail="LessonPlan not found")
    return HTMLResponse(content=render_lesson_html(lp.plan_json))


@app.get("/lessons/{lesson_id}/pdf")
async def get_lesson_plan_pdf(lesson_id: str, db: AsyncSession = Depends(get_db)) -> Response:
    lp = (await db.execute(select(LessonPlan).where(LessonPlan.id == lesson_id))).scalar_one_or_none()
    if lp is None:
        raise HTTPException(status_code=404, detail="LessonPlan not found")
    return Response(
        content=render_lesson_pdf(lp.plan_json),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="lesson_{lesson_id}.pdf"'},
    )


@app.get("/lessons/{lesson_id}/docx")
async def get_lesson_plan_docx(lesson_id: str, db: AsyncSession = Depends(get_db)) -> Response:
    lp = (await db.execute(select(LessonPlan).where(LessonPlan.id == lesson_id))).scalar_one_or_none()
    if lp is None:
        raise HTTPException(status_code=404, detail="LessonPlan not found")
    return Response(
        content=render_lesson_docx(lp.plan_json),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="lesson_{lesson_id}.docx"'},
    )
