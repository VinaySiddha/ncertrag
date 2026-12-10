from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.core.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from ncert_platform.core.config import get_settings
from ncert_platform.db.base import get_db
from ncert_platform.db.models import (
    Chapter,
    Concept,
    LessonPlan,
    Page,
    PageElement,
    PedagogyProfile,
    Textbook,
    TextbookEdition,
    User,
)
from ncert_platform.knowledge.graph import get_chapter_concepts_with_context, get_prerequisite_tree
from ncert_platform.knowledge.hybrid_rag import hybrid_retrieve
from ncert_platform.planning.generator import generate_lesson_plan, generate_weekly_lessons
from ncert_platform.planning.renderer import render_lesson_docx, render_lesson_html, render_lesson_pdf

settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health(db: AsyncSession = Depends(get_db)) -> dict[str, str]:
    await db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}


class AuthRequest(BaseModel):
    email: str
    password: str = Field(min_length=6)


@app.post("/api/v1/auth/register")
async def register_user(req: AuthRequest, db: AsyncSession = Depends(get_db)) -> dict:
    existing = (await db.execute(select(User).where(User.email == req.email))).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status_code=409, detail="Email already registered")
    user = User(email=req.email, role="teacher", password_hash=hash_password(req.password))
    db.add(user)
    await db.commit()
    await db.refresh(user)
    token = create_access_token(user.id, user.email, user.role)
    return {"access_token": token, "token_type": "bearer", "user": {"id": user.id, "email": user.email, "role": user.role}}


@app.post("/api/v1/auth/login")
async def login_user(req: AuthRequest, db: AsyncSession = Depends(get_db)) -> dict:
    user = (await db.execute(select(User).where(User.email == req.email))).scalar_one_or_none()
    if user is None or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_access_token(user.id, user.email, user.role)
    return {"access_token": token, "token_type": "bearer", "user": {"id": user.id, "email": user.email, "role": user.role}}


@app.get("/api/v1/auth/me")
async def auth_me(user: User = Depends(get_current_user)) -> dict:
    return {"id": user.id, "email": user.email, "role": user.role}


@app.get("/api/v1/pedagogy/active")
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


@app.get("/api/v1/textbooks")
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
            await db.execute(
                select(TextbookEdition).where(TextbookEdition.textbook_id == book.id)
            )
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


@app.get("/api/v1/editions/{edition_id}/chapters")
async def list_edition_chapters(
    edition_id: str,
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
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


@app.get("/api/v1/chapters/{chapter_id}/pages")
async def get_chapter_pages(
    chapter_id: str,
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    pages = (
        await db.execute(
            select(Page).where(Page.chapter_id == chapter_id).order_by(Page.page_number)
        )
    ).scalars().all()

    output = []
    for p in pages:
        elements = (
            await db.execute(
                select(PageElement)
                .where(PageElement.page_id == p.id)
                .order_by(PageElement.reading_order)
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


@app.get("/api/v1/qa/needs-review")
async def list_pages_needing_review(
    limit: int = 50,
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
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


@app.get("/api/v1/concepts/{slug}/prerequisites")
async def get_concept_prerequisites(
    slug: str,
    max_depth: int = 4,
    db: AsyncSession = Depends(get_db),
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


@app.get("/api/v1/chapters/{chapter_id}/concepts")
async def get_chapter_concepts(
    chapter_id: str,
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    return await get_chapter_concepts_with_context(db, chapter_id)


@app.get("/api/v1/search/hybrid")
async def search_hybrid(
    q: str,
    class_grade: int,
    subject: str,
    chapter_id: str | None = None,
    limit: int = 8,
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    return await hybrid_retrieve(
        db=db,
        query=q,
        class_grade=class_grade,
        subject=subject,
        chapter_id=chapter_id,
        limit=limit,
    )


class GenerateLessonRequest(BaseModel):
    chapter_id: str
    topic: str
    duration_minutes: int = Field(default=50, ge=15, le=120)
    use_cache: bool = True


@app.post("/api/v1/lessons/generate")
async def create_lesson_plan(
    req: GenerateLessonRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    try:
        lp = await generate_lesson_plan(
            db=db,
            chapter_id=req.chapter_id,
            topic=req.topic,
            duration_minutes=req.duration_minutes,
            use_cache=req.use_cache,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {
        "id": lp.id,
        "status": lp.status,
        "model_used": lp.model_used,
        "cache_key": lp.cache_key,
        "validation": lp.validation_report_json,
        "plan": lp.plan_json,
    }


class GenerateWeeklyRequest(BaseModel):
    chapter_id: str
    weekly_topic: str
    days: int = Field(default=5, ge=1, le=5)
    duration_minutes: int = Field(default=50, ge=15, le=120)


@app.post("/api/v1/lessons/weekly")
async def create_weekly_lessons(
    req: GenerateWeeklyRequest,
    db: AsyncSession = Depends(get_db),
) -> list[dict]:
    try:
        plans = await generate_weekly_lessons(
            db=db,
            chapter_id=req.chapter_id,
            weekly_topic=req.weekly_topic,
            days=req.days,
            duration_minutes=req.duration_minutes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return [
        {
            "id": lp.id,
            "status": lp.status,
            "topic": lp.plan_json.get("metadata", {}).get("topic"),
            "validation": lp.validation_report_json,
        }
        for lp in plans
    ]


@app.get("/api/v1/lessons/{lesson_id}")
async def get_lesson_plan(
    lesson_id: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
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


@app.get("/api/v1/lessons/{lesson_id}/html", response_class=HTMLResponse)
async def get_lesson_plan_html(
    lesson_id: str,
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    lp = (await db.execute(select(LessonPlan).where(LessonPlan.id == lesson_id))).scalar_one_or_none()
    if lp is None:
        raise HTTPException(status_code=404, detail="LessonPlan not found")
    return HTMLResponse(content=render_lesson_html(lp.plan_json))


@app.get("/api/v1/lessons/{lesson_id}/pdf")
async def get_lesson_plan_pdf(
    lesson_id: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    lp = (await db.execute(select(LessonPlan).where(LessonPlan.id == lesson_id))).scalar_one_or_none()
    if lp is None:
        raise HTTPException(status_code=404, detail="LessonPlan not found")
    pdf_bytes = render_lesson_pdf(lp.plan_json)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="lesson_{lesson_id}.pdf"'},
    )


@app.get("/api/v1/lessons/{lesson_id}/docx")
async def get_lesson_plan_docx(
    lesson_id: str,
    db: AsyncSession = Depends(get_db),
) -> Response:
    lp = (await db.execute(select(LessonPlan).where(LessonPlan.id == lesson_id))).scalar_one_or_none()
    if lp is None:
        raise HTTPException(status_code=404, detail="LessonPlan not found")
    docx_bytes = render_lesson_docx(lp.plan_json)
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="lesson_{lesson_id}.docx"'},
    )
