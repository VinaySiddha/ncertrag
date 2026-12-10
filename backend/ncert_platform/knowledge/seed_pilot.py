"""Seed NCF-SE 2023 pilot curriculum nodes, concept graph, and index extracted elements."""

from __future__ import annotations

import asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.db.base import AsyncSessionLocal
from ncert_platform.db.models import (
    Chapter,
    Concept,
    ConceptEdge,
    ConceptOutcomeMap,
    CurriculumNode,
)
from ncert_platform.knowledge.graph import link_chapter_to_concept
from ncert_platform.knowledge.hybrid_rag import index_chapter_elements


async def _get_or_create_node(
    db: AsyncSession,
    code: str,
    level: str,
    stage: str,
    subject: str,
    description: str,
    parent_id: str | None = None,
) -> CurriculumNode:
    node = (await db.execute(select(CurriculumNode).where(CurriculumNode.code == code))).scalar_one_or_none()
    if node is None:
        node = CurriculumNode(
            code=code,
            level=level,
            stage=stage,
            subject=subject,
            description=description,
            parent_id=parent_id,
        )
        db.add(node)
        await db.flush()
    return node


async def _get_or_create_concept(
    db: AsyncSession,
    slug: str,
    canonical_name: str,
    intro_grade: int,
    description: str,
    misconceptions: list[str],
    mastery_evidence: str,
) -> Concept:
    c = (await db.execute(select(Concept).where(Concept.slug == slug))).scalar_one_or_none()
    if c is None:
        c = Concept(
            slug=slug,
            canonical_name=canonical_name,
            intro_grade=intro_grade,
            description=description,
            misconceptions_json=misconceptions,
            mastery_evidence=mastery_evidence,
        )
        db.add(c)
        await db.flush()
    return c


async def _get_or_create_edge(
    db: AsyncSession,
    source: Concept,
    target: Concept,
    edge_type: str = "PREREQUISITE_OF",
    provenance: str = "curriculum",
) -> None:
    existing = (
        await db.execute(
            select(ConceptEdge).where(
                ConceptEdge.source_concept_id == source.id,
                ConceptEdge.target_concept_id == target.id,
                ConceptEdge.edge_type == edge_type,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(
            ConceptEdge(
                source_concept_id=source.id,
                target_concept_id=target.id,
                edge_type=edge_type,
                provenance=provenance,
                confidence=1.0,
            )
        )
        await db.flush()


async def seed_pilot_knowledge(db: AsyncSession) -> dict[str, int | str]:
    goal = await _get_or_create_node(
        db,
        code="NCF-M-PREP-CG1",
        level="goal",
        stage="Preparatory",
        subject="Mathematics",
        description="Understands numbers and develops fluency in number operations and part-whole relationships.",
    )
    comp = await _get_or_create_node(
        db,
        code="NCF-M-PREP-C1.2",
        level="competency",
        stage="Preparatory",
        subject="Mathematics",
        description="Represents and compares part-whole relationships as fractions in everyday contexts.",
        parent_id=goal.id,
    )
    lo_place = await _get_or_create_node(
        db,
        code="NCF-M-5-LO1",
        level="outcome",
        stage="Preparatory",
        subject="Mathematics",
        description="Reads, writes, and compares large numbers and explores patterns in number systems.",
        parent_id=comp.id,
    )
    lo_frac = await _get_or_create_node(
        db,
        code="NCF-M-5-LO2",
        level="outcome",
        stage="Preparatory",
        subject="Mathematics",
        description="Identifies, represents, and compares simple fractions and equivalent fractions.",
        parent_id=comp.id,
    )

    c_place = await _get_or_create_concept(
        db,
        slug="place-value-and-large-numbers",
        canonical_name="Place Value and Large Numbers",
        intro_grade=3,
        description="Understanding positional value of digits in base-10 up to lakhs and crores.",
        misconceptions=["Confusing face value with place value", "Misreading zeros in multi-digit numbers"],
        mastery_evidence="Correctly decomposes and compares 5- and 6-digit numbers.",
    )
    c_div = await _get_or_create_concept(
        db,
        slug="equal-sharing-and-division",
        canonical_name="Equal Sharing and Division",
        intro_grade=4,
        description="Partitioning a whole or collection into equal groups.",
        misconceptions=["Treating unequal parts as equal shares"],
        mastery_evidence="Divides concrete objects into equal groups and explains remainders.",
    )
    c_frac = await _get_or_create_concept(
        db,
        slug="fractions",
        canonical_name="Fractions",
        intro_grade=5,
        description="Representing parts of a whole or collection using numerator and denominator.",
        misconceptions=["Adding numerators and denominators directly", "Thinking larger denominator means larger fraction"],
        mastery_evidence="Represents and compares simple fractions visually and numerically.",
    )
    c_dec = await _get_or_create_concept(
        db,
        slug="decimals",
        canonical_name="Decimals",
        intro_grade=5,
        description="Base-10 representation of tenths and hundredths.",
        misconceptions=["Assuming 0.15 > 0.2 because 15 > 2"],
        mastery_evidence="Converts between tenths/hundredths fractions and decimals.",
    )
    c_rat = await _get_or_create_concept(
        db,
        slug="rational-numbers",
        canonical_name="Rational Numbers",
        intro_grade=7,
        description="Numbers expressible as p/q where p, q are integers and q != 0.",
        misconceptions=["Believing negative fractions cannot be ordered on a number line"],
        mastery_evidence="Orders and operates on positive and negative rational numbers.",
    )

    await _get_or_create_edge(db, c_place, c_div, "PREREQUISITE_OF", "curriculum")
    await _get_or_create_edge(db, c_div, c_frac, "PREREQUISITE_OF", "curriculum")
    await _get_or_create_edge(db, c_frac, c_dec, "PREREQUISITE_OF", "curriculum")
    await _get_or_create_edge(db, c_frac, c_rat, "PREREQUISITE_OF", "curriculum")

    for concept_id, outcome_id in [(c_place.id, lo_place.id), (c_frac.id, lo_frac.id)]:
        exists = (
            await db.execute(
                select(ConceptOutcomeMap).where(
                    ConceptOutcomeMap.concept_id == concept_id,
                    ConceptOutcomeMap.outcome_id == outcome_id,
                )
            )
        ).scalar_one_or_none()
        if exists is None:
            db.add(ConceptOutcomeMap(concept_id=concept_id, outcome_id=outcome_id, verified=True))

    # Link Class 5 Math-Mela Chapter 1 if present and index its elements
    ch = (await db.execute(select(Chapter).where(Chapter.code == "eemm101"))).scalar_one_or_none()
    indexed_stats = {"elements_indexed": 0, "provider": "none"}
    if ch is not None:
        await link_chapter_to_concept(db, ch, c_place, role="reinforced")
        await link_chapter_to_concept(db, ch, c_frac, role="introduced")
        await db.commit()
        indexed_stats = await index_chapter_elements(db, ch.id)
    else:
        await db.commit()

    return {"concepts": 5, "edges": 4, **indexed_stats}


async def _main() -> None:
    async with AsyncSessionLocal() as db:
        stats = await seed_pilot_knowledge(db)
        print("Seeded Phase 3 pilot knowledge:", stats)


if __name__ == "__main__":
    asyncio.run(_main())
