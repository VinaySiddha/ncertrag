from datetime import datetime
from typing import Any
from uuid import uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ncert_platform.db.base import Base


def _uuid() -> str:
    return str(uuid4())


# ---------------------------------------------------------------------------
# 1. Auth & Licensing Governance (Single-Instance)
# ---------------------------------------------------------------------------
class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    role: Mapped[str] = mapped_column(String(32), default="teacher")  # admin | teacher
    password_hash: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LicensingRecord(Base):
    __tablename__ = "licensing_records"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    textbook_edition_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("textbook_editions.id", ondelete="CASCADE"), unique=True
    )
    license_status: Mapped[str] = mapped_column(
        String(32), default="internal_pilot", index=True
    )  # pending_clearance | internal_pilot | licensed
    permission_ref: Mapped[str | None] = mapped_column(String(255))
    allowed_outputs: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


# ---------------------------------------------------------------------------
# 2. Textbook Catalogue & 3-Representation Provenance
# ---------------------------------------------------------------------------
class Textbook(Base):
    __tablename__ = "textbooks"
    __table_args__ = (
        UniqueConstraint("board", "class_grade", "subject", "book_code", "language", name="uq_textbook_identity"),
    )

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    board: Mapped[str] = mapped_column(String(32), default="NCERT")
    class_grade: Mapped[int] = mapped_column(Integer, index=True)
    subject: Mapped[str] = mapped_column(String(128), index=True)
    book_code: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(255))
    language: Mapped[str] = mapped_column(String(16), default="en", index=True)

    editions: Mapped[list["TextbookEdition"]] = relationship(back_populates="textbook", cascade="all, delete-orphan")


class TextbookEdition(Base):
    __tablename__ = "textbook_editions"
    __table_args__ = (
        UniqueConstraint("textbook_id", "edition_year", "sha256", name="uq_edition_checksum"),
    )

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    textbook_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("textbooks.id", ondelete="CASCADE"))
    edition_year: Mapped[str] = mapped_column(String(16), default="2025-26")
    source_url: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    page_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="catalogued", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    textbook: Mapped["Textbook"] = relationship(back_populates="editions")
    chapters: Mapped[list["Chapter"]] = relationship(back_populates="edition", cascade="all, delete-orphan")


class Chapter(Base):
    __tablename__ = "chapters"
    __table_args__ = (
        UniqueConstraint("edition_id", "code", name="uq_chapter_code"),
    )

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    edition_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("textbook_editions.id", ondelete="CASCADE"))
    chapter_number: Mapped[int | None] = mapped_column(Integer)
    code: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(255))
    start_page: Mapped[int | None] = mapped_column(Integer)
    end_page: Mapped[int | None] = mapped_column(Integer)
    is_prelims: Mapped[bool] = mapped_column(Boolean, default=False)
    raw_pdf_key: Mapped[str | None] = mapped_column(Text)
    sha256: Mapped[str | None] = mapped_column(String(64))

    edition: Mapped["TextbookEdition"] = relationship(back_populates="chapters")
    pages: Mapped[list["Page"]] = relationship(back_populates="chapter", cascade="all, delete-orphan")


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (
        UniqueConstraint("chapter_id", "page_number", name="uq_chapter_page"),
    )

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    chapter_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("chapters.id", ondelete="CASCADE"))
    page_number: Mapped[int] = mapped_column(Integer)
    raw_pdf_key: Mapped[str | None] = mapped_column(Text)
    page_image_key: Mapped[str | None] = mapped_column(Text)
    extraction_path: Mapped[str] = mapped_column(String(32), default="fast")  # fast | high_assurance
    qa_score: Mapped[float | None] = mapped_column(Float)
    verification_status: Mapped[str] = mapped_column(String(32), default="pending", index=True)

    chapter: Mapped["Chapter"] = relationship(back_populates="pages")
    elements: Mapped[list["PageElement"]] = relationship(back_populates="page", cascade="all, delete-orphan")


class PageElement(Base):
    __tablename__ = "page_elements"
    __table_args__ = (
        Index("ix_page_elements_tsv", "tsv", postgresql_using="gin"),
    )

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    page_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("pages.id", ondelete="CASCADE"))
    element_type: Mapped[str] = mapped_column(
        String(32), index=True
    )  # heading | paragraph | formula | table | diagram | activity | exercise
    bbox_json: Mapped[list[float] | None] = mapped_column(JSONB)
    reading_order: Mapped[int] = mapped_column(Integer, default=0)
    content_text: Mapped[str | None] = mapped_column(Text)
    latex: Mapped[str | None] = mapped_column(Text)
    mathml: Mapped[str | None] = mapped_column(Text)
    asset_key: Mapped[str | None] = mapped_column(Text)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024))
    tsv: Mapped[Any | None] = mapped_column(TSVECTOR)
    confidence: Mapped[float | None] = mapped_column(Float)
    verification_status: Mapped[str] = mapped_column(String(32), default="pending")

    page: Mapped["Page"] = relationship(back_populates="elements")


