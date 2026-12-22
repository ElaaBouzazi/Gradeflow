"""Excel export: three sheets (Results, Details, Stats) in one workbook."""

from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

import grading


def _write_header(worksheet, headers: list[str]) -> None:
    """Write a bold header row and freeze it so it stays visible."""
    worksheet.append(headers)
    for cell in worksheet[1]:
        cell.font = Font(bold=True)
    worksheet.freeze_panes = "A2"


def _auto_size(worksheet) -> None:
    """Widen each column to fit its longest value (capped for readability)."""
    for column in worksheet.iter_cols():
        letter = get_column_letter(column[0].column)
        longest = max(len(str(cell.value)) if cell.value is not None else 0
                      for cell in column)
        worksheet.column_dimensions[letter].width = min(longest + 2, 40)


def _status_for(detected, expected: str, result: grading.SheetResult) -> str:
    """Per-question verdict used by the Details sheet."""
    if result.status != "ok":
        return "ERROR"
    if detected is None:
        return "BLANK"
    if detected == "MULTIPLE":
        return "MULTIPLE"
    return "OK" if detected == expected else "WRONG"


def export_results(
    results: list[grading.SheetResult], answer_key: dict, out_path: str | Path
) -> Path:
    """Write Results, Details and Stats sheets and return the file path."""
    answers = answer_key["answers"]
    n_questions = len(answers)
    workbook = Workbook()

    # --- Results: one row per student -------------------------------------
    results_sheet = workbook.active
    results_sheet.title = "Results"
    _write_header(
        results_sheet,
        ["Student ID", "Score", "Max score", "Percentage (%)", "Status"],
    )
    for result in results:
        results_sheet.append(
            [
                result.student_id,
                result.score,
                result.max_score,
                round(result.percentage, 2),
                result.status,
            ]
        )
    _auto_size(results_sheet)

    # --- Details: one column per question ---------------------------------
    details_sheet = workbook.create_sheet("Details")
    _write_header(
        details_sheet,
        ["Student ID"] + [f"Q{i + 1}" for i in range(n_questions)],
    )
    for result in results:
        row = [result.student_id]
        for i, expected in enumerate(answers):
            detected = result.detected[i] if i < len(result.detected) else None
            row.append(_status_for(detected, expected, result))
        details_sheet.append(row)
    _auto_size(details_sheet)

    # --- Stats: overall numbers plus per-question success rate ------------
    stats_sheet = workbook.create_sheet("Stats")
    graded = [r for r in results if r.status == "ok"]
    percentages = [r.percentage for r in graded]

    stats_sheet.append(["Metric", "Value"])
    stats_sheet.append(["Sheets graded", len(results)])
    stats_sheet.append(["Sheets with errors", len(results) - len(graded)])
    stats_sheet.append(
        ["Average score", round(sum(r.score for r in graded) / len(graded), 2)
         if graded else 0]
    )
    stats_sheet.append(
        ["Average percentage", round(sum(percentages) / len(percentages), 2)
         if percentages else 0]
    )
    stats_sheet.append(["Minimum percentage", round(min(percentages), 2) if percentages else 0])
    stats_sheet.append(["Maximum percentage", round(max(percentages), 2) if percentages else 0])
    for cell in stats_sheet[1]:
        cell.font = Font(bold=True)

    stats_sheet.append([])
    stats_sheet.append(["Question", "Correct answers", "Success rate (%)"])
    header_row = stats_sheet.max_row
    for cell in stats_sheet[header_row]:
        cell.font = Font(bold=True)

    for i, expected in enumerate(answers):
        correct = sum(
            1 for r in graded
            if i < len(r.detected) and r.detected[i] == expected
        )
        rate = round(100.0 * correct / len(graded), 2) if graded else 0.0
        stats_sheet.append([f"Q{i + 1}", correct, rate])
    _auto_size(stats_sheet)

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(target)
    return target
