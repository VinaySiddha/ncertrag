"""Educational Knowledge Graph service using PostgreSQL adjacency tables + recursive CTEs."""

from __future__ import annotations

from typing import Any
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from ncert_platform.db.models import (
    Chapter,
    Concept,
    ConceptEdge,
    ConceptOccurrence,
    ConceptOutcomeMap,
    CurriculumNode,
)


async def get_prerequisite_tree(
    db: AsyncSession,
    concept_id: str,
    max_depth: int = 4,
    verified_only: bool = True,
) -> list[dict[str, Any]]:
    """Traverse PREREQUISITE_OF edges upstream using a PostgreSQL recursive CTE."""
    prov_filter = (
        "AND ce.provenance IN ('curriculum', 'human_verified')"
        if verified_only
        else ""
    )
    sql = text(
        f"""
        WITH RECURSIVE prereq_tree AS (
            SELECT
                ce.source_concept_id,
                ce.target_concept_id,
                ce.edge_type,
                ce.provenance,
                1 AS depth
            FROM concept_edges ce
            WHERE ce.target_concept_id = :target_id
              AND ce.edge_type = 'PREREQUISITE_OF'
              {prov_filter}
            UNION ALL
            SELECT
                ce.source_concept_id,
                ce.target_concept_id,
                ce.edge_type,
                ce.provenance,
                pt.depth + 1
            FROM concept_edges ce
            JOIN prereq_tree pt ON ce.target_concept_id = pt.source_concept_id
            WHERE ce.edge_type = 'PREREQUISITE_OF'
              AND pt.depth < :max_depth
              {prov_filter}
        )
        SELECT DISTINCT
            c.id,
            c.canonical_name,
            c.slug,
            c.intro_grade,
            c.description,
            c.misconceptions_json,
            pt.depth,
            pt.provenance
        FROM prereq_tree pt
        JOIN concepts c ON c.id = pt.source_concept_id
        ORDER BY pt.depth ASC, c.intro_grade ASC NULLS LAST
        """
    )
    rows = (await db.execute(sql, {"target_id": concept_id, "max_depth": max_depth})).mappings().all()
    return [dict(r) for r in rows]


async def get_chapter_concepts_with_context(
    db: AsyncSession,
    chapter_id: str,
) -> list[dict[str, Any]]:
    """Return concepts introduced/reinforced in a chapter along with prerequisites and NCF outcomes."""
    stmt = (
        select(Concept, ConceptOccurrence)
        .join(ConceptOccurrence, ConceptOccurrence.concept_id == Concept.id)
        .where(ConceptOccurrence.chapter_id == chapter_id)
    )
    rows = (await db.execute(stmt)).all()

    results: list[dict[str, Any]] = []
    for concept, occ in rows:
        prereqs = await get_prerequisite_tree(db, concept.id, max_depth=3, verified_only=False)
        outcomes_stmt = (
            select(CurriculumNode)
            .join(ConceptOutcomeMap, ConceptOutcomeMap.outcome_id == CurriculumNode.id)
            .where(ConceptOutcomeMap.concept_id == concept.id)
        )
        outcomes = (await db.execute(outcomes_stmt)).scalars().all()
        results.append(
            {
                "id": concept.id,
                "canonical_name": concept.canonical_name,
                "slug": concept.slug,
                "intro_grade": concept.intro_grade,
                "role": occ.role,
                "misconceptions": concept.misconceptions_json,
                "mastery_evidence": concept.mastery_evidence,
                "prerequisites": prereqs,
                "learning_outcomes": [
                    {"code": o.code, "description": o.description, "stage": o.stage}
                    for o in outcomes
                ],
            }
        )
    return results


async def link_chapter_to_concept(
    db: AsyncSession,
    chapter: Chapter,
    concept: Concept,
    role: str = "introduced",
) -> None:
    existing = (
        await db.execute(
            select(ConceptOccurrence).where(
                ConceptOccurrence.chapter_id == chapter.id,
                ConceptOccurrence.concept_id == concept.id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        db.add(ConceptOccurrence(chapter_id=chapter.id, concept_id=concept.id, role=role))
        await db.flush()