# ---------------------------------------------------------------------------
# 3. Curriculum (NCF-SE 2023)
# ---------------------------------------------------------------------------
class CurriculumNode(Base):
    __tablename__ = "curriculum_nodes"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    level: Mapped[str] = mapped_column(String(32), index=True)  # area | aim | goal | competency | outcome
    stage: Mapped[str | None] = mapped_column(String(64), index=True)
    subject: Mapped[str | None] = mapped_column(String(128), index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True)
    description: Mapped[str] = mapped_column(Text)
    parent_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), ForeignKey("curriculum_nodes.id"))


# ---------------------------------------------------------------------------
# 4. Educational Knowledge Graph (Adjacency + Recursive CTEs)
# ---------------------------------------------------------------------------
class Concept(Base):
    __tablename__ = "concepts"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    canonical_name: Mapped[str] = mapped_column(String(255), index=True)
    slug: Mapped[str] = mapped_column(String(255), unique=True)
    intro_grade: Mapped[int | None] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(Text)
    misconceptions_json: Mapped[list[str]] = mapped_column(JSONB, default=list)
    mastery_evidence: Mapped[str | None] = mapped_column(Text)


class ConceptEdge(Base):
    __tablename__ = "concept_edges"
    __table_args__ = (
        UniqueConstraint("source_concept_id", "target_concept_id", "edge_type", name="uq_concept_edge"),
    )

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    source_concept_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("concepts.id", ondelete="CASCADE"), index=True)
    target_concept_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("concepts.id", ondelete="CASCADE"), index=True)
    edge_type: Mapped[str] = mapped_column(String(64), index=True)
    provenance: Mapped[str] = mapped_column(String(32), default="ai_suggested")  # curriculum | human_verified | ai_suggested
    confidence: Mapped[float | None] = mapped_column(Float)
    approved_by: Mapped[str | None] = mapped_column(UUID(as_uuid=False), ForeignKey("users.id"))


class ConceptOccurrence(Base):
    __tablename__ = "concept_occurrences"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    concept_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("concepts.id", ondelete="CASCADE"), index=True)
    chapter_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("chapters.id", ondelete="CASCADE"), index=True)
    page_element_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), ForeignKey("page_elements.id", ondelete="SET NULL"))
    role: Mapped[str] = mapped_column(String(32), default="introduced")  # introduced | reinforced | applied


class ConceptOutcomeMap(Base):
    __tablename__ = "concept_outcome_map"

    concept_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("concepts.id", ondelete="CASCADE"), primary_key=True)
    outcome_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("curriculum_nodes.id", ondelete="CASCADE"), primary_key=True)
    verified: Mapped[bool] = mapped_column(Boolean, default=False)


# ---------------------------------------------------------------------------
# 5. Pedagogy & Research Library
# ---------------------------------------------------------------------------
class PedagogyProfile(Base):
    __tablename__ = "pedagogy_profiles"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    owner_user_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), ForeignKey("users.id"))
    name: Mapped[str] = mapped_column(String(128))
    version: Mapped[int] = mapped_column(Integer, default=1)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    dimensions_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    stage_rules_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    timing_defaults_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class TeachingMethod(Base):
    __tablename__ = "teaching_methods"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    purpose: Mapped[str] = mapped_column(Text)
    teacher_role: Mapped[str] = mapped_column(String(128))
    student_role: Mapped[str] = mapped_column(String(128))
    sequence_json: Mapped[list[str]] = mapped_column(JSONB, default=list)
    assessment_json: Mapped[list[str]] = mapped_column(JSONB, default=list)


class ResearchSource(Base):
    __tablename__ = "research_sources"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    topic: Mapped[str] = mapped_column(String(128), index=True)
    title: Mapped[str] = mapped_column(String(512))
    authors_json: Mapped[list[str]] = mapped_column(JSONB, default=list)
    year: Mapped[int | None] = mapped_column(Integer)
    url: Mapped[str | None] = mapped_column(Text)
    stage_tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    subject_tags: Mapped[list[str]] = mapped_column(JSONB, default=list)
    evidence_type: Mapped[str] = mapped_column(String(64))
    findings_json: Mapped[list[str]] = mapped_column(JSONB, default=list)
    limitations_json: Mapped[list[str]] = mapped_column(JSONB, default=list)
    practical_apps_json: Mapped[list[str]] = mapped_column(JSONB, default=list)
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024))


# ---------------------------------------------------------------------------
# 6. Lesson Planning & Caching
# ---------------------------------------------------------------------------
class LessonPlan(Base):
    __tablename__ = "lesson_plans"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=_uuid)
    created_by: Mapped[str | None] = mapped_column(UUID(as_uuid=False), ForeignKey("users.id"))
    edition_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("textbook_editions.id"))
    chapter_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("chapters.id"))
    pedagogy_profile_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("pedagogy_profiles.id"))
    pedagogy_version: Mapped[int] = mapped_column(Integer, default=1)
    cache_key: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(32), default="draft", index=True)  # draft | validated | approved
    plan_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    validation_report_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    model_used: Mapped[str | None] = mapped_column(String(128))
    token_cost_usd: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
