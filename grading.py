"""Scoring: compare one sheet's detected answers with the answer key.


"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class SheetResult:
    """The grading outcome for one student."""

    student_id: str
    detected: list = field(default_factory=list)
    score: float = 0.0
    max_score: float = 0.0
    status: str = "ok"  # "ok" or "error: <reason>"

    @property
    def percentage(self) -> float:
        """Score as a percentage of max_score (0.0 when max_score is 0)."""
        return 100.0 * self.score / self.max_score if self.max_score else 0.0


def score_sheet(
    student_id: str,
    detected: list,
    answer_key: dict,
    negative_marking: float = 0.0,
) -> SheetResult:
    """Score one detected answer list against the key.

    Rules: +1 per correct answer, 0 for a blank or a double mark, and
    -negative_marking for a wrong answer (0 by default).
    """
    expected = answer_key["answers"]
    max_score = float(len(expected))
    score = 0.0

    for index, correct in enumerate(expected):
        answer = detected[index] if index < len(detected) else None
        if answer == correct:
            score += 1.0
        elif answer in (None, "MULTIPLE"):
            score += 0.0  # no answer / ambiguous answer: never penalised
        else:
            score -= negative_marking

    return SheetResult(
        student_id=student_id,
        detected=list(detected),
        score=round(score, 2),
        max_score=max_score,
        status="ok",
    )


def error_result(student_id: str, reason: str, answer_key: dict | None = None) -> SheetResult:
    """Build the placeholder result used when a sheet cannot be processed."""
    max_score = float(len(answer_key["answers"])) if answer_key else 0.0
    return SheetResult(
        student_id=student_id,
        detected=[],
        score=0.0,
        max_score=max_score,
        status=f"error: {reason}",
    )
