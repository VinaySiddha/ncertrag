"""Pydantic v2 schemas for structured, provenance-grounded Lesson Plans."""

from pydantic import BaseModel, Field


class LessonMetadata(BaseModel):
    class_grade: int
    subject: str
    book_title: str
    chapter_code: str
    topic: str
    duration_minutes: int = Field(gt=0)
    pedagogy_method: str


class SourceReference(BaseModel):
    element_id: str
    page_number: int
    excerpt: str


class LessonStage(BaseModel):
    stage: str
    duration_minutes: int = Field(gt=0)
    teacher_actions: list[str] = Field(min_length=1)
    student_actions: list[str] = Field(min_length=1)
    questions: list[str] = Field(default_factory=list)
    assessment: list[str] = Field(default_factory=list)


class DifferentiationBlock(BaseModel):
    support: list[str] = Field(default_factory=list)
    extension: list[str] = Field(default_factory=list)


class LessonPlanSchema(BaseModel):
    metadata: LessonMetadata
    learning_objectives: list[str] = Field(min_length=1)
    prerequisites: list[str] = Field(default_factory=list)
    anticipated_misconceptions: list[str] = Field(default_factory=list)
    resources: list[str] = Field(default_factory=list)
    lesson_stages: list[LessonStage] = Field(min_length=1)
    differentiation: DifferentiationBlock
    homework: list[str] = Field(default_factory=list)
    source_references: list[SourceReference] = Field(min_length=1)
    research_evidence_used: list[str] = Field(default_factory=list)
    teacher_reflection: list[str] = Field(default_factory=list)
