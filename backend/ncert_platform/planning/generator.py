"""5-Stage Pedagogy-Aware Lesson Plan Generation Pipeline."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.core.llm_router import LLMRouter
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
from ncert_platform.knowledge.graph import get_chapter_concepts_with_context
from ncert_platform.knowledge.hybrid_rag import hybrid_retrieve
from ncert_platform.planning.schemas import (
    DifferentiationBlock,
    LessonMetadata,
    LessonPlanSchema,
    LessonStage,
    SourceReference,
)
from ncert_platform.planning.validator import validate_lesson_plan

PROMPT_VERSION = "v1"


def _compute_cache_key(
    edition_id: str,
    chapter_id: str,
    topic: str,
    duration_minutes: int,
    pedagogy_id: str,
    pedagogy_version: int,
) -> str:
    raw = f"{edition_id}|{chapter_id}|{topic.strip().lower()}|{duration_minutes}|{pedagogy_id}|{pedagogy_version}|{PROMPT_VERSION}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _allocate_stage_timings(
    stage_names: list[str], total_minutes: int, defaults: dict[str, int] | None = None
) -> list[tuple[str, int]]:
    if defaults and sum(defaults.values()) == total_minutes and len(defaults) == len(stage_names):
        return list(defaults.items())
    n = max(1, len(stage_names))
    base = total_minutes // n
    rem = total_minutes % n
    return [(name, base + (1 if i < rem else 0)) for i, name in enumerate(stage_names)]


def _build_deterministic_plan(
    textbook: Textbook,
    chapter: Chapter,
    topic: str,
    duration_minutes: int,
    method: TeachingMethod | None,
    profile: PedagogyProfile,
    retrieved_chunks: list[dict[str, Any]],
    concepts_ctx: list[dict[str, Any]],
    research_rows: list[ResearchSource],
) -> LessonPlanSchema:
    stage_names = (
        [s.split(":", 1)[0].strip() for s in method.sequence_json]
        if method and method.sequence_json
        else ["Engage", "Explore", "Explain", "Apply", "Evaluate"]
    )
    default_timings = profile.timing_defaults_json.get("stages") if profile.timing_defaults_json else None
    allocated = _allocate_stage_timings(stage_names, duration_minutes, default_timings)

    prereqs: list[str] = []
    misconceptions: list[str] = []
    objectives: list[str] = []
    for c in concepts_ctx:
        misconceptions.extend(c.get("misconceptions", []))
        for p in c.get("prerequisites", []):
            prereqs.append(f"{p['canonical_name']} (Class {p.get('intro_grade')})")
        for lo in c.get("learning_outcomes", []):
            objectives.append(f"[{lo['code']}] {lo['description']}")

    if not objectives:
        objectives = [
            f"Explain core ideas of {topic} using examples from {textbook.title}.",
            f"Apply {topic} concepts to solve contextual problems.",
        ]

    source_refs = [
        SourceReference(
            element_id=str(ch["element_id"]),
            page_number=int(ch["page_number"]),
            excerpt=(ch["content_text"] or "")[:180],
        )
        for ch in retrieved_chunks[:4]
    ]

    stages: list[LessonStage] = []
    for idx, (st_name, mins) in enumerate(allocated):
        step_desc = (
            method.sequence_json[idx]
            if method and idx < len(method.sequence_json)
            else f"{st_name} activity on {topic}"
        )
        excerpt_hint = source_refs[idx % len(source_refs)].excerpt if source_refs else topic
        stages.append(
            LessonStage(
                stage=st_name,
                duration_minutes=mins,
                teacher_actions=[
                    f"Guide students through {step_desc}.",
                    f"Reference NCERT page {source_refs[0].page_number if source_refs else 1}: \"{excerpt_hint[:90]}...\"",
                ],
                student_actions=[
                    f"Participate in {st_name.lower()} task in pairs using concrete/visual models.",
                    "Record observations and explain reasoning.",
                ],
                questions=[f"How does this connect to {topic}?"],
                assessment=["Observe pair reasoning and check for misconceptions."],
            )
        )

    return LessonPlanSchema(
        metadata=LessonMetadata(
            class_grade=textbook.class_grade,
            subject=textbook.subject,
            book_title=textbook.title,
            chapter_code=chapter.code,
            topic=topic,
            duration_minutes=duration_minutes,
            pedagogy_method=method.name if method else profile.name,
        ),
        learning_objectives=objectives,
        prerequisites=list(dict.fromkeys(prereqs)),
        anticipated_misconceptions=list(dict.fromkeys(misconceptions)),
        resources=[
            f"NCERT {textbook.title} ({chapter.code}), Pages {', '.join(str(r.page_number) for r in source_refs)}"
        ],
        lesson_stages=stages,
        differentiation=DifferentiationBlock(
            support=["Provide visual manipulatives and guided step-by-step examples."],
            extension=["Pose multi-step reasoning challenge from chapter exercises."],
        ),
        homework=[f"Complete practice questions on {topic} from {chapter.code} and write one real-life example."],
        source_references=source_refs,
        research_evidence_used=[f"{r.topic}: {r.findings_json[0]}" for r in research_rows if r.findings_json],
        teacher_reflection=[f"Were students able to overcome misconceptions around {topic}?"],
    )


async def generate_lesson_plan(
    db: AsyncSession,
    chapter_id: str,
    topic: str,
    duration_minutes: int = 50,
    use_cache: bool = True,
) -> LessonPlan:
    # Load chapter, edition, textbook
    row = (
        await db.execute(
            select(Chapter, TextbookEdition, Textbook)
            .join(TextbookEdition, Chapter.edition_id == TextbookEdition.id)
            .join(Textbook, TextbookEdition.textbook_id == Textbook.id)
            .where(Chapter.id == chapter_id)
        )
    ).one_or_none()
    if row is None:
        raise ValueError(f"Chapter '{chapter_id}' not found.")
    chapter, edition, textbook = row

    # Load active pedagogy profile
    profile = (
        await db.execute(
            select(PedagogyProfile).where(PedagogyProfile.is_active.is_(True)).limit(1)
        )
    ).scalar_one_or_none()
    if profile is None:
        raise ValueError("No active PedagogyProfile found. Run seed_pedagogy first.")

    # Stage 1: Cache lookup
    cache_key = _compute_cache_key(
        edition.id, chapter.id, topic, duration_minutes, profile.id, profile.version
    )
    if use_cache:
        cached = (
            await db.execute(select(LessonPlan).where(LessonPlan.cache_key == cache_key))
        ).scalar_one_or_none()
        if cached is not None:
            return cached

    # Stage 2: Context Assembly (Hybrid RAG + Knowledge Graph + Pedagogy + Research)
    retrieved = await hybrid_retrieve(
        db=db,
        query=topic,
        class_grade=textbook.class_grade,
        subject=textbook.subject,
        chapter_id=chapter.id,
        language=textbook.language,
        limit=6,
    )
    concepts_ctx = await get_chapter_concepts_with_context(db, chapter.id)
    stage_name = "Preparatory" if textbook.class_grade <= 5 else "Middle"
    preferred_method_name = (
        (profile.stage_rules_json or {}).get(stage_name, {}).get("preferred_method")
    )
    method = None
    if preferred_method_name:
        method = (
            await db.execute(
                select(TeachingMethod).where(TeachingMethod.name == preferred_method_name)
            )
        ).scalar_one_or_none()

    research_rows = (await db.execute(select(ResearchSource).limit(3))).scalars().all()

    # Valid IDs for Stage 5 provenance check
    valid_elements_rows = (
        await db.execute(
            select(PageElement.id, Page.page_number)
            .join(Page, PageElement.page_id == Page.id)
            .where(Page.chapter_id == chapter.id)
        )
    ).all()
    valid_element_ids = {str(eid) for eid, _ in valid_elements_rows}
    valid_pages = {int(pno) for _, pno in valid_elements_rows}

    # Stage 3 & 4: Structured LLM Generation (with deterministic fallback)
    system_prompt = (
        "You are an expert NCERT pedagogy-aware lesson planner. "
        "Return ONLY valid JSON matching LessonPlanSchema. "
        "Cite ONLY the provided element_id and page_number values, and ensure stage durations sum to duration_minutes."
    )
    user_prompt = json.dumps(
        {
            "request": {
                "class_grade": textbook.class_grade,
                "subject": textbook.subject,
                "book": textbook.title,
                "chapter": chapter.code,
                "topic": topic,
                "duration_minutes": duration_minutes,
            },
            "pedagogy": profile.dimensions_json,
            "method": method.sequence_json if method else [],
            "concepts": concepts_ctx,
            "retrieved_elements": [
                {
                    "element_id": str(r["element_id"]),
                    "page_number": r["page_number"],
                    "text": (r["content_text"] or "")[:300],
                }
                for r in retrieved
            ],
            "research": [r.practical_apps_json for r in research_rows],
        },
        default=str,
    )

    router = LLMRouter()
    plan_obj, model_used = await router.generate_json(system_prompt, user_prompt, LessonPlanSchema)
    if plan_obj is None:
        plan_obj = _build_deterministic_plan(
            textbook=textbook,
            chapter=chapter,
            topic=topic,
            duration_minutes=duration_minutes,
            method=method,
            profile=profile,
            retrieved_chunks=retrieved,
            concepts_ctx=concepts_ctx,
            research_rows=list(research_rows),
        )

    # Stage 5: Deterministic Validation Gate
    report = validate_lesson_plan(
        plan=plan_obj,
        valid_element_ids=valid_element_ids,
        valid_pages=valid_pages,
        expected_duration=duration_minutes,
    )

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
    return record


async def generate_weekly_lessons(
    db: AsyncSession,
    chapter_id: str,
    weekly_topic: str,
    days: int = 5,
    duration_minutes: int = 50,
) -> list[LessonPlan]:
    """Generate a coherent multi-day weekly progression of daily lesson plans."""
    day_focuses = [
        f"{weekly_topic} — Day 1: Concrete Exploration & Prior Knowledge",
        f"{weekly_topic} — Day 2: Visual & Representational Models",
        f"{weekly_topic} — Day 3: Formal Concepts & Symbolic Notation",
        f"{weekly_topic} — Day 4: Guided Practice & Real-World Application",
        f"{weekly_topic} — Day 5: Consolidation, Review & Formative Assessment",
    ]
    plans: list[LessonPlan] = []
    for focus in day_focuses[: max(1, min(days, 5))]:
        lp = await generate_lesson_plan(
            db=db,
            chapter_id=chapter_id,
            topic=focus,
            duration_minutes=duration_minutes,
            use_cache=True,
        )
        plans.append(lp)
    return plans
