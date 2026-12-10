"""Deterministic Stage-5 Validation Gate for Lesson Plans."""

from __future__ import annotations

from dataclasses import dataclass, field
from ncert_platform.planning.schemas import LessonPlanSchema


@dataclass
class ValidationReport:
    passed: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"passed": self.passed, "errors": self.errors, "warnings": self.warnings}


def _has_balanced_latex(text: str) -> bool:
    # Check inline $...$ count (ignoring escaped \$)
    cleaned = text.replace("\\$", "")
    if cleaned.count("$$") % 2 != 0:
        return False
    without_display = cleaned.replace("$$", "")
    return without_display.count("$") % 2 == 0


def validate_lesson_plan(
    plan: LessonPlanSchema,
    valid_element_ids: set[str],
    valid_pages: set[int],
    expected_duration: int,
) -> ValidationReport:
    errors: list[str] = []
    warnings: list[str] = []

    # 1. Timing sum check
    total_stage_minutes = sum(s.duration_minutes for s in plan.lesson_stages)
    if total_stage_minutes != expected_duration:
        errors.append(
            f"Stage durations sum to {total_stage_minutes} min, expected {expected_duration} min."
        )

    # 2. Source provenance check
    if not plan.source_references:
        errors.append("Lesson plan must include at least one source_reference.")
    for ref in plan.source_references:
        if valid_element_ids and ref.element_id not in valid_element_ids:
            errors.append(f"Cited element_id '{ref.element_id}' does not exist in chapter.")
        if valid_pages and ref.page_number not in valid_pages:
            errors.append(f"Cited page_number {ref.page_number} does not exist in chapter.")

    # 3. LaTeX delimiter balance check across all text fields
    texts_to_check = list(plan.learning_objectives) + list(plan.homework)
    for stage in plan.lesson_stages:
        texts_to_check.extend(stage.teacher_actions + stage.student_actions + stage.questions)
    for t in texts_to_check:
        if "$" in t and not _has_balanced_latex(t):
            errors.append(f"Unbalanced LaTeX delimiter in text: {t[:80]}")

    if not plan.anticipated_misconceptions:
        warnings.append("No anticipated misconceptions listed.")

    return ValidationReport(passed=len(errors) == 0, errors=errors, warnings=warnings)
