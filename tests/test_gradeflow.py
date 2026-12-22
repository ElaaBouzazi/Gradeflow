"""Test suite for GradeFlow (run with: python -m pytest -q)."""

from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import annotate  # noqa: E402
import config  # noqa: E402
import grading  # noqa: E402
import omr  # noqa: E402
import pipeline  # noqa: E402
import sheet  # noqa: E402
import simulate  # noqa: E402


def _key(n_questions: int = 20, n_choices: int = 4) -> dict:
    key = sheet.random_answer_key(n_questions, n_choices)
    sheet.validate_answer_key(key)
    return key


def test_bubble_center_is_consistent_and_inside_page() -> None:
   
    positions = {
        sheet.bubble_center(q, c)
        for q in range(config.DEFAULT_QUESTIONS)
        for c in range(config.DEFAULT_CHOICES)
    }
    assert len(positions) == config.DEFAULT_QUESTIONS * config.DEFAULT_CHOICES

    for q in range(config.DEFAULT_QUESTIONS):
        for c in range(config.DEFAULT_CHOICES):
            x, y = sheet.bubble_center(q, c)
            assert x == config.GRID_ORIGIN_X + c * config.COL_SPACING
            assert y == config.GRID_ORIGIN_Y + q * config.ROW_SPACING
            assert 0 < x < config.PAGE_WIDTH
            assert 0 < y < config.PAGE_HEIGHT

    assert sheet.bubble_center(0, 0) != sheet.bubble_center(0, 1)


def test_clean_sheet_is_read_perfectly(tmp_path: Path) -> None:
    
    rng = np.random.default_rng(7)
    key_path, truth_path = simulate.simulate_sheets(1, 20, 4, tmp_path, seed=7)

    # Build the same sheet without the simulated camera distortion.
    blank = sheet.generate_sheet_image(20, 4)
    filled, truth = simulate._fill_bubbles(blank, 20, 4, rng)
    detected = omr.read_sheet(filled, 20, 4)

    assert detected == truth
    key = sheet.load_answer_key(key_path)
    assert len(key["answers"]) == 20
    assert simulate.load_ground_truth(truth_path)["student_001"] is not None


def test_score_sheet_rules() -> None:
    
    key = {"n_questions": 4, "n_choices": 4, "answers": ["A", "B", "C", "D"]}

    perfect = grading.score_sheet("s1", ["A", "B", "C", "D"], key)
    assert (perfect.score, perfect.max_score, perfect.status) == (4.0, 4.0, "ok")
    assert perfect.percentage == 100.0

    mixed = grading.score_sheet("s2", ["A", None, "MULTIPLE", "D"], key)
    assert mixed.score == 2.0  # blank and MULTIPLE earn nothing but cost nothing

    wrong = grading.score_sheet("s3", ["B", "B", "C", "D"], key)
    assert wrong.score == 3.0

    penalised = grading.score_sheet("s4", ["B", "B", "C", "D"], key,
                                    negative_marking=0.25)
    assert penalised.score == 2.75

    short = grading.score_sheet("s5", ["A"], key)  # truncated detection list
    assert short.score == 1.0

    error = grading.error_result("s6", "markers not found", key)
    assert error.status.startswith("error:")
    assert error.score == 0.0 and error.max_score == 4.0


def test_all_execution_modes_are_identical(tmp_path: Path) -> None:
    
    scan_dir = tmp_path / "scans"
    key_path, _ = simulate.simulate_sheets(20, 20, 4, scan_dir, seed=42)
    key = sheet.load_answer_key(key_path)

    sequential = pipeline.run_sequential(scan_dir, key)
    multiprocessing_results = pipeline.run_multiprocessing(scan_dir, key, 2)
    workbook = tmp_path / "results.xlsx"
    piped = pipeline.run_pipeline(scan_dir, key, 2, 2, workbook)

    # Same scores again when the pipeline also writes annotated PNGs (threads).
    marked_dir = tmp_path / "marked"
    piped_marked = pipeline.run_pipeline(
        scan_dir, key, 2, 2, None, annotate_dir=marked_dir
    )

    def fingerprint(results):
        return sorted(
            (r.student_id, r.score, r.status, tuple(r.detected)) for r in results
        )

    assert len(sequential) == 20
    assert fingerprint(sequential) == fingerprint(multiprocessing_results)
    assert fingerprint(sequential) == fingerprint(piped)
    assert fingerprint(sequential) == fingerprint(piped_marked)
    assert workbook.exists()
    assert len(list(marked_dir.glob("*_marked.png"))) == 20


def _has_color(image: np.ndarray, center: tuple[int, int], bgr: tuple,
               tolerance: int = 60) -> bool:
    
    x, y = center
    patch = image[max(0, y - 30):y + 30, max(0, x - 30):x + 30].astype(np.int16)
    target = np.array(bgr, dtype=np.int16)
    return bool(np.any(np.all(np.abs(patch - target) <= tolerance, axis=2)))


def test_annotate_marks_correct_and_wrong_bubbles(tmp_path: Path) -> None:
    
    key = {"n_questions": 2, "n_choices": 4, "answers": ["A", "B"]}
    page = sheet.generate_sheet_image(2, 4)

    out = annotate.annotate_sheet(page, ["A", "C"], key, tmp_path / "one.png")
    marked = cv2.imread(str(out))

    assert marked is not None and marked.shape == page.shape
    assert _has_color(marked, sheet.bubble_center(0, 0), annotate.GREEN)  # right
    assert _has_color(marked, sheet.bubble_center(1, 1), annotate.GREEN)  # right
    assert _has_color(marked, sheet.bubble_center(1, 2), annotate.RED)  # wrong C
    assert not _has_color(marked, sheet.bubble_center(0, 2), annotate.RED)  # untouched


def test_simulated_latency_does_not_change_scores(tmp_path: Path,
                                                  monkeypatch) -> None:
   
    scan_dir = tmp_path / "scans"
    key_path, _ = simulate.simulate_sheets(8, 20, 4, scan_dir, seed=5)
    key = sheet.load_answer_key(key_path)

    fast = pipeline.run_sequential(scan_dir, key)
    monkeypatch.setattr(config, "IO_LATENCY_MS", 5)  # 5 ms per file
    slow = pipeline.run_sequential(scan_dir, key)

    assert [(r.student_id, r.score) for r in fast] == [
        (r.student_id, r.score) for r in slow
    ]


def test_corrupt_images_become_error_results(tmp_path: Path) -> None:
   
    key = _key()
    for payload in (b"", b"this is not an image", b"\x00\x01\x02"):
        result = pipeline.process_one_sheet(("broken", payload), key)
        assert result.status.startswith("error:")
        assert result.score == 0.0
        assert result.max_score == 20.0

    scan_dir = tmp_path / "scans"
    scan_dir.mkdir()
    (scan_dir / "student_bad.png").write_bytes(b"not an image")
    results = pipeline.run_sequential(scan_dir, key)
    assert len(results) == 1
    assert results[0].student_id == "student_bad"
    assert results[0].status.startswith("error:")


def test_missing_markers_raise_sheet_read_error() -> None:
    
    blank_page = np.full(
        (config.PAGE_HEIGHT, config.PAGE_WIDTH, 3), 255, dtype=np.uint8
    )
    with pytest.raises(omr.SheetReadError):
        omr.read_sheet(blank_page, 20, 4)
