"""Seed baseline TeachingMethod templates, active PedagogyProfile, and ResearchSource library."""

from __future__ import annotations

import asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.db.base import AsyncSessionLocal
from ncert_platform.db.models import PedagogyProfile, ResearchSource, TeachingMethod
from ncert_platform.knowledge.hybrid_rag import EmbeddingClient


async def seed_pedagogy_and_research(db: AsyncSession) -> dict[str, int]:
    methods_data = [
        {
            "name": "Concrete-Representational-Abstract (CRA)",
            "purpose": "Build deep conceptual understanding before symbolic manipulation.",
            "teacher_role": "Facilitator and modeler",
            "student_role": "Active explorer using manipulatives and drawings",
            "sequence_json": [
                "Concrete: Explore with physical objects or paper cutouts",
                "Representational: Draw visual models, bar diagrams, or number lines",
                "Abstract: Connect visuals to formal mathematical symbols and notation",
                "Apply: Solve contextual everyday problems",
            ],
            "assessment_json": ["Visual model accuracy", "Explanation of symbol meaning"],
        },
        {
            "name": "5E Inquiry-Based Learning",
            "purpose": "Develop scientific and mathematical reasoning through structured inquiry.",
            "teacher_role": "Questioning facilitator",
            "student_role": "Investigator",
            "sequence_json": [
                "Engage: Present a puzzling real-world phenomenon or question",
                "Explore: Investigate evidence or patterns in pairs",
                "Explain: Co-construct formal definitions and concepts",
                "Elaborate: Apply to a new context",
                "Evaluate: Exit ticket and self-reflection",
            ],
            "assessment_json": ["Evidence-based reasoning", "Exit ticket check"],
        },
    ]

    methods_created = 0
    for m in methods_data:
        existing = (
            await db.execute(select(TeachingMethod).where(TeachingMethod.name == m["name"]))
        ).scalar_one_or_none()
        if existing is None:
            db.add(TeachingMethod(**m))
            methods_created += 1

    profile_name = "Constructivist Experiential Default"
    profile = (
        await db.execute(select(PedagogyProfile).where(PedagogyProfile.name == profile_name))
    ).scalar_one_or_none()
    if profile is None:
        db.add(
            PedagogyProfile(
                name=profile_name,
                version=1,
                is_active=True,
                dimensions_json={
                    "teaching_philosophy": "Conceptual understanding over rote memorization",
                    "learning_approach": "Experiential and inquiry-driven",
                    "explanation_style": "Real-life Indian contexts, visual models, and analogies",
                    "assessment_philosophy": "Low-stakes formative checks and exit tickets",
                    "differentiation": "Scaffolded visual support + extension challenges",
                },
                stage_rules_json={
                    "Preparatory": {"preferred_method": "Concrete-Representational-Abstract (CRA)"},
                    "Middle": {"preferred_method": "5E Inquiry-Based Learning"},
                },
                timing_defaults_json={
                    "total_minutes": 50,
                    "stages": {
                        "Engage": 5,
                        "Explore": 15,
                        "Explain": 15,
                        "Apply": 10,
                        "Evaluate": 5,
                    },
                },
            )
        )

    research_data = [
        {
            "topic": "Concrete-Representational-Abstract (CRA)",
            "title": "Effectiveness of CRA Instructional Sequence in Elementary Mathematics",
            "authors_json": ["Education Endowment Foundation"],
            "year": 2024,
            "url": "https://educationendowmentfoundation.org.uk/education-evidence/teaching-learning-toolkit",
            "stage_tags": ["Preparatory", "Middle"],
            "subject_tags": ["Mathematics"],
            "evidence_type": "Synthesis",
            "findings_json": [
                "Manipulatives and visual representations improve conceptual transfer when explicitly linked to symbols."
            ],
            "limitations_json": [
                "Manipulatives without guided reflection can become mechanical."
            ],
            "practical_apps_json": [
                "Pair paper cutouts or number strips with explicit symbolic notation on the board."
            ],
        },
        {
            "topic": "Retrieval Practice & Exit Tickets",
            "title": "Formative Assessment and Low-Stakes Retrieval in Classroom Instruction",
            "authors_json": ["What Works Clearinghouse"],
            "year": 2023,
            "url": "https://ies.ed.gov/ncee/wwc/",
            "stage_tags": ["Preparatory", "Middle", "Secondary"],
            "subject_tags": ["Mathematics", "Science"],
            "evidence_type": "Practice Guide",
            "findings_json": [
                "Brief end-of-lesson exit tickets surface misconceptions early and improve retention."
            ],
            "limitations_json": ["Must be followed by targeted feedback in the next lesson."],
            "practical_apps_json": [
                "Include a 5-minute single-problem exit ticket checking the core misconception."
            ],
        },
    ]

    embed_client = EmbeddingClient()
    research_created = 0
    for r in research_data:
        existing = (
            await db.execute(select(ResearchSource).where(ResearchSource.title == r["title"]))
        ).scalar_one_or_none()
        if existing is None:
            vec, _ = await embed_client.embed(f"{r['topic']} {' '.join(r['findings_json'])}")
            db.add(ResearchSource(**r, embedding=vec))
            research_created += 1

    await db.commit()
    return {"methods_created": methods_created, "research_created": research_created}


async def _main() -> None:
    async with AsyncSessionLocal() as db:
        print("Seeded pedagogy & research:", await seed_pedagogy_and_research(db))


if __name__ == "__main__":
    asyncio.run(_main())
