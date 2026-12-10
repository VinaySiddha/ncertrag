from ncert_platform.planning.renderer import render_lesson_html
from ncert_platform.planning.schemas import (
    DifferentiationBlock,
    LessonMetadata,
    LessonPlanSchema,
    LessonStage,
    SourceReference,
)
from ncert_platform.planning.validator import validate_lesson_plan


def _sample_plan(duration_stage: int = 50, element_id: str = "el-1", page: int = 2) -> LessonPlanSchema:
    return LessonPlanSchema(
        metadata=LessonMetadata(
            class_grade=5,
            subject="Mathematics",
            book_title="Math-Mela",
            chapter_code="eemm101",
            topic="Large Numbers and Place Value",
            duration_minutes=50,
            pedagogy_method="Concrete-Representational-Abstract (CRA)",
        ),
        learning_objectives=["Read and compare 5-digit numbers."],
        prerequisites=["Equal Sharing and Division"],
        anticipated_misconceptions=["Confusing face value with place value"],
        resources=["NCERT Math-Mela Page 2"],
        lesson_stages=[
            LessonStage(
                stage="Explore",
                duration_minutes=duration_stage,
                teacher_actions=["Model $\\frac{1}{4}$ with paper strips."],
                student_actions=["Fold paper strips into equal parts."],
            )
        ],
        differentiation=DifferentiationBlock(support=["Visual strips"], extension=["Challenge"]),
        homework=["Practice Q1-Q3"],
        source_references=[SourceReference(element_id=element_id, page_number=page, excerpt="Lakhs and crores")],
        teacher_reflection=["Did students grasp place value?"],
    )


def test_validator_passes_valid_plan():
    plan = _sample_plan()
    report = validate_lesson_plan(plan, valid_element_ids={"el-1"}, valid_pages={2}, expected_duration=50)
    assert report.passed is True
    assert report.errors == []


def test_validator_catches_timing_and_provenance():
    plan = _sample_plan(duration_stage=40, element_id="missing-id", page=99)
    report = validate_lesson_plan(plan, valid_element_ids={"el-1"}, valid_pages={2}, expected_duration=50)
    assert report.passed is False
    assert len(report.errors) == 3


def test_render_lesson_html():
    html_out = render_lesson_html(_sample_plan().model_dump())
    assert "Large Numbers and Place Value" in html_out
    assert "katex.min.css" in html_out
